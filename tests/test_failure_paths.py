"""Step 6: failure paths and link-on-call (docs/PROJECT_PLAN.md §10.2 Path 2, spoken-link fallback, §11 drill).

One test (or more) per failure path in Prompt 6:
- SMS <-> call matching (verdict spoken on a call-back + SMS copy; one reminder if nothing arrives);
- spoken-link converter with read-back; shortened links -> forward instead;
- LLM down -> rule-engine reply and the case is still created (llm_used = false);
- call drop / abandonment -> request kept, call-back scheduled, trusted contact SMS;
- backend unreachable -> calls recorded by Asterisk are processed on recovery;
- Prometheus: dependency gauges and alert rules for API / Ollama down.
"""

import hashlib
import hmac
import itertools
import json
import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import yaml

from backend.config import settings
from backend.services import spoken_link

_numbers = itertools.count(20001)
_calls = itertools.count(1)
PHISH = "Dear customer your SBI account will be blocked today. Update KYC now at http://sbi-kyc-update.xyz/claim"


def demo_number() -> str:
    return f"+9190000{next(_numbers):05d}"


def sms(client, phone, text):
    r = client.post("/channels/sms/inbound", json={"from": phone, "text": text})
    assert r.status_code == 200, r.text
    return r.json()


def call(client, phone, event, call_id, **extra):
    r = client.post("/channels/voice/event", json={"event": event, "from": phone, "call_id": call_id, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def new_call() -> str:
    return f"call-{next(_calls)}-{uuid.uuid4().hex[:6]}"


def said(out) -> str:
    return " ".join(s["text"] for s in out["say"])


def db():
    from backend.database.session import SessionLocal

    return SessionLocal()


def callbacks(phone):
    from backend.models import Callback

    with db() as s:
        return s.query(Callback).filter(Callback.phone == phone).order_by(Callback.created_at).all()


def thread(client, phone):
    return [m for m in client.get("/channels/sms/outbox", params={"caller": phone}).json()["messages"]]


def run_followups():
    from backend.services import followup_service

    with db() as s:
        return followup_service.run_all(s)


@pytest.fixture
def due_now(monkeypatch):
    """Call-backs due at once (the delay is for real calls) and made in simulate mode."""
    monkeypatch.setattr(settings, "VOICE_CALLBACK_DELAY_SECONDS", 0)
    monkeypatch.setattr(settings, "VOICE_CALLBACK_MODE", "simulate")


# ------------------------------------------------------------------ spoken-link converter
@pytest.mark.parametrize(
    "spoken, url",
    [
        ("s b i dash k y c dot x y z", "sbi-kyc.xyz"),
        ("the link is sbi dash kyc dash update dot xyz slash login", "sbi-kyc-update.xyz/login"),
        ("एसबीआई डैश केवाईसी डॉट एक्सवाईज़ेड", "sbi-kyc.xyz"),
        ("लिंक है पेटीएम डॉट कॉम", "paytm.com"),
        ("एस बी आई हाइफ़न रिवॉर्ड डॉट इन", "sbi-reward.in"),
        ("www dot paytm dash reward dot in", "www.paytm-reward.in"),
        ("h t t p s colon slash slash secure dash sbi dot online", "https://secure-sbi.online"),
        ("amazon point in.", "amazon.in"),
    ],
)
def test_spoken_link_is_converted(spoken, url):
    link = spoken_link.convert(spoken)
    assert link is not None and link.url == url and not link.shortened


@pytest.mark.parametrize("spoken", ["mera paisa chala gaya", "yes", "मेरे पैसे चले गए", "dot dot", ""])
def test_speech_that_is_not_a_link_is_refused(spoken):
    assert spoken_link.convert(spoken) is None


def test_shortened_link_is_flagged_and_read_back_is_spelled():
    link = spoken_link.convert("bit dot ly slash abc one two")
    assert link.url == "bit.ly/abc12" and link.shortened
    assert spoken_link.spell("sbi-kyc.xyz/login", "en") == "s b i dash k y c dot x y z slash l o g i n"
    assert spoken_link.spell("sbi-kyc.xyz", "hi") == "s b i डैश k y c डॉट x y z"


# ------------------------------------------------------------------ Path 2: SMS <-> call matching
def test_check_a_message_on_a_call_then_forwarded_sms_is_checked_and_spoken_on_a_call_back(client, due_now):
    phone, cid = demo_number(), new_call()
    hello = call(client, phone, "call_start", cid, language="en")
    assert "automated assistant" in said(hello) and "what happened" in said(hello) and hello["expect"] == "speech"
    ask = call(client, phone, "speech", cid, text="I got a message, can you check if it is real?")  # free speech
    assert "Read the message out to me" in said(ask) and "forward it to 1930X" in said(ask)
    assert call(client, phone, "hangup", cid)["status"] == "processed"
    assert callbacks(phone) == []  # hanging up to forward the message is expected, not a dropped call

    out = sms(client, phone, PHISH)  # forwarded within CALL_MATCH_MINUTES
    assert out["replies"][0].startswith("DANGER")  # the SMS copy of the verdict
    [cb] = callbacks(phone)
    assert cb.reason == "verdict" and cb.status == "scheduled"
    assert "result for the message you forwarded" in cb.script[0]["text"] and "Warning" in cb.script[1]["text"]
    assert run_followups()["callbacks"] >= 1
    assert callbacks(phone)[0].status == "done"
    assert any(m["direction"] == "sys" and m["text"].startswith("📞 1930X called you") for m in thread(client, phone))


def test_no_sms_after_check_a_message_gets_one_reminder_then_stops(client):
    from backend.models import CallMatch

    phone, cid = demo_number(), new_call()
    call(client, phone, "call_start", cid, language="en")
    call(client, phone, "digits", cid, digits="2")

    def expire():
        with db() as s:
            m = s.query(CallMatch).filter(CallMatch.phone == phone).one()
            m.deadline = datetime.now(UTC) - timedelta(seconds=1)
            s.commit()
            return m.id

    expire()
    assert run_followups()["matches"]["reminded"] >= 1
    reminders = [m for m in thread(client, phone) if m["template_id"] == "sms_forward_reminder"]
    assert len(reminders) == 1 and "1930X" in reminders[0]["text"]
    expire()
    run_followups()
    with db() as s:
        assert s.query(CallMatch).filter(CallMatch.phone == phone).one().status == "expired"
    assert len([m for m in thread(client, phone) if m["template_id"] == "sms_forward_reminder"]) == 1  # only one
    out = sms(client, phone, PHISH)  # a late SMS is an ordinary check, with no call-back
    assert out["replies"][0].startswith("DANGER") and callbacks(phone) == []


def test_spoken_link_on_the_call_is_read_back_then_checked(client):
    phone, cid = demo_number(), new_call()
    call(client, phone, "call_start", cid, language="en")
    call(client, phone, "digits", cid, digits="2")
    back = call(client, phone, "speech", cid, text="s b i dash k y c dash update dot x y z slash claim")
    assert "I heard: s b i dash k y c dash u p d a t e dot x y z slash c l a i m" in said(back)
    assert back["expect"] == "speech"  # "is that right?" - answered yes / no by voice (or 1 / 2)
    again = call(client, phone, "speech", cid, text="no that is wrong")
    assert "say the link again" in said(again)
    call(client, phone, "speech", cid, text="s b i dash k y c dash update dot x y z slash claim")
    verdict = call(client, phone, "speech", cid, text="yes")
    assert "Warning. This looks like a scam" in said(verdict) and "SMS" in said(verdict)
    assert "anything else" in said(verdict) and verdict["expect"] == "speech"
    bye = call(client, phone, "speech", cid, text="no thanks")
    assert "Goodbye" in said(bye) and bye["hangup"] is True
    texts = [m["text"] for m in thread(client, phone) if m["direction"] == "out"]
    assert any(t.startswith("DANGER") for t in texts) and any("#d=" in t for t in texts)  # SMS copy + details link
    assert call(client, phone, "hangup", cid)["status"] == "processed" and callbacks(phone) == []


def test_spoken_short_link_or_unclear_speech_asks_to_forward(client):
    phone, cid = demo_number(), new_call()
    call(client, phone, "call_start", cid, language="hi")
    call(client, phone, "digits", cid, digits="2")
    short = call(client, phone, "speech", cid, text="bit dot ly slash x y z")
    assert "छोटा किया गया लिंक" in said(short) and "1930X" in said(short) and short["hangup"]

    phone2, cid2 = demo_number(), new_call()
    call(client, phone2, "call_start", cid2, language="en")
    call(client, phone2, "digits", cid2, digits="2")
    unclear = call(client, phone2, "speech", cid2, text="hmm one second")
    assert "could not catch a link" in said(unclear)

    phone3, cid3 = demo_number(), new_call()  # changed their mind: money was taken after all
    call(client, phone3, "call_start", cid3, language="en")
    call(client, phone3, "digits", cid3, digits="2")
    report = call(client, phone3, "speech", cid3, text="my money is gone what do I do")
    assert "call 1930" in said(report) and "Shall I write down your complaint" in said(report)


# ------------------------------------------------------------------ LLM down (drill 1)
def test_llm_down_rules_still_reply_and_the_case_is_created(client, notify_outbox, monkeypatch):
    from backend.models import AuditLog, ChannelRequest

    monkeypatch.setattr(settings, "LLM_ENABLED", True)  # on, but Ollama is unreachable in the tests
    phone = demo_number()
    out = sms(client, phone, PHISH)
    assert out["replies"][0].startswith("DANGER")  # rule engine verdict
    with db() as s:
        req = s.query(ChannelRequest).filter(ChannelRequest.caller == phone).one()
        assert req.status == "processed" and req.llm_used is False

    for text in ("FRAUD", "YES", "the man on the phone said it was for my son, I trusted him", "Rs 20000", "10 min ago",
                 "UTR 412345678901", "a.b@ybl", "1"):  # fmt: skip
        sms(client, phone, text)
    with db() as s:
        from backend.models import Incident

        inc = s.query(Incident).filter(Incident.phone == phone).one()
        assert inc.status == "awaiting_approval" and inc.amount == 20000 and inc.llm_used is False
        assert (
            s.query(AuditLog).filter(AuditLog.incident_id == inc.id, AuditLog.action == "incident.llm_unavailable").count() == 1
        )
    from backend.services.incident_service import to_dict

    assert to_dict(inc)["llm_used"] is False  # the responder desk shows "facts read by the rules only"


# ------------------------------------------------------------------ call drop / abandonment (drill 2)
def _add_trusted_contact(phone, contact_phone):
    from backend.models import EmergencyContact, User

    with db() as s:
        user = s.query(User).filter(User.phone == phone).one()
        user.name = "Ramesh"
        s.add(EmergencyContact(user_id=user.id, name="Sunita", phone=contact_phone, language="hi", is_primary=True))
        s.commit()


def test_call_drop_mid_report_saves_the_case_calls_back_and_tells_the_trusted_contact(client, notify_outbox, due_now):
    from backend.models import AuditLog

    phone, contact = demo_number(), demo_number()
    for text in ("FRAUD", "YES", "Rs 20000"):  # the report started on SMS ...
        sms(client, phone, text)
    _add_trusted_contact(phone, contact)
    cid = new_call()  # ... continued on a call that drops
    call(client, phone, "call_start", cid, language="en")
    call(client, phone, "hangup", cid)

    with db() as s:
        from backend.models import Incident

        inc = s.query(Incident).filter(Incident.phone == phone).one()
        assert inc.amount == 20000 and inc.status in ("awaiting_info", "awaiting_approval")
        assert "call_drop" in inc.transcript
        assert (
            s.query(AuditLog).filter(AuditLog.incident_id == inc.id, AuditLog.action == "incident.dialog_abandoned").count() == 1
        )
    [cb] = callbacks(phone)
    assert cb.reason == "call_drop" and f"case {inc.case_no}" in cb.script[0]["text"]
    told = [m for m in thread(client, contact) if m["template_id"] == "sms_trusted_contact"]
    assert len(told) == 1 and "Ramesh" in told[0]["text"] and str(inc.case_no) in told[0]["text"]
    assert "20000" not in told[0]["text"] and "20,000" not in told[0]["text"]  # name and case number only
    assert any(n["template"] in ("case_received", "case_info_needed") for n in notify_outbox)  # victim told too


def test_call_that_ends_before_any_choice_gets_a_call_back_but_a_finished_one_does_not(client, due_now):
    phone, cid = demo_number(), new_call()
    call(client, phone, "call_start", cid, language="hi")
    call(client, phone, "hangup", cid)
    [cb] = callbacks(phone)
    assert cb.reason == "call_drop" and "कॉल कट गई" in cb.script[0]["text"]

    phone2, cid2 = demo_number(), new_call()
    call(client, phone2, "call_start", cid2, language="en")
    status = call(client, phone2, "speech", cid2, text="what happened to my complaint?")
    assert "No case found" in said(status) and "anything else" in said(status) and not status["hangup"]
    assert call(client, phone2, "speech", cid2, text="nahi bas")["hangup"]
    call(client, phone2, "hangup", cid2)
    assert callbacks(phone2) == []


def test_missed_call_gets_one_call_back_and_an_sms_and_calling_again_cancels_it(client, monkeypatch):
    monkeypatch.setattr(settings, "VOICE_CALLBACK_DELAY_SECONDS", 20)
    phone = demo_number()
    call(client, phone, "missed_call", new_call())
    call(client, phone, "missed_call", new_call())
    [cb] = callbacks(phone)  # one pending courtesy call-back, not two
    assert cb.reason == "missed_call" and cb.status == "scheduled"
    assert cb.due_at.replace(tzinfo=UTC) > datetime.now(UTC) + timedelta(seconds=5)
    assert [m["template_id"] for m in thread(client, phone)].count("sms_missed_call") == 2
    call(client, phone, "call_start", new_call(), language="en")  # they got through
    assert callbacks(phone)[0].status == "cancelled"


def test_sms_report_left_half_way_is_saved_after_the_idle_time(client, notify_outbox, due_now):
    from backend.models import DialogSession

    phone, quiet = demo_number(), demo_number()
    for text in ("FRAUD", "YES", "Rs 7500 10 min ago"):
        sms(client, phone, text)
    for text in ("FRAUD",):  # never consented: nothing may be saved
        sms(client, quiet, text)
    with db() as s:
        for row in s.query(DialogSession).filter(DialogSession.phone.in_([phone, quiet])):
            row.updated_at = datetime.now(UTC) - timedelta(minutes=settings.SMS_ABANDON_MINUTES + 1)
        s.commit()
    assert run_followups()["abandoned"] >= 1
    from backend.models import Incident

    with db() as s:
        assert s.query(Incident).filter(Incident.phone == phone).one().amount == 7500
        assert s.query(Incident).filter(Incident.phone == quiet).count() == 0
    assert [cb.reason for cb in callbacks(phone)] == ["abandoned"] and callbacks(quiet) == []


# ------------------------------------------------------------------ backend unreachable (drill 3)
def test_calls_recorded_while_down_are_processed_on_recovery(client, tmp_path, monkeypatch, due_now):
    from backend.models import ChannelRequest

    monkeypatch.setattr(settings, "VOICE_SPOOL_DIR", str(tmp_path))
    phone = demo_number()
    marker = tmp_path / f"20261205083000-1733387400.42_{phone}_hi.call"  # written by the Asterisk dialplan
    marker.touch()
    (tmp_path / "20261205083000-1733387400.42.wav").write_bytes(b"RIFF" + b"\0" * 2000)
    note = tmp_path / "abc123.json"  # written by the call-control app
    note.write_text(json.dumps({"caller": "ext:1002", "received_at": "2026-12-05T08:31:00Z", "language": "en"}))
    fresh = tmp_path / f"20261205083100-1733387460.43_{phone}_hi.call"
    fresh.touch()
    old = time.time() - 300
    for p in (marker, note):
        os.utime(p, (old, old))  # `fresh` may still be recording: left for the next run

    assert run_followups()["offline_calls"] == 2
    assert run_followups()["offline_calls"] == 0  # idempotent
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".done") == sorted(
        [marker.with_suffix(".done").name, note.with_suffix(".done").name]
    )
    assert fresh.exists()
    with db() as s:
        reqs = s.query(ChannelRequest).filter(ChannelRequest.source == "asterisk_offline").all()
        assert {r.caller for r in reqs} >= {phone, "+919000023456"} and all(r.status == "processed" for r in reqs)
    texts = [m["text"] for m in thread(client, phone)]
    assert any("14:00" in t and "1930" in t for t in texts)  # 08:30 UTC = 14:00 IST, in the SMS
    assert any(t.startswith("📞 1930X called you") and "14:00" in t for t in texts)  # and on the call-back


# ------------------------------------------------------------------ gateway safety + call-control API
def _sign(body: bytes) -> dict:
    return {"Content-Type": "application/json",
            "X-Rakshak-Signature": "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()}  # fmt: skip


def test_voice_events_from_real_numbers_need_a_signature(client, monkeypatch):
    real = "+919820144120"
    r = client.post("/channels/voice/event", json={"event": "call_start", "from": real, "call_id": "c1"})
    assert r.status_code == 403
    assert call(client, "ext:1001", "call_start", new_call(), language="en")["say"]  # softphone -> demo number
    monkeypatch.setattr(settings, "CHANNEL_WEBHOOK_SECRET", "s3cret")
    body = json.dumps({"event": "call_start", "from": real, "call_id": new_call(), "language": "hi"}).encode()
    r = client.post("/channels/voice/event", content=body, headers=_sign(body))
    assert r.status_code == 200 and "स्वचालित सहायक" in said(r.json())
    r = client.post("/channels/voice/event", content=body, headers={**_sign(body), "X-Rakshak-Signature": "sha256=00"})
    assert r.status_code == 401


def test_duplicate_call_events_are_ignored(client):
    phone, cid = demo_number(), new_call()
    first = call(client, phone, "digits", cid, digits="3", event_id="evt-1")
    again = call(client, phone, "digits", cid, digits="3", event_id="evt-1")
    assert again["duplicate"] and again["request_id"] == first["request_id"] and again["say"] == []


def test_call_control_claims_call_backs_and_retries_unanswered_ones(client, monkeypatch):
    monkeypatch.setattr(settings, "CHANNEL_WEBHOOK_SECRET", "s3cret")
    monkeypatch.setattr(settings, "VOICE_CALLBACK_DELAY_SECONDS", 0)
    monkeypatch.setattr(settings, "CALLBACK_MAX_ATTEMPTS", 2)
    phone = demo_number()
    call(client, phone, "missed_call", new_call())
    assert client.post("/channels/voice/callbacks/claim").status_code == 401  # unsigned
    got = client.post("/channels/voice/callbacks/claim?limit=20", content=b"", headers=_sign(b"")).json()["callbacks"]
    mine = [c for c in got if c["phone"] == phone]
    assert len(mine) == 1 and mine[0]["script"][0]["template_id"] == "voice_callback_missed"
    cid = mine[0]["id"]
    body = json.dumps({"outcome": "no_answer"}).encode()
    r = client.post(f"/channels/voice/callbacks/{cid}/result", content=body, headers=_sign(body)).json()
    assert r["status"] == "scheduled"  # tried again later
    with db() as s:
        from backend.models import Callback

        cb = s.get(Callback, uuid.UUID(cid))
        cb.status, cb.attempts = "calling", 2
        s.commit()
    r = client.post(f"/channels/voice/callbacks/{cid}/result", content=body, headers=_sign(body)).json()
    assert r["status"] == "failed"


def test_a_failing_call_event_still_gives_the_safety_line(client, monkeypatch):
    from backend.services import call_service

    def boom(*a, **k):
        raise RuntimeError("database hiccup")

    monkeypatch.setattr(call_service, "_route", boom)
    out = call(client, demo_number(), "digits", new_call(), digits="2")
    assert out["status"] == "failed" and "1930" in said(out) and out["hangup"]


# ------------------------------------------------------------------ monitoring
def test_dependency_gauges_and_alert_rules():
    from backend.utils.metrics import dependency_metrics

    text = dependency_metrics(max_age=0).decode()
    assert 'rakshak_dependency_up{dependency="ollama"} 0' in text  # no Ollama in the tests
    assert 'rakshak_dependency_up{dependency="database"} 1' in text
    assert "rakshak_callbacks_overdue" in text and "rakshak_voice_spool_pending" in text
    root = os.path.join(os.path.dirname(__file__), "..", "deploy", "prometheus", "alerts.yml")
    rules = {r["alert"]: r for g in yaml.safe_load(open(root, encoding="utf-8"))["groups"] for r in g["rules"]}
    assert rules["RakshakApiDown"]["expr"].startswith('up{job="rakshak-api"}')
    assert rules["OllamaDown"]["expr"] == 'rakshak_dependency_up{dependency="ollama"} == 0'
    for name in ("OllamaDown", "DatabaseDown", "CallbacksOverdue", "OfflineCallsWaiting"):
        metric = rules[name]["expr"].split("{")[0].split(" ")[0]
        assert metric in text, (name, metric)  # every alert uses a metric the API really exports


def test_spoken_lines_exist_in_hindi_and_english_with_the_same_placeholders():
    import string

    from backend.services.followup_service import VOICE_DIR

    en, hi = (json.loads((VOICE_DIR / f"{c}.json").read_text(encoding="utf-8")) for c in ("en", "hi"))
    en.pop("_meta"), hi.pop("_meta")
    assert set(en) == set(hi) and len(en) >= 20
    fields = lambda s: {f for _, f, _, _ in string.Formatter().parse(s) if f}  # noqa: E731
    for key, text in en.items():
        assert fields(hi[key]) == fields(text), key
        assert ("1930" in text) <= ("1930" in hi[key]), key  # the helpline is never dropped


# ------------------------------------------------------------------ leftovers: slow AI, case numbers
def test_a_slow_ai_does_not_hold_up_the_sms_reply(client, monkeypatch):
    import httpx

    from backend.ai import ollama_client as oc
    from backend.models import ChannelRequest

    monkeypatch.setattr(settings, "LLM_ENABLED", True)
    monkeypatch.setattr(settings, "CHANNEL_LLM_TIMEOUT_SECONDS", 2)
    llm = oc.get_ollama()
    monkeypatch.setattr(llm, "has_model", lambda model: True)
    budgets, loads = [], []

    def model_still_loading(url, json=None, timeout=None, **kw):
        budgets.append(timeout)
        raise httpx.ReadTimeout("model still loading")

    monkeypatch.setattr(llm._client, "post", model_still_loading)
    monkeypatch.setattr(llm, "preload_async", lambda model: loads.append(model))
    phone, started = demo_number(), time.monotonic()
    out = sms(client, phone, PHISH)
    assert out["replies"][0].startswith("DANGER") and time.monotonic() - started < 10  # the rules answer at once
    assert budgets and all(isinstance(t, httpx.Timeout) and t.read <= 2 for t in budgets)  # never the 180 s default
    assert loads  # the model keeps loading in the background for the next message
    with db() as s:
        assert s.query(ChannelRequest).filter(ChannelRequest.caller == phone).one().llm_used is False


def test_llm_time_limit_only_applies_inside_the_block(monkeypatch):
    from backend.ai import ollama_client as oc

    assert oc._remaining() is None
    with oc.llm_time_limit(0.5):
        assert 0 < oc._remaining() <= 0.5
        monkeypatch.setattr(settings, "LLM_ENABLED", True)
        llm = oc.get_ollama()
        monkeypatch.setattr(llm, "has_model", lambda model: True)
        monkeypatch.setattr(llm._client, "post", lambda *a, **k: pytest.fail("no call without time left"))
        with pytest.raises(oc.LLMUnavailable):
            llm.chat([{"role": "user", "content": "hi"}])  # under 1 s left: rules only, no request at all
    assert oc._remaining() is None


def test_case_numbers_are_never_reused_after_a_case_is_deleted(client, notify_outbox):
    from backend.models import Incident

    def report(phone):
        for text in ("FRAUD", "YES", "Rs 5000 10 min ago UTR 412345678901 to a.b@ybl", "1"):
            sms(client, phone, text)
        with db() as s:
            return s.query(Incident).filter(Incident.phone == phone).one().case_no

    first = report(demo_number())
    newest_phone = demo_number()
    deleted = report(newest_phone)
    assert deleted > first
    sms(client, newest_phone, "STOP")  # the newest case is deleted ...
    assert report(demo_number()) > deleted  # ... and its number is not given to the next victim
