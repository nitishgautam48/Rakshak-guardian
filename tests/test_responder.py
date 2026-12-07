"""Step 3: responder actions and queue, notifications on every status change, SLA rules."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from backend.services import notification_service as ns

SCAM = "Approve the UPI collect request from verify.kyc@ybl to get your Rs 5000 refund. Call 9876501234 now."


def _user(client, register, role="user", phone="auto", email=None):
    from backend.database.session import SessionLocal
    from backend.models import User

    email = email or f"{role}-{uuid.uuid4().hex[:8]}@example.com"
    data = register(email)
    with SessionLocal() as db:
        u = db.get(User, uuid.UUID(data["user"]["id"]))
        u.role = role
        u.phone = ("+9198" + str(uuid.uuid4().int)[:8]) if phone == "auto" else phone
        db.commit()
    token = client.post("/auth/login", json={"email": email, "password": "Passw0rd!x"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, data["user"]["id"]


def _facts(minutes_ago=20, amount=48_000):
    return {
        "fraud_time": (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat(),
        "amount": amount,
        "utr": "412345678901",
        "bank": "Demo Bank",
    }


def _ready(client, h, **extra):
    aid = client.post("/analyze/message", headers=h, json={"message_text": SCAM}).json()["analysis_id"]
    inc = client.post(f"/analyze/history/{aid}/incident", headers=h, json={**_facts(), **extra}).json()
    return client.post(f"/incidents/{inc['id']}/submit", headers=h, json={"consent": True}).json()


@pytest.fixture
def victim(client, register):
    return _user(client, register)


@pytest.fixture
def responder(client, register):
    return _user(client, register, role="responder")


def _templates(outbox):
    return [m["template"] for m in outbox]


# ------------------------------------------------------------------ queue and case card
def test_queue_is_sorted_by_priority_and_shows_reasons(client, register, responder):
    h1, _ = _user(client, register)
    h2, _ = _user(client, register)
    calm = _ready(client, h1, amount=900)
    urgent = client.post("/incidents", headers=h2, json={**_facts(minutes_ago=50, amount=150_000), "scammer_upi": "x.y@ybl"})
    urgent = client.post(f"/incidents/{urgent.json()['id']}/submit", headers=h2, json={"consent": True}).json()
    q = client.get("/incidents/queue", headers=responder[0]).json()
    ids = [c["id"] for c in q]
    assert ids.index(urgent["id"]) < ids.index(calm["id"])
    top = next(c for c in q if c["id"] == urgent["id"])
    assert top["priority_reasons"][0].endswith("min left in golden hour") and "₹1,50,000" in top["priority_reasons"]
    assert top["minutes_in_status"] == 0
    assert client.get("/incidents/queue", headers=h1).status_code == 403  # victims cannot see the queue
    draft = client.post("/incidents", headers=h1, json={"amount": 100}).json()
    assert draft["id"] not in [c["id"] for c in client.get("/incidents/queue", headers=responder[0]).json()]


def test_case_card_has_summary_sources_confidence_and_trail(client, victim, responder):
    inc = _ready(client, victim[0])
    card = client.get(f"/incidents/{inc['id']}", headers=responder[0]).json()
    assert "₹48,000 lost" in card["summary"] and "verify.kyc@ybl" in card["summary"]
    assert "All details for filing are present." in card["summary"]
    assert "collect request from verify.kyc@ybl" in card["field_sources"]["scammer_upi"]
    assert card["field_sources"]["amount"] == "entered by victim (web)" and card["field_confidence"]["amount"] == 1.0
    assert card["field_confidence"]["scammer_upi"] == 0.9
    actions = [e["action"] for e in card["history"]]
    assert actions[:2] == ["incident.created", "incident.status"] and "incident.review_started" in actions
    # Opening the case tells the victim it is under review (only once).
    client.get(f"/incidents/{inc['id']}", headers=responder[0])
    templates = [n["template_id"] for n in client.get(f"/incidents/{inc['id']}", headers=responder[0]).json()["notifications"]]
    assert templates == ["case_received", "case_under_review"]


# ------------------------------------------------------------------ actions
def test_edit_and_approve_files_and_notifies_every_step(client, victim, responder, notify_outbox):
    inc = _ready(client, victim[0])
    r = client.post(
        f"/incidents/{inc['id']}/approve",
        headers=responder[0],
        json={"note": "amount corrected from bank SMS", "changes": {"amount": 47_500}},
    )
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "bank_hold_requested" and done["amount"] == 47_500
    assert done["field_sources"]["amount"] == "edited by responder"
    assert _templates(notify_outbox) == ["case_received", "case_filed", "case_bank_hold"]
    filed = next(m for m in notify_outbox if m["template"] == "case_filed")
    assert done["ncrp_ack"] in filed["text"] and "cybercrime.gov.in" in filed["text"]
    assert all(n["status"] == "sent" and n["attempts"] == 1 for n in done["notifications"])
    assert any(e["action"] == "incident.updated" and e["details"]["role"] == "responder" for e in done["history"])


def test_reject_needs_reason_and_tells_victim(client, victim, responder, notify_outbox):
    inc = _ready(client, victim[0])
    url = f"/incidents/{inc['id']}/reject"
    assert client.post(url, headers=responder[0], json={"reason": " "}).status_code == 422
    done = client.post(url, headers=responder[0], json={"reason": "Duplicate of case 4821"}).json()
    assert done["status"] == "rejected" and done["status_reason"] == "Duplicate of case 4821"
    msg = notify_outbox[-1]
    assert msg["template"] == "case_rejected" and "Duplicate of case 4821" in msg["text"] and "1930" in msg["text"]
    trail = [e for e in done["history"] if e["action"] == "incident.status" and e["details"]["to_status"] == "rejected"]
    assert trail[0]["details"]["reason"] == "Duplicate of case 4821"


def test_escalate_then_approve(client, victim, responder, notify_outbox):
    inc = _ready(client, victim[0])
    esc = client.post(f"/incidents/{inc['id']}/escalate", headers=responder[0], json={"reason": "Senior citizen, large amount"})
    assert esc.json()["status"] == "escalated" and notify_outbox[-1]["template"] == "case_escalated"
    done = client.post(f"/incidents/{inc['id']}/approve", headers=responder[0], json={}).json()
    assert done["status"] == "bank_hold_requested"


def test_ask_victim_round_trip(client, victim, responder, notify_outbox):
    h, _ = victim
    inc = _ready(client, h)
    asked = client.post(
        f"/incidents/{inc['id']}/ask", headers=responder[0], json={"question": "Which bank app did you pay from?"}
    ).json()
    assert asked["status"] == "awaiting_info"
    msg = notify_outbox[-1]
    assert msg["template"] == "case_info_needed" and "Which bank app did you pay from?" in msg["text"]
    client.patch(f"/incidents/{inc['id']}", headers=h, json={"bank": "Demo Bank Mobile"})
    back = client.post(f"/incidents/{inc['id']}/submit", headers=h, json={"consent": True}).json()
    assert back["status"] == "awaiting_approval"


def test_admin_cannot_approve_reject_or_ask_but_can_read_and_escalate(client, register, victim):
    ah, _ = _user(client, register, role="admin")
    inc = _ready(client, victim[0])
    base = f"/incidents/{inc['id']}"
    assert client.post(f"{base}/approve", headers=ah, json={}).status_code == 403
    assert client.post(f"{base}/reject", headers=ah, json={"reason": "x"}).status_code == 403
    assert client.post(f"{base}/ask", headers=ah, json={"question": "x?"}).status_code == 403
    assert client.get("/incidents/queue", headers=ah).status_code == 200
    assert client.post(f"{base}/escalate", headers=ah, json={"reason": "needs a senior officer"}).status_code == 200


# ------------------------------------------------------------------ delivery log and retries
def test_failed_delivery_is_logged_and_retried(client, victim, monkeypatch):
    attempts = []

    def flaky(channel, recipient, subject, text, purpose):
        attempts.append(purpose)
        raise ConnectionError("SMS gateway down")

    monkeypatch.setattr(ns, "send", flaky)
    inc = _ready(client, victim[0])
    from backend.database.session import SessionLocal
    from backend.models import Notification

    with SessionLocal() as db:
        n = db.query(Notification).filter(Notification.incident_id == uuid.UUID(inc["id"])).one()
        assert n.status == "queued" and n.attempts == 1 and "gateway down" in n.last_error
        n.created_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
        ns.redeliver_queued(db)  # beat job, attempt 2 (still failing)
        ns.redeliver_queued(db)  # attempt 3 -> gives up
    with SessionLocal() as db:
        n = db.query(Notification).filter(Notification.incident_id == uuid.UUID(inc["id"])).one()
        assert n.status == "failed" and n.attempts == 3 and len(attempts) == 3


def test_redelivery_succeeds_after_outage(client, victim, monkeypatch, notify_outbox):
    sent = list(notify_outbox)
    monkeypatch.setattr(ns, "send", lambda *a: (_ for _ in ()).throw(ConnectionError("down")))
    inc = _ready(client, victim[0])
    monkeypatch.setattr(ns, "send", lambda channel, recipient, subject, text, purpose: sent.append(purpose))
    from backend.database.session import SessionLocal
    from backend.models import Notification

    with SessionLocal() as db:
        n = db.query(Notification).filter(Notification.incident_id == uuid.UUID(inc["id"])).one()
        n.created_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
        ns.redeliver_queued(db)
        db.refresh(n)
        assert n.status == "sent" and n.attempts == 2 and sent[-1] == "case_received"


def test_no_phone_falls_back_to_email(client, register, notify_outbox):
    h, _ = _user(client, register, phone=None)
    inc = client.post("/incidents", headers=h, json={**_facts(), "scammer_upi": "a.b@ybl", "phone": "9820144120"}).json()
    assert inc["missing_fields"] == []
    h2, _ = _user(client, register, phone=None, email=f"mail-{uuid.uuid4().hex[:6]}@example.com")
    c2 = client.post("/incidents", headers=h2, json={**_facts(), "scammer_upi": "a.b@ybl"}).json()
    client.post(f"/incidents/{c2['id']}/submit", headers=h2, json={"consent": True})
    assert notify_outbox[-1]["channel"] == "email"  # phone missing -> case waits for info, told by email


def test_broker_down_delivers_inline_and_trips_breaker(monkeypatch):
    """The real dispatch(): a failed publish delivers inline and skips the broker for a while."""
    from backend.workers import tasks

    calls = {"publish": 0, "inline": 0}

    def boom(*a, **k):
        calls["publish"] += 1
        raise ConnectionError("redis down")

    monkeypatch.setattr(tasks.deliver_notification_task, "apply_async", boom)
    monkeypatch.setattr(ns, "deliver", lambda nid: calls.__setitem__("inline", calls["inline"] + 1))
    monkeypatch.setattr(ns, "_broker_down_until", 0.0)
    ns.real_dispatch_for_tests(uuid.uuid4())
    ns.real_dispatch_for_tests(uuid.uuid4())
    assert calls == {"publish": 1, "inline": 2}


# ------------------------------------------------------------------ SLA rules (never auto-file)
def test_sla_alerts_backup_then_tells_victim_but_never_files(client, register, victim, notify_outbox):
    from backend.database.session import SessionLocal
    from backend.models import Incident
    from backend.services import sla_service

    _user(client, register, role="responder")
    inc = _ready(client, victim[0])
    with SessionLocal() as db:
        row = db.get(Incident, uuid.UUID(inc["id"]))
        row.fraud_time = datetime.now(UTC) - timedelta(minutes=5)  # golden hour not running low
        row.last_status_at = datetime.now(UTC) - timedelta(minutes=11)
        db.commit()
        assert sla_service.check(db)["backup"] >= 1
        db.refresh(row)
        assert row.sla_level == 1 and row.status == "awaiting_approval"
        backup = [m for m in notify_outbox if m["template"] == "case_sla_backup"]
        assert backup and "waited 11 min" in backup[0]["text"]

        row.last_status_at = datetime.now(UTC) - timedelta(minutes=21)
        db.commit()
        assert sla_service.check(db)["victim"] == 1
        db.refresh(row)
        assert row.sla_level == 2 and row.status == "awaiting_approval" and row.ncrp_ack is None
        told = notify_outbox[-1]
        assert told["template"] == "case_sla_victim" and "1930" in told["text"] and "UTR 412345678901" in told["text"]
        assert sla_service.check(db) == {"backup": 0, "victim": 0}  # only once


def test_sla_tells_victim_early_when_golden_hour_runs_out(client, victim, notify_outbox):
    from backend.database.session import SessionLocal
    from backend.models import Incident
    from backend.services import sla_service

    inc = _ready(client, victim[0])
    with SessionLocal() as db:
        row = db.get(Incident, uuid.UUID(inc["id"]))
        row.fraud_time = datetime.now(UTC) - timedelta(minutes=55)
        db.commit()
        assert sla_service.check(db)["victim"] == 1
    assert notify_outbox[-1]["template"] == "case_sla_victim"


# ------------------------------------------------------------------ templates and SMS limits (D6)
from backend import i18n  # noqa: E402

SMS_TEMPLATES = sorted(k for k in i18n.strings("en") if k.startswith(("case_", "sms_"))) + ["case_sla_backup"]
WORST = {
    "case_no": 99999, "ack": "MOCK-NCRP-123456789012", "bank_ref": "MOCK-HOLD-1234567890", "score": 100,
    "link": "http://localhost:3000/#d=123456-abcdef12", "status": "filed, bank hold requested (MOCK-NCRP-123456789012)",
    "minutes": 999, "priority": "22 min left in golden hour · ₹48,000 · age 67 · money still going / scammer in contact",
    "name": "Ramesh Kumar Sharmaa", "time": "05 Dec 23:59",  # trusted-contact SMS caps the name at 20 characters
}  # fmt: skip
FREE = {"reason": "x" * 400, "question": "y" * 400, "summary": "z" * 400, "facts": "f" * 400, "detail": " (d" * 200,
        "draft": "Rs 9999999999, UTR 123456789012, to someone.long.name@okhdfcbank, 05 Dec 23:59 UTC"}  # fmt: skip


@pytest.mark.parametrize("template_id", SMS_TEMPLATES)
@pytest.mark.parametrize("language", i18n.CODES)
def test_every_message_fits_two_sms_parts(template_id, language):
    # The fixed text (with the longest non-shortenable values) must fit without any cut ...
    fixed, _ = ns.render(template_id, language, **WORST, **dict.fromkeys(FREE, ""))
    length, limit = ns.sms_length(fixed)
    assert length <= limit and not fixed.endswith("..."), (template_id, language, length, limit, fixed)
    # ... and with long free text it is shortened, never the safety advice, links or numbers.
    text, lang = ns.render(template_id, language, **WORST, **FREE)
    length, limit = ns.sms_length(text)
    assert length <= limit, (template_id, lang, length, limit, text)
    template = i18n.strings(lang).get(template_id) or ns.TEMPLATES[template_id]["en"]
    for key in ("case_no", "ack", "bank_ref", "link"):
        if "{" + key + "}" in template:
            assert str(WORST[key]) in text, (template_id, lang, key)
    if "1930" in template:
        assert "1930" in text
    if lang == "en":
        assert limit == 306, "English templates must stay GSM-7 (no ₹ or curly quotes)"


def test_free_text_in_another_script_switches_to_unicode_and_still_fits():
    text, _ = ns.render("case_info_needed", "en", case_no=4821, question="आप किस बैंक ऐप से पेमेंट किया था? " * 10)
    length, limit = ns.sms_length(text)
    assert limit == 134 and length <= 134 and "1930" in text  # the safety advice is never cut


def test_case_messages_in_every_language():
    for code in i18n.CODES:
        text, lang = ns.render("case_received", code, case_no=4821)
        assert lang == code and "4821" in text and "1930" in text
    assert ns.render("case_received", "xx", case_no=4821)[1] == "en"  # unknown language falls back


def test_short_draft():
    from backend.models import Incident

    inc = Incident(
        case_no=7, amount=48000, utr="412345678901", scammer_upi="a@ybl", fraud_time=datetime(2026, 12, 5, 10, 12, tzinfo=UTC)
    )
    assert ns.short_draft(inc) == "Rs 48000, UTR 412345678901, to a@ybl, 05 Dec 10:12 UTC"


def test_bootstrap_responder(monkeypatch):
    from backend.config import settings
    from backend.database.session import SessionLocal
    from backend.models import User
    from backend.services.auth_service import bootstrap_responder

    email = f"desk-{uuid.uuid4().hex[:6]}@example.com"
    monkeypatch.setattr(settings, "BOOTSTRAP_RESPONDER_EMAIL", email)
    monkeypatch.setattr(settings, "BOOTSTRAP_RESPONDER_PASSWORD", "ChangeMe123")
    with SessionLocal() as db:
        bootstrap_responder(db)
        bootstrap_responder(db)  # idempotent
        rows = db.query(User).filter(User.email == email).all()
        assert len(rows) == 1 and rows[0].role == "responder" and rows[0].consent_version
