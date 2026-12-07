"""Channel gateway endpoints (docs/PROJECT_PLAN.md §6.2).

POST /channels/sms/inbound accepts two callers:
- a real SMS provider, which signs the raw body with HMAC-SHA256 (header X-Rakshak-Signature:
  sha256=<hex>, secret CHANNEL_WEBHOOK_SECRET); unsigned or wrongly signed provider calls get 401;
- the /phone chat box (SMS simulator), unsigned, only when SMS_SIMULATOR_ENABLED and only for demo
  numbers starting with SMS_SIMULATOR_PREFIX (+91 90000 xxxxx), so nobody can act as a real number.
POST /channels/voice/event takes call events the same two ways: signed by the Asterisk call-control
app (step 5), or unsigned from the /phone call simulator for demo numbers / extensions only. The
call-back endpoints (claim / result) are for the signed call-control app only.
"""

import hashlib
import hmac
import json
import uuid

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from backend.api.deps import DB
from backend.config import settings
from backend.security.rate_limit import limiter
from backend.services import call_service, channel_service, followup_service
from backend.utils.phone import InvalidPhone, normalize_phone

router = APIRouter(prefix="/channels", tags=["Channels (SMS)"])


class SmsIn(BaseModel):
    from_: str = Field(alias="from", max_length=20)
    text: str = Field(min_length=1, max_length=1600)
    message_id: str | None = Field(default=None, max_length=120)  # provider id = idempotency key
    language_hint: str | None = Field(default=None, max_length=8)

    model_config = {"populate_by_name": True}


def _simulator_number(raw: str) -> str:
    if not settings.SMS_SIMULATOR_ENABLED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The SMS simulator is turned off")
    try:
        phone = normalize_phone(raw)
    except InvalidPhone as exc:
        raise HTTPException(422, str(exc)) from exc
    if not phone.startswith(settings.SMS_SIMULATOR_PREFIX):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, f"The simulator only uses demo numbers ({settings.SMS_SIMULATOR_PREFIX}...)"
        )
    return phone


def _signed(request: Request, body: bytes) -> bool:
    """True for a correctly signed gateway call, False for an unsigned one; 401 for a bad signature."""
    signature = request.headers.get("x-rakshak-signature")
    if signature is None:
        return False
    if not settings.CHANNEL_WEBHOOK_SECRET:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Gateway webhooks are not configured")
    expected = "sha256=" + hmac.new(settings.CHANNEL_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad signature")
    return True


@router.post("/sms/inbound")
@limiter.limit(settings.RATE_LIMIT_AI)
async def sms_inbound(request: Request, db: DB):
    """One inbound SMS -> internal request (saved first) -> replies. Duplicate message ids are ignored."""
    body = await request.body()
    source = "sms_provider" if _signed(request, body) else "chat_sim"
    try:
        data = SmsIn.model_validate(json.loads(body or b"{}"))
    except Exception as exc:
        raise HTTPException(422, "Send JSON: {from, text, message_id?}") from exc
    caller = data.from_ if source == "sms_provider" else _simulator_number(data.from_)
    out = await run_in_threadpool(  # blocking work (database, rules, local AI) off the event loop
        channel_service.receive_sms,
        db, caller=caller, text=data.text, source=source, idempotency_key=data.message_id, language_hint=data.language_hint,
    )  # fmt: skip
    return {
        "request_id": out.request.request_id,
        "duplicate": out.duplicate,
        "status": out.request.status,
        "replies": out.replies if source == "chat_sim" else len(out.replies),
    }


@router.get("/sms/outbox")
def sms_outbox(db: DB, caller: str = Query(..., max_length=20), after: int = Query(0, ge=0)):
    """The SMS thread of a demo number (simulator only): what was sent and every reply, oldest first."""
    return {"messages": channel_service.thread(db, _simulator_number(caller), after)}


@router.get("/details/{token}")
def sms_details(token: str, db: DB):
    """The full explanation behind an SMS verdict, opened from the link in the SMS."""
    return channel_service.details(db, token)


# ------------------------------------------------------------------ voice (step 6 failure paths; Asterisk in step 5)
class CallEvent(BaseModel):
    event: str = Field(max_length=20)  # call_start | missed_call | digits | speech | hangup
    from_: str = Field(alias="from", max_length=40)  # +91..., or ext:1001 for a softphone
    call_id: str = Field(min_length=1, max_length=64)
    digits: str | None = Field(default=None, max_length=40)
    text: str | None = Field(default=None, max_length=1500)  # what Whisper heard
    language: str | None = Field(default=None, max_length=8)  # hi | en
    event_id: str | None = Field(default=None, max_length=120)  # idempotency key
    confidence: float | None = Field(default=None, ge=0, le=1)  # how sure speech-to-text was (0..1)

    model_config = {"populate_by_name": True}


@router.post("/voice/event", tags=["Channels (voice)"])
@limiter.limit(settings.RATE_LIMIT_AI)
async def voice_event(request: Request, db: DB):
    """One call event -> request saved first -> what to say next (`say`), whether to wait for keys or
    speech (`expect`) and whether to hang up. Duplicate event ids are ignored."""
    body = await request.body()
    source = "asterisk" if _signed(request, body) else "call_sim"
    try:
        data = CallEvent.model_validate(json.loads(body or b"{}"))
    except Exception as exc:
        raise HTTPException(422, "Send JSON: {event, from, call_id, digits?, text?, language?, event_id?}") from exc
    if source == "call_sim":
        _simulator_number(call_service.caller_phone(data.from_))
    out = await run_in_threadpool(
        call_service.handle_event,
        db, event=data.event, caller=data.from_, call_id=data.call_id, source=source, digits=data.digits,
        text=data.text, language=data.language, event_id=data.event_id, confidence=data.confidence,
    )  # fmt: skip
    return out.as_dict()


class CallbackResult(BaseModel):
    outcome: str = Field(pattern="^(answered|no_answer|busy|failed)$")
    error: str | None = Field(default=None, max_length=300)


@router.post("/voice/callbacks/claim", tags=["Channels (voice)"])
async def claim_callbacks(request: Request, db: DB, limit: int = Query(5, ge=1, le=20)):
    """Signed call-control app only: due call-backs with the lines to speak (status -> calling)."""
    if not _signed(request, await request.body()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Signed requests only")
    return {
        "callbacks": [
            {"id": str(cb.id), "phone": cb.phone, "reason": cb.reason, "language": cb.language, "script": cb.script,
             "attempt": cb.attempts}
            for cb in await run_in_threadpool(followup_service.claim, db, limit)
        ]
    }  # fmt: skip


@router.post("/voice/callbacks/{callback_id}/result", tags=["Channels (voice)"])
async def callback_result(callback_id: uuid.UUID, request: Request, db: DB):
    """Signed call-control app only: how the call-back went (not answered -> retried later)."""
    body = await request.body()
    if not _signed(request, body):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Signed requests only")
    try:
        data = CallbackResult.model_validate(json.loads(body or b"{}"))
    except Exception as exc:
        raise HTTPException(422, "Send JSON: {outcome: answered|no_answer|busy|failed, error?}") from exc
    cb = await run_in_threadpool(followup_service.result, db, callback_id, data.outcome, data.error)
    if cb is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Callback not found")
    return {"id": str(cb.id), "status": cb.status, "attempts": cb.attempts}
