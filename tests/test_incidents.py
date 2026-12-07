"""Step 2: golden-hour cases, the status machine, rules-only priority and mock filing with retries."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from backend.integrations import base as mock_base
from backend.services import priority

SCAM = (
    "Dear customer, your bank KYC expires today. Pay Rs 10 to verify at https://kyc-update.in-verify.co "
    "or approve the UPI collect request from verify.kyc@ybl now. Call 9876501234 for help."
)


def _user(client, register, role="user", phone=None):
    """Register an account, then set its role / phone directly (no UI for that in step 2)."""
    from backend.database.session import SessionLocal
    from backend.models import User

    email = f"{role}-{uuid.uuid4().hex[:8]}@example.com"
    data = register(email)
    with SessionLocal() as db:
        u = db.get(User, uuid.UUID(data["user"]["id"]))
        u.role = role
        u.phone = phone or "+9198" + str(uuid.uuid4().int)[:8]
        db.commit()
    token = client.post("/auth/login", json={"email": email, "password": "Passw0rd!x"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, data["user"]["id"]


def _facts(minutes_ago=20, amount=48_000):
    return {
        "fraud_time": (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat(),
        "amount": amount,
        "utr": "412345678901",
        "bank": "Demo Bank",
        "victim_age": 67,
    }


def _history(client, h, inc_id):
    return client.get(f"/incidents/{inc_id}", headers=h).json()["history"]


@pytest.fixture
def victim(client, register):
    return _user(client, register)


@pytest.fixture
def responder(client, register):
    return _user(client, register, role="responder")


@pytest.fixture
def admin(client, register):
    return _user(client, register, role="admin")


# ------------------------------------------------------------------ the main flow
def test_report_this_scam_creates_prefilled_draft(client, victim):
    h, _ = victim
    aid = client.post("/analyze/message", headers=h, json={"message_text": SCAM}).json()["analysis_id"]
    r = client.post(f"/analyze/history/{aid}/incident", headers=h)
    assert r.status_code == 201, r.text
    inc = r.json()
    assert inc["status"] == "draft" and inc["case_no"] >= 4821
    assert inc["scam_type"] == "upi_collect"  # the collect request is how the money would leave
    assert inc["scammer_upi"] == "verify.kyc@ybl" and inc["scammer_phone"] == "+919876501234"
    assert inc["field_confidence"]["scammer_upi"] == 0.9
    assert set(inc["missing_fields"]) == {"fraud_time", "amount", "utr"}
    # Opening it twice returns the same open case; the report sheet links to it.
    assert client.post(f"/analyze/history/{aid}/incident", headers=h).json()["id"] == inc["id"]
    report = client.get(f"/analyze/history/{aid}/report", headers=h).json()
    assert report["incident"]["case_no"] == inc["case_no"]


def test_draft_to_awaiting_approval_to_filed_with_audit_entries(client, victim, responder):
    h, victim_id = victim
    rh, responder_id = responder
    aid = client.post("/analyze/message", headers=h, json={"message_text": SCAM}).json()["analysis_id"]
    inc = client.post(f"/analyze/history/{aid}/incident", headers=h, json=_facts()).json()
    assert inc["missing_fields"] == []

    inc = client.post(f"/incidents/{inc['id']}/submit", headers=h, json={"consent": True}).json()
    assert inc["status"] == "awaiting_approval"

    r = client.post(f"/incidents/{inc['id']}/approve", headers=rh, json={"note": "UTR and amount match the SMS"})
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "bank_hold_requested"
    assert done["ncrp_ack"].startswith("MOCK-NCRP-") and done["bank_ref"].startswith("MOCK-HOLD-")
    assert done["chakshu_ref"].startswith("MOCK-CHAKSHU-") and done["filed_at"]

    hist = done["history"]
    moves = [(e["details"]["from_status"], e["details"]["to_status"]) for e in hist if e["action"] == "incident.status"]
    assert moves == [
        ("draft", "awaiting_approval"),
        ("awaiting_approval", "filed"),
        ("filed", "bank_hold_requested"),
    ]
    by_move = {e["details"]["to_status"]: e for e in hist if e["action"] == "incident.status"}
    assert by_move["awaiting_approval"]["user_id"] == victim_id and by_move["awaiting_approval"]["details"]["reason"]
    assert by_move["filed"]["user_id"] == responder_id and by_move["filed"]["details"]["role"] == "responder"
    assert by_move["bank_hold_requested"]["user_id"] is None and by_move["bank_hold_requested"]["details"]["role"] == "system"
    assert all(e["at"] for e in hist)  # who, when, reason on every entry
    approved = next(e for e in hist if e["action"] == "incident.approved")
    assert approved["details"]["note"] == "UTR and amount match the SMS"
    assert hist[0]["action"] == "incident.created"

    # The victim can check the status by case number + phone; nobody else can.
    from backend.database.session import SessionLocal
    from backend.models import User

    with SessionLocal() as db:
        phone = db.get(User, uuid.UUID(victim_id)).phone
    st = client.get("/incidents/status", params={"case_no": done["case_no"], "phone": phone}).json()
    assert st == {**st, "status": "bank_hold_requested", "bank_hold_requested": True}
    assert "amount" not in st and "utr" not in st
    assert client.get("/incidents/status", params={"case_no": done["case_no"], "phone": "+919999999999"}).status_code == 404


def test_incomplete_case_waits_for_info_then_continues(client, victim):
    h, _ = victim
    inc = client.post("/incidents", headers=h, json={"amount": 5000, "scammer_upi": "cash.back@okaxis"}).json()
    inc = client.post(f"/incidents/{inc['id']}/submit", headers=h, json={"consent": True}).json()
    assert inc["status"] == "awaiting_info" and set(inc["missing_fields"]) == {"fraud_time", "utr"}
    inc = client.patch(f"/incidents/{inc['id']}", headers=h, json=_facts()).json()
    inc = client.post(f"/incidents/{inc['id']}/submit", headers=h, json={"consent": True}).json()
    assert inc["status"] == "awaiting_approval"
    # Once submitted the victim can no longer change the facts.
    assert client.patch(f"/incidents/{inc['id']}", headers=h, json={"amount": 1}).status_code == 409


def test_consent_is_required(client, victim):
    h, _ = victim
    inc = client.post("/incidents", headers=h, json=_facts()).json()
    assert client.post(f"/incidents/{inc['id']}/submit", headers=h, json={"consent": False}).status_code == 422


# ------------------------------------------------------------------ separation of duties (D7)
def _ready_case(client, h):
    inc = client.post("/incidents", headers=h, json={**_facts(), "scammer_upi": "fraud.er@ybl"}).json()
    return client.post(f"/incidents/{inc['id']}/submit", headers=h, json={"consent": True}).json()


def test_admin_cannot_approve_cases(client, victim, admin):
    inc = _ready_case(client, victim[0])
    r = client.post(f"/incidents/{inc['id']}/approve", headers=admin[0], json={})
    assert r.status_code == 403
    assert client.get(f"/incidents/{inc['id']}", headers=admin[0]).status_code == 200  # admins may read (audit)


def test_victim_cannot_approve_and_responder_cannot_approve_own_case(client, victim, responder):
    inc = _ready_case(client, victim[0])
    assert client.post(f"/incidents/{inc['id']}/approve", headers=victim[0], json={}).status_code == 403
    own = _ready_case(client, responder[0])
    assert client.post(f"/incidents/{own['id']}/approve", headers=responder[0], json={}).status_code == 403


def test_rbac_cases_approve_is_not_inherited():
    from backend.security.rbac import has_permission, permissions_for

    assert has_permission("responder", "cases:approve")
    assert not has_permission("admin", "cases:approve")
    assert {"cases:read", "cases:escalate"} <= permissions_for("admin")
    assert not {"cases:read", "cases:approve"} & permissions_for("user")


def test_other_users_cannot_see_a_case(client, victim, register):
    inc = _ready_case(client, victim[0])
    other, _ = _user(client, register)
    assert client.get(f"/incidents/{inc['id']}", headers=other).status_code == 404


# ------------------------------------------------------------------ status machine rules
def test_status_machine_rejects_illegal_moves_and_needs_reasons(client, victim, responder):
    from fastapi import HTTPException

    from backend.database.session import SessionLocal
    from backend.models import Incident, User
    from backend.services import incident_service as svc

    inc = _ready_case(client, victim[0])
    with SessionLocal() as db:
        row = db.get(Incident, uuid.UUID(inc["id"]))
        rsp = db.get(User, uuid.UUID(responder[1]))
        with pytest.raises(HTTPException) as e:
            svc.transition(db, row, "closed", rsp, "skip ahead")
        assert e.value.status_code == 409
        with pytest.raises(HTTPException) as e:
            svc.transition(db, row, "rejected", rsp, "  ")
        assert e.value.status_code == 422
        with pytest.raises(HTTPException) as e:
            svc.transition(db, row, "filed", None, "the system tries to file")  # AI / system never files
        assert e.value.status_code == 403
        svc.transition(db, row, "escalated", rsp, "large amount, needs senior officer")
        assert row.status == "escalated"


# ------------------------------------------------------------------ mock failures and retries
def test_mock_ncrp_outage_is_retried_then_succeeds(client, victim, responder, monkeypatch):
    calls = {"ncrp": 0}

    def flaky(service):
        if service == "ncrp":
            calls["ncrp"] += 1
            return calls["ncrp"] <= 2  # fails twice, then works
        return False

    monkeypatch.setattr(mock_base, "should_fail", flaky)
    inc = _ready_case(client, victim[0])
    done = client.post(f"/incidents/{inc['id']}/approve", headers=responder[0], json={}).json()
    assert done["status"] == "bank_hold_requested" and done["filing_attempts"] == 3 and calls["ncrp"] == 3


def test_mock_ncrp_down_means_not_filed_and_error_recorded(client, victim, responder, monkeypatch):
    monkeypatch.setattr(mock_base, "should_fail", lambda service: service == "ncrp")
    inc = _ready_case(client, victim[0])
    r = client.post(f"/incidents/{inc['id']}/approve", headers=responder[0], json={})
    assert r.status_code == 503 and r.json()["detail"]["attempts"] == 3
    after = client.get(f"/incidents/{inc['id']}", headers=responder[0]).json()
    assert after["status"] == "awaiting_approval" and after["ncrp_ack"] is None
    assert "mock NCRP" in after["last_error"] and after["filing_attempts"] == 3
    assert any(e["action"] == "incident.filing_failed" for e in after["history"])
    # Service back: the responder approves again and it files.
    monkeypatch.setattr(mock_base, "should_fail", lambda service: False)
    done = client.post(f"/incidents/{inc['id']}/approve", headers=responder[0], json={}).json()
    assert done["status"] == "bank_hold_requested" and done["last_error"] is None


def test_bank_down_keeps_case_filed(client, victim, responder, monkeypatch):
    monkeypatch.setattr(mock_base, "should_fail", lambda service: service == "bank")
    inc = _ready_case(client, victim[0])
    done = client.post(f"/incidents/{inc['id']}/approve", headers=responder[0], json={}).json()
    assert done["status"] == "filed" and done["ncrp_ack"] and done["bank_ref"] is None
    assert "mock bank" in done["last_error"]
    assert any(e["action"] == "incident.bank_hold_failed" for e in done["history"])


def test_mock_routes_validate_ncrp_fields(client, responder, victim):
    rh = responder[0]
    bad = client.post("/mock/ncrp/complaints", headers=rh, json={"complaint_category": "Online Financial Fraud"})
    assert bad.status_code == 422 and any("UTR" in e or "transaction" in e for e in bad.json()["detail"]["errors"])
    assert client.post("/mock/ncrp/complaints", headers=victim[0], json={}).status_code == 403  # responders only
    from backend.models import Incident
    from backend.services.filing_service import ncrp_payload

    good = ncrp_payload(
        Incident(
            case_no=1, phone="+919820144120", fraud_time=datetime.now(UTC) - timedelta(minutes=5), amount=1200,
            utr="123456789012", scammer_upi="a.b@ybl", consent_at=datetime.now(UTC), evidence_links=[],
        ),
        None,
    )  # fmt: skip
    r = client.post("/mock/ncrp/complaints", headers=rh, json=good)
    assert r.status_code == 201, r.text
    ack = r.json()["acknowledgement_no"]
    assert client.get(f"/mock/ncrp/complaints/{ack}", headers=rh).json()["transactions"][0]["amount"] == 1200


def test_validation_of_facts(client, victim):
    h, _ = victim
    future = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    assert client.post("/incidents", headers=h, json={"fraud_time": future}).status_code == 422
    assert client.post("/incidents", headers=h, json={"utr": "12345"}).status_code == 422
    assert client.post("/incidents", headers=h, json={"scammer_upi": "not a upi"}).status_code == 422
    assert client.post("/incidents", headers=h, json={"scam_type": "lottery"}).status_code == 422
    ok = client.post("/incidents", headers=h, json={"utr": "4123 4567 8901", "transcript": "OTP 482913 was asked"}).json()
    assert ok["utr"] == "412345678901" and "482913" not in ok["transcript"]


# ------------------------------------------------------------------ priority: rules only, with reasons
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def test_priority_reasons_match_the_case_card_format():
    p = priority.score(fraud_time=NOW - timedelta(minutes=38), amount=48_000, victim_age=67, now=NOW)
    assert p.reasons == ["22 min left in golden hour", "₹48,000", "age 67"]
    assert p.summary == "22 min left in golden hour · ₹48,000 · age 67"
    assert p.score == round(30 + 30 * (1 - 22 / 60)) + 10 + 10


def test_priority_orders_cases_sensibly():
    urgent = priority.score(fraud_time=NOW - timedelta(minutes=50), amount=150_000, ongoing_danger=True, now=NOW)
    fresh = priority.score(fraud_time=NOW - timedelta(minutes=5), amount=150_000, now=NOW)
    late = priority.score(fraud_time=NOW - timedelta(hours=5), amount=150_000, now=NOW)
    old = priority.score(fraud_time=NOW - timedelta(days=3), amount=150_000, now=NOW)
    assert urgent.score > fresh.score > late.score > old.score
    assert "money still going / scammer in contact" in urgent.reasons
    assert late.reasons[0] == "golden hour passed 4 h ago" and old.reasons[0].startswith("fraud 3 days")
    unknown = priority.score(fraud_time=None, amount=None, vulnerable=True, now=NOW)
    assert unknown.reasons == ["fraud time unknown", "senior / elder mode"] and unknown.score == 35
    nearly_over = NOW - timedelta(minutes=59)
    assert priority.score(fraud_time=nearly_over, amount=10**9, victim_age=90, ongoing_danger=True, now=NOW).score == 100


def test_inr_uses_indian_grouping():
    assert [priority.inr(n) for n in (999, 48_000, 120_000, 12_345_678)] == ["₹999", "₹48,000", "₹1,20,000", "₹1,23,45,678"]


def test_elder_mode_user_is_marked_vulnerable(client, victim):
    h, _ = victim
    client.patch("/me/preferences", headers=h, json={"elder_mode": True})
    inc = client.post("/incidents", headers=h, json={}).json()
    assert inc["vulnerable"] and "senior / elder mode" in inc["priority_reasons"]


# ------------------------------------------------------------------ privacy and robustness
def test_export_lists_cases_and_account_deletion_forgets_them(client, victim, responder):
    from backend.database.session import SessionLocal
    from backend.models import Incident

    h, _ = victim
    draft = client.post("/incidents", headers=h, json={"amount": 900}).json()
    filed = _ready_case(client, h)
    filed = client.post(f"/incidents/{filed['id']}/approve", headers=responder[0], json={}).json()
    cases = client.get("/me/export", headers=h).json()["cases"]
    assert {c["case_no"] for c in cases} == {draft["case_no"], filed["case_no"]}

    assert client.delete("/auth/me", headers=h).status_code == 200
    with SessionLocal() as db:
        assert db.get(Incident, uuid.UUID(draft["id"])) is None  # never filed: deleted
        kept = db.get(Incident, uuid.UUID(filed["id"]))
        assert kept.user_id is None and kept.transcript is None and kept.ncrp_ack  # filed: unlinked record


def test_case_numbers_never_collide(client, victim, monkeypatch):
    from backend.services import incident_service

    h, _ = victim
    first = client.post("/incidents", headers=h, json={}).json()
    monkeypatch.setattr(incident_service, "_next_case_no", lambda db: first["case_no"])  # simulate a race
    second = client.post("/incidents", headers=h, json={}).json()
    assert second["case_no"] != first["case_no"]
