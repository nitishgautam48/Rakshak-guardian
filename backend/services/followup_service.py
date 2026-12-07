"""Failure paths (docs/PROJECT_PLAN.md §10.2, §11 "failure drill"): nobody who reached out is dropped.

- Call-backs: a missed call, a call that dropped, a forwarded message checked for a caller (Path 2), and
  a call recorded while the backend was down each get a `Callback` row with the lines to speak.
  VOICE_CALLBACK_MODE=simulate shows the call in the /phone thread; with Asterisk (step 5) the
  call-control app claims due rows (`claim`) and reports the outcome (`result`, retried up to
  CALLBACK_MAX_ATTEMPTS).
- Abandoned reports: a report the victim consented to but left half-way (the call dropped, or no SMS for
  SMS_ABANDON_MINUTES) is saved as a case with what is known and sent to a responder, the victim gets a
  call-back, and their trusted contact an SMS (name and case number only).
- Call <-> SMS matching: "check a message" on a call waits CALL_MATCH_MINUTES for the forwarded SMS,
  then sends one reminder, then gives up.
- Calls recorded by Asterisk while the backend was down (VOICE_SPOOL_DIR) are processed on recovery:
  request saved, transcript (Whisper, when available), SMS and call-back.
`run_all` runs every 30 s from Celery beat (`rakshak.channel_followups`).
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import i18n
from backend.config import settings
from backend.models import Callback, CallMatch, ChannelRequest, DialogSession, EmergencyContact, Incident, User
from backend.services import dialog_service, extract
from backend.services.audit_service import record_audit_in
from backend.services.dialog_service import Reply
from backend.utils.logging import get_logger
from backend.utils.phone import InvalidPhone, mask_phone, normalize_phone
from backend.utils.redact import redact

log = get_logger(__name__)

ACTIVE_MATCH = ("waiting", "reminded")
COURTESY = ("missed_call", "call_drop")  # one pending courtesy call-back per number is enough


def now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def voice_language(language: str | None) -> str:
    """Calls are offered in Hindi and English (§10.2)."""
    return "hi" if language == "hi" else "en"


VOICE_DIR = Path(i18n.__file__).resolve().parent / "voice"


@lru_cache(maxsize=4)
def _voice_lines(language: str) -> dict[str, str]:
    data = json.loads((VOICE_DIR / f"{language}.json").read_text(encoding="utf-8"))
    data.pop("_meta", None)
    return data


def voice_text(template_id: str, language: str, **values: Any) -> str:
    """A spoken line (backend/i18n/voice/<hi|en>.json), falling back to English."""
    template = _voice_lines(voice_language(language)).get(template_id) or _voice_lines("en")[template_id]
    return template.format(**values) if values else template


def is_simulated(phone: str) -> bool:
    return settings.SMS_SIMULATOR_ENABLED and phone.startswith(settings.SMS_SIMULATOR_PREFIX)


def send_sms(db: Session, phone: str, reply: Reply, language: str) -> str:
    """One templated SMS (2-part limit applied): the thread for demo numbers, else the SMS provider."""
    from backend.services import channel_service, sms_service

    text, _ = channel_service.render(reply, language)
    if is_simulated(phone):
        channel_service.record_sms(db, phone, "out", text, reply.template_id)
        db.commit()
    else:
        sms_service.send_sms(phone, text, reply.template_id)
    return text


def log_call(db: Session, phone: str, text: str) -> None:
    """A call-log line in the /phone thread (demo numbers only)."""
    if is_simulated(phone):
        from backend.services.channel_service import record_sms

        record_sms(db, phone, "sys", text[:1500])


# ------------------------------------------------------------------ call-backs
def schedule_callback(
    db: Session, phone: str, reason: str, lines: list[tuple[str, dict[str, Any]]], language: str, *,
    delay_seconds: int = 0, request_id: int | None = None, incident_id: uuid.UUID | None = None,
) -> Callback:  # fmt: skip
    if reason in COURTESY:
        pending = db.scalar(
            select(Callback).where(Callback.phone == phone, Callback.status == "scheduled", Callback.reason.in_(COURTESY))
        )
        if pending is not None:
            return pending
    lang = voice_language(language)
    cb = Callback(
        phone=phone, reason=reason, language=lang, due_at=now() + timedelta(seconds=delay_seconds),
        script=[{"template_id": t, "text": voice_text(t, lang, **v)} for t, v in lines],
        request_id=request_id, incident_id=incident_id,
    )  # fmt: skip
    db.add(cb)
    db.flush()
    record_audit_in(db, "channel.callback_scheduled", None, reason=reason, phone=mask_phone(phone), callback_id=str(cb.id))
    db.commit()
    return cb


def cancel_courtesy_callbacks(db: Session, phone: str) -> int:
    """The person called again and got through: no need to call them back for the earlier attempt."""
    rows = db.scalars(
        select(Callback).where(Callback.phone == phone, Callback.status == "scheduled", Callback.reason.in_(COURTESY))
    ).all()
    for cb in rows:
        cb.status, cb.last_error = "cancelled", "caller reached us again"
    db.commit()
    return len(rows)


def run_due_callbacks(db: Session) -> int:
    """Simulate mode: due call-backs are 'made' into the /phone thread. (Asterisk mode: see `claim`.)"""
    # A call-back claimed by the call-control app that never reported back (it crashed mid-call) is retried.
    for cb in db.scalars(
        select(Callback).where(Callback.status == "calling", Callback.due_at < now() - timedelta(minutes=15))
    ).all():
        result(db, cb.id, "no_result", "the call-control app did not report back")
    if settings.VOICE_CALLBACK_MODE != "simulate":
        return 0
    done = 0
    for cb in db.scalars(select(Callback).where(Callback.status == "scheduled", Callback.due_at <= now())).all():
        cb.attempts += 1
        if is_simulated(cb.phone):
            log_call(db, cb.phone, "📞 1930X called you: " + " ".join(line["text"] for line in cb.script))
            cb.status, cb.done_at = "done", now()
            done += 1
        else:
            cb.status, cb.last_error = "failed", "no telephony yet (VOICE_CALLBACK_MODE=simulate)"
    db.commit()
    return done


def claim(db: Session, limit: int = 5) -> list[Callback]:
    """Asterisk mode: hand due call-backs to the call-control app (status -> calling)."""
    rows = db.scalars(
        select(Callback).where(Callback.status == "scheduled", Callback.due_at <= now()).order_by(Callback.due_at).limit(limit)
    ).all()
    for cb in rows:
        cb.status, cb.attempts = "calling", cb.attempts + 1
    db.commit()
    return list(rows)


def result(db: Session, callback_id: uuid.UUID, outcome: str, error: str | None = None) -> Callback | None:
    cb = db.get(Callback, callback_id)
    if cb is None:
        return None
    if outcome == "answered":
        cb.status, cb.done_at = "done", now()
    elif cb.attempts < settings.CALLBACK_MAX_ATTEMPTS:
        cb.status, cb.due_at, cb.last_error = "scheduled", now() + timedelta(minutes=2 * cb.attempts), (error or outcome)[:300]
    else:
        cb.status, cb.last_error = "failed", (error or outcome)[:300]
        record_audit_in(db, "channel.callback_failed", None, phone=mask_phone(cb.phone), reason=cb.reason)
    db.commit()
    return cb


# ------------------------------------------------------------------ abandoned reports
MISSING_VOICE = {"amount": "voice_q_amount", "fraud_time": "voice_q_time", "utr": "voice_q_utr",
                 "scammer_upi_or_phone": "voice_q_scammer"}  # fmt: skip


def abandon(db: Session, phone: str, reason: str) -> Incident | None:
    """A consented report left half-way: save it as a case for a responder, call back, tell the trusted
    contact. Before consent nothing is saved (D5), so nothing happens here."""
    state = dialog_service.load(db, phone)
    if not state or state.get("stage") not in ("collect", "confirm"):
        return None
    user = db.scalar(select(User).where(User.phone == phone))
    if user is None:
        return None
    state.setdefault("texts", []).append(f"[{reason}: report not finished, saved with the facts known]")
    dialog_service.finish(db, user, state)
    inc = db.get(Incident, uuid.UUID(state["incident_id"]))
    record_audit_in(db, "incident.dialog_abandoned", user.id, incident_id=inc.id, case_no=inc.case_no, reason=reason)
    dialog_service.end(db, phone, state, "abandoned", channel="voice" if reason == "call_drop" else "sms")
    language = state.get("language", user.language or "en")
    saved = voice_text("voice_case_saved", language, case_no=inc.case_no)
    if state.get("known"):  # " You told us: twenty thousand rupees, 10:42." - they need not start again
        saved += voice_text("voice_recap", language, facts=dialog_service.summary(state["known"], language, spoken=True))
    lines: list[tuple[str, dict[str, Any]]] = [("voice_callback_drop", {"saved": saved})]
    missing = [f for f in inc.missing_fields or [] if f in MISSING_VOICE]
    if inc.status == "awaiting_info" and missing:  # ask for it on the call-back; the answer updates the case
        lines.append(("voice_ask_missing", {"question": voice_text(MISSING_VOICE[missing[0]], language)}))
    else:
        lines.append(("voice_anything_else", {}))
    schedule_callback(
        db, phone, reason, lines, language, delay_seconds=settings.VOICE_CALLBACK_DELAY_SECONDS, incident_id=inc.id,
    )  # fmt: skip
    notify_trusted_contact(db, user, inc)
    return inc


def notify_trusted_contact(db: Session, user: User, inc: Incident) -> bool:
    """Name and case number only; the primary trusted contact (or the first one)."""
    contact = db.scalar(
        select(EmergencyContact)
        .where(EmergencyContact.user_id == user.id)
        .order_by(EmergencyContact.is_primary.desc(), EmergencyContact.created_at)
    )
    if contact is None:
        return False
    name = (user.name if user.name and user.name != "SMS user" else mask_phone(user.phone or ""))[:20]
    send_sms(db, contact.phone, Reply("sms_trusted_contact", {"name": name, "case_no": inc.case_no}), contact.language)
    record_audit_in(db, "incident.trusted_contact_told", user.id, incident_id=inc.id, case_no=inc.case_no)
    db.commit()
    return True


def run_idle_dialogs(db: Session) -> int:
    """SMS reports with no reply for SMS_ABANDON_MINUTES are saved and followed up."""
    cutoff = now() - timedelta(minutes=settings.SMS_ABANDON_MINUTES)
    rows = db.scalars(
        select(DialogSession).where(
            DialogSession.status == "active", DialogSession.channel == "sms", DialogSession.updated_at < cutoff
        )
    ).all()
    n = 0
    for row in rows:
        stage = (row.state or {}).get("stage")
        if stage in ("collect", "confirm"):
            n += abandon(db, row.phone, "abandoned") is not None
        elif _aware(row.updated_at) < now() - timedelta(hours=24):
            row.status = "expired"  # never consented: nothing was stored, nothing to follow up
            db.commit()
    return n


# ------------------------------------------------------------------ call <-> SMS matching (Path 2)
def open_match(db: Session, phone: str) -> CallMatch | None:
    return db.scalar(
        select(CallMatch)
        .where(CallMatch.phone == phone, CallMatch.status.in_(ACTIVE_MATCH), CallMatch.deadline >= now())
        .order_by(CallMatch.id.desc())
    )


def start_match(db: Session, phone: str, call_request: ChannelRequest, language: str) -> CallMatch:
    for old in db.scalars(select(CallMatch).where(CallMatch.phone == phone, CallMatch.status.in_(ACTIVE_MATCH))).all():
        old.status = "expired"
    m = CallMatch(phone=phone, call_request_id=call_request.id, language=voice_language(language),
                  deadline=now() + timedelta(minutes=settings.CALL_MATCH_MINUTES))  # fmt: skip
    db.add(m)
    db.commit()
    return m


def verdict_lines(analysis: Any, confidence: str | None, language: str, text: str = "") -> list[tuple[str, dict[str, Any]]]:
    """What a call says about a checked message: the same level and the same specific reasons as the SMS
    (backend/services/evidence.py), in natural spoken words, without reading out a score."""
    from backend.services import evidence
    from backend.services.channel_service import translate, verdict_key

    lang = voice_language(language)
    key = verdict_key(analysis.risk_level, confidence)
    ev = evidence.for_message(text) if text else evidence.Evidence()
    if key in ("sms_verdict_low", "sms_verdict_unsure") and ev.bank_alert:
        return [("voice_verdict_alert", {}), ("voice_sms_copy", {})]
    reason = ev.text(lang)
    if not reason and key != "sms_verdict_low":
        general = (analysis.reasons or [""])[0]
        if general and lang != "en":
            general = translate(general, lang) or ""
        reason = f" {general.rstrip('.। ')}{'।' if lang == 'hi' else '.'}" if general else ""
    return [(key.replace("sms_", "voice_"), {"reason": reason}), ("voice_sms_copy", {})]


def matched(db: Session, match: CallMatch, sms_request: ChannelRequest, analysis: Any, confidence: str | None) -> Callback:
    """The forwarded SMS arrived: the verdict SMS goes out as usual, and we call back to say it."""
    match.status, match.sms_request_id = "matched", sms_request.id
    lines = [("voice_callback_verdict", {}), *verdict_lines(analysis, confidence, match.language, sms_request.text or "")]
    return schedule_callback(db, match.phone, "verdict", lines, match.language, request_id=sms_request.id)


def run_call_matches(db: Session) -> dict[str, int]:
    out = {"reminded": 0, "expired": 0}
    for m in db.scalars(select(CallMatch).where(CallMatch.status.in_(ACTIVE_MATCH), CallMatch.deadline < now())).all():
        if m.status == "waiting":
            m.status, m.reminded_at = "reminded", now()
            m.deadline = now() + timedelta(minutes=settings.CALL_MATCH_MINUTES)
            send_sms(db, m.phone, Reply("sms_forward_reminder"), m.language)
            out["reminded"] += 1
        else:
            m.status = "expired"
            out["expired"] += 1
    db.commit()
    return out


# ------------------------------------------------------------------ calls recorded while the backend was down
CALL_NOTE = re.compile(r"^(?P<id>(?P<ts>\d{14})-[\w.]+)_(?P<caller>\+?\d{4,15})_(?P<lang>hi|en)$")


def process_spool(db: Session, limit: int = 50) -> int:
    """Calls recorded while the backend was down. Asterisk's dialplan fallback
    (deploy/asterisk/golden-hour-fallback.conf) leaves `<UTC time>-<uniqueid>_<caller>_<lang>.call` next
    to `<UTC time>-<uniqueid>.wav`; the call-control app (step 5) may leave `<id>.json` notes instead.
    Each note becomes a request (idempotent), gets a transcript when Whisper is available, an SMS and a
    call-back; the note is then renamed to .done (or .failed)."""
    spool = Path(settings.VOICE_SPOOL_DIR)
    if not spool.is_dir():
        return 0
    n = 0
    for note in sorted([*spool.glob("*.call"), *spool.glob("*.json")])[:limit]:
        if now().timestamp() - note.stat().st_mtime < 90:
            continue  # Asterisk may still be recording (max 60 s)
        try:
            n += _process_note(db, note)
        except Exception as exc:  # one bad file must not block the others
            db.rollback()
            log.error("voice spool %s failed: %s", note.name, exc)
            note.rename(note.with_suffix(".failed"))
    return n


def _note_meta(note: Path) -> dict[str, Any]:
    if note.suffix == ".json":
        return json.loads(note.read_text(encoding="utf-8"))
    m = CALL_NOTE.match(note.stem)
    if not m:
        raise ValueError(f"unexpected note name {note.name}")
    ts = datetime.strptime(m["ts"], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    return {"caller": m["caller"], "received_at": ts.isoformat(), "recording": f"{m['id']}.wav", "language": m["lang"]}


def _process_note(db: Session, note: Path) -> int:
    meta = _note_meta(note)
    key = f"offline:{note.stem}"[:120]
    if db.scalar(select(ChannelRequest.id).where(ChannelRequest.idempotency_key == key)):
        note.rename(note.with_suffix(".done"))
        return 0
    try:
        phone = normalize_phone(_caller(str(meta.get("caller", ""))))
    except InvalidPhone:
        log.warning("voice spool %s: caller %r is not a phone number", note.name, meta.get("caller"))
        note.rename(note.with_suffix(".failed"))
        return 0
    try:
        received = datetime.fromisoformat(str(meta.get("received_at")).replace("Z", "+00:00"))
    except ValueError:
        received = datetime.fromtimestamp(note.stat().st_mtime, UTC)
    language = voice_language(meta.get("language"))
    wav = note.with_name(os.path.basename(str(meta.get("recording") or f"{note.stem}.wav")))
    text = _transcribe(wav, language)
    req = ChannelRequest(
        channel="voice", source="asterisk_offline", caller=phone, kind="voice_recording", received_at=received,
        text=redact(text)[0] if text else None, audio_url=str(wav) if wav.exists() else None, language_hint=language,
        idempotency_key=key, status="received", intent="offline_call",
    )  # fmt: skip
    db.add(req)
    db.commit()
    local = (_aware(received) + extract.IST).strftime("%H:%M")
    send_sms(db, phone, Reply("sms_offline_followup", {"time": local}), language)
    schedule_callback(db, phone, "offline", [("voice_callback_offline", {"time": local})], language, request_id=req.id)
    req.status, req.processed_at = "processed", now()
    db.commit()
    note.rename(note.with_suffix(".done"))
    return 1


def _caller(raw: str) -> str:
    return extension_phone(raw) or raw


def _transcribe(wav: Path, language: str) -> str:
    if not settings.VOICE_ENABLED or not wav.exists() or wav.stat().st_size < 1000:
        return ""
    try:
        from backend.voice import stt

        return stt.transcribe(wav.read_bytes(), suffix=".wav", language=language).text[:1500]
    except Exception as exc:  # Whisper not installed / still loading: the call-back still happens
        log.info("offline recording not transcribed: %s", exc)
        return ""


def extension_phone(caller: str) -> str | None:
    """Softphone extension (ext:1001 / 1001) -> its demo phone number (VOICE_EXTENSION_PHONES)."""
    ext = caller.removeprefix("ext:").strip()
    for pair in settings.VOICE_EXTENSION_PHONES.split(","):
        k, _, v = pair.strip().partition(":")
        if k and k == ext and v:
            return v.strip()
    return None


# ------------------------------------------------------------------ the beat job
def run_all(db: Session) -> dict[str, Any]:
    return {
        "matches": run_call_matches(db),
        "abandoned": run_idle_dialogs(db),
        "offline_calls": process_spool(db),
        "callbacks": run_due_callbacks(db),
    }
