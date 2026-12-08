"""Step 4: channel gateway, SMS chat box, guided dialog (docs/PROJECT_PLAN.md §6.1, §9, §10.1)."""

import hashlib
import hmac
import itertools
import json
import uuid

import pytest

from backend.config import settings

_numbers = itertools.count(10001)
PHISH = "Dear customer your SBI account will be blocked today. Update KYC now at http://sbi-kyc-update.xyz/claim"
DEBIT = "Rs.500.00 debited from A/c XX1234 on 05-12-26 to VPA shop@okaxis (UPI Ref No 412345678901). Not you? Call 18001234 -SBI"


def demo_number() -> str:
    return f"+9190000{next(_numbers):05d}"


def sms(client, phone, text, message_id=None):
    r = client.post("/channels/sms/inbound", json={"from": phone, "text": text, "message_id": message_id})
    assert r.status_code == 200, r.text
    return r.json()


def _case(phone):
    from backend.database.session import SessionLocal
    from backend.models import Incident

    with SessionLocal() as db:
        return db.query(Incident).filter(Incident.phone == phone).order_by(Incident.created_at.desc()).first()


# ------------------------------------------------------------------ required by Prompt 4
def test_link_sms_gets_critical_verdict_and_details_link(client):
    phone = demo_number()
    out = sms(client, phone, PHISH)
    assert out["status"] == "processed" and out["request_id"].startswith("R-")
    verdict, details, *rest = out["replies"]
    assert verdict.startswith("DANGER.") and "1930" in verdict and "FRAUD" in verdict
    assert "sbi-kyc-update.xyz is not SBI's website" in verdict  # a specific reason, not a generic one
    assert details.startswith("Details: http") and "#d=" in details
    assert rest and "automated assistant" in rest[0]  # first contact: the assistant says what it is
    token = details.split("#d=")[1]
    d = client.get(f"/channels/details/{token}").json()
    assert d["risk_level"] == "critical" and d["reasons"]
    tampered = token[:-1] + ("1" if token[-1] == "0" else "0")
    assert client.get(f"/channels/details/{tampered}").status_code == 404  # tampered link


def test_genuine_debit_alert_is_not_flagged_as_a_scam(client):
    out = sms(client, demo_number(), DEBIT)
    verdict = out["replies"][0]
    assert not verdict.startswith(("DANGER", "CAREFUL")), verdict
    assert verdict.startswith("This looks like a normal bank alert (Rs 500 to shop@okaxis)"), verdict
    assert "safe" not in verdict.lower()  # never "safe"


def test_fraud_keyword_guided_questions_create_a_case(client, notify_outbox):
    phone = demo_number()
    advice, consent = sms(client, phone, "FRAUD")["replies"]
    assert "automated assistant" in advice and "1930" in advice and "YES" in consent
    assert _case(phone) is None  # nothing extracted or stored before YES (D5)
    assert sms(client, phone, "YES")["replies"] == ["How much money was taken? Example: 20000"]
    assert sms(client, phone, "bees hazar")["replies"][0].startswith("Got it: Rs 20,000 (twenty thousand). When did it happen?")
    assert sms(client, phone, "10 min pehle")["replies"][-1].startswith("Send the 12-digit UTR")
    assert sms(client, phone, "UTR 4123 4567 8901")["replies"][0] == (
        "Got it: UTR 412345678901. Where did the money go? Send the UPI ID or phone number. Don't know? Reply SKIP"
    )
    readback = sms(client, phone, "fraud.er@ybl")["replies"][0]
    assert "Rs 20,000 (twenty thousand)" in readback and "UTR 412345678901" in readback and "to fraud.er@ybl" in readback
    assert readback.endswith("Reply 1 for YES, 2 for NO")
    assert sms(client, phone, "1")["replies"] == []
    inc = _case(phone)
    assert inc.status == "awaiting_approval" and inc.channel == "sms" and inc.amount == 20000
    assert inc.utr == "412345678901" and inc.scammer_upi == "fraud.er@ybl" and inc.consent_at
    assert inc.field_sources["amount"].startswith("SMS from victim") and inc.field_confidence["utr"] == 0.9
    assert notify_outbox[-1]["template"] == "case_received" and notify_outbox[-1]["to"] == phone


def test_status_keyword_reports_the_current_stage(client):
    phone = demo_number()
    for text in ("FRAUD", "YES", "Rs 5000 gaye 10 min pehle UTR 412345678901 to a.b@ybl", "1"):
        sms(client, phone, text)
    case_no = _case(phone).case_no
    assert sms(client, phone, f"STATUS {case_no}")["replies"] == [f"Case {case_no}: with a responder. Urgent? Call 1930."]
    assert sms(client, phone, "status")["replies"][0].startswith(f"Case {case_no}:")  # latest case
    assert sms(client, phone, "STATUS 99999")["replies"][0].startswith("No case found")


def test_duplicate_message_is_ignored(client):
    from backend.database.session import SessionLocal
    from backend.models import ChannelRequest, SmsMessage

    phone, mid = demo_number(), f"prov-{uuid.uuid4().hex}"
    first = sms(client, phone, PHISH, message_id=mid)
    again = sms(client, phone, PHISH, message_id=mid)
    assert again["duplicate"] is True and again["request_id"] == first["request_id"] and again["replies"] == []
    with SessionLocal() as db:
        assert db.query(ChannelRequest).filter(ChannelRequest.idempotency_key == mid).count() == 1
        assert db.query(SmsMessage).filter(SmsMessage.phone == phone, SmsMessage.direction == "in").count() == 1


# ------------------------------------------------------------------ dialog behaviour
def test_upi_id_containing_fraud_is_not_a_keyword():
    from backend.services.channel_service import _keyword

    assert _keyword("fraud.er@ybl") is None and _keyword("http://stop-fraud.in/x") is None
    assert _keyword("FRAUD") == _keyword("fraud hua bhai") == _keyword("मेरे साथ धोखा हुआ") == "fraud"


def test_any_order_several_facts_in_one_message(client):
    phone = demo_number()
    sms(client, phone, "FRAUD")
    sms(client, phone, "haan")
    replies = sms(client, phone, "20000 gaye 10 min pehle UTR 412345678901 to fraud.er@ybl")["replies"]
    assert "golden hour" in replies[0]  # 10 minutes ago
    readback = replies[-1]
    assert readback.startswith("Please check:") and "UTR 412345678901" in readback


def test_hindi_dialog_reads_amount_back_in_words(client):
    phone = demo_number()
    advice, consent = sms(client, phone, "फ्रॉड हुआ, पैसे चले गए")["replies"]
    assert "स्वचालित सहायक" in advice and "1930" in advice and "YES" in consent
    assert sms(client, phone, "हाँ")["replies"] == ["कितने पैसे गए? जैसे: 20000"]
    sms(client, phone, "बीस हज़ार")
    sms(client, phone, "दस मिनट पहले")
    sms(client, phone, "UTR 412345678901")
    readback = sms(client, phone, "fraud.er@ybl")["replies"][0]
    assert "₹20,000 (बीस हज़ार)" in readback and readback.startswith("जाँच लें:")
    sms(client, phone, "2")  # no -> asked to correct
    readback = sms(client, phone, "पच्चीस हज़ार")["replies"][0]
    assert "₹25,000 (पच्चीस हज़ार)" in readback
    sms(client, phone, "हाँ")
    inc = _case(phone)
    assert inc.amount == 25000 and inc.language == "hi"


def test_danger_override_comes_first(client):
    phone = demo_number()
    replies = sms(client, phone, "FRAUD abhi bhi call pe hai, OTP maang raha")["replies"]
    assert replies[0].startswith("अभी फ़ोन काटें") and "1930" in replies[0]  # Hinglish -> Hindi replies
    replies = sms(client, demo_number(), "FRAUD, they are still on the call and asking for my PIN")["replies"]
    assert replies[0].startswith("Hang up now") and "1930" in replies[0]


def test_unclear_answer_asked_once_more_then_skipped(client):
    phone = demo_number()
    sms(client, phone, "FRAUD")
    sms(client, phone, "YES")
    assert sms(client, phone, "umm")["replies"][0].startswith("Sorry, I did not understand. How much money")
    nxt = sms(client, phone, "not sure really")["replies"][0]
    assert nxt.startswith("When did it happen?")  # skipped after two tries
    assert sms(client, phone, "SKIP")["replies"][0].startswith("Send the 12-digit UTR")


def test_off_topic_advice_is_refused_and_the_question_repeated(client):
    phone = demo_number()
    sms(client, phone, "FRAUD")
    sms(client, phone, "YES")
    refusal, again = sms(client, phone, "Which stock should I buy to recover my money?")["replies"]
    assert "not investment advice" in refusal and again.startswith("How much money")


def test_case_waiting_for_info_is_completed_by_sms(client, notify_outbox):
    phone = demo_number()
    for text in ("FRAUD", "YES", "Rs 7000", "15 min ago", "SKIP", "x.y@ybl"):
        sms(client, phone, text)
    sms(client, phone, "1")
    inc = _case(phone)
    assert inc.status == "awaiting_info" and "utr" in inc.missing_fields
    assert notify_outbox[-1]["template"] == "case_info_needed"
    sms(client, phone, "UTR is 412345678901")
    inc = _case(phone)
    assert inc.status == "awaiting_approval" and inc.utr == "412345678901" and "reply:" in inc.transcript


def test_stop_withdraws_consent_and_deletes_the_unfiled_case(client, notify_outbox):
    from backend.database.session import SessionLocal
    from backend.models import AuditLog

    phone = demo_number()
    for text in ("FRAUD", "YES", "Rs 5000 10 min ago UTR 412345678901 to a.b@ybl", "1"):
        sms(client, phone, text)
    inc = _case(phone)
    assert sms(client, phone, "STOP")["replies"][0].startswith("Stopped.")
    assert _case(phone) is None
    with SessionLocal() as db:
        assert db.query(AuditLog).filter(AuditLog.incident_id == inc.id, AuditLog.action == "incident.withdrawn").count() == 1
    assert sms(client, phone, "hello there how are you doing today friend")["replies"] == []  # quiet after STOP
    assert "Reply YES" in sms(client, phone, "FRAUD")["replies"][-1]  # a new report asks again
    assert sms(client, phone, "YES")["replies"][-1].startswith("How much money")  # and the STOP is over


def test_returning_reporter_with_consent_skips_the_ask(client):
    phone = demo_number()
    for text in ("FRAUD", "YES", "Rs 5000 10 min ago UTR 412345678901 to a.b@ybl", "1"):
        sms(client, phone, text)
    advice, question = sms(client, phone, "FRAUD")["replies"]
    assert "1930" in advice and question.startswith("How much money")


# ------------------------------------------------------------------ gateway safety
def test_simulator_only_accepts_demo_numbers(client, monkeypatch):
    r = client.post("/channels/sms/inbound", json={"from": "+919820144120", "text": "hello"})
    assert r.status_code == 403
    assert client.get("/channels/sms/outbox", params={"caller": "+919820144120"}).status_code == 403
    monkeypatch.setattr(settings, "SMS_SIMULATOR_ENABLED", False)
    assert client.post("/channels/sms/inbound", json={"from": demo_number(), "text": "hello"}).status_code == 403


def test_provider_webhook_needs_a_valid_signature(client, monkeypatch, sms_outbox):
    body = json.dumps({"from": "+919820144120", "text": PHISH, "message_id": f"m-{uuid.uuid4().hex}"}).encode()
    headers = {"Content-Type": "application/json", "X-Rakshak-Signature": "sha256=" + "0" * 64}
    assert client.post("/channels/sms/inbound", content=body, headers=headers).status_code == 401  # not configured
    monkeypatch.setattr(settings, "CHANNEL_WEBHOOK_SECRET", "s3cret")
    assert client.post("/channels/sms/inbound", content=body, headers=headers).status_code == 401  # wrong
    headers["X-Rakshak-Signature"] = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    r = client.post("/channels/sms/inbound", content=body, headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "processed" and r.json()["replies"] >= 2
    assert sms_outbox and sms_outbox[0]["to"] == "+919820144120"  # replies go out through the SMS provider


def test_thread_shows_both_directions(client):
    phone = demo_number()
    sms(client, phone, PHISH)
    msgs = client.get("/channels/sms/outbox", params={"caller": phone}).json()["messages"]
    assert [m["direction"] for m in msgs][:2] == ["in", "out"] and msgs[0]["text"] == PHISH
    assert all(m["parts"] <= 2 for m in msgs)
    later = client.get("/channels/sms/outbox", params={"caller": phone, "after": msgs[-1]["id"]}).json()["messages"]
    assert later == []


def test_otp_in_a_forwarded_message_is_masked_in_storage(client):
    from backend.database.session import SessionLocal
    from backend.models import ChannelRequest

    phone = demo_number()
    sms(client, phone, "Your OTP is 482913. Share it with our agent to stop account block at http://kyc-fix.xyz")
    with SessionLocal() as db:
        req = db.query(ChannelRequest).filter(ChannelRequest.caller == phone).one()
        assert "482913" not in req.text


def test_processing_failure_still_answers_with_safe_advice(client, monkeypatch):
    from backend.services import channel_service

    def boom(*a, **k):
        raise RuntimeError("analysis crashed")

    monkeypatch.setattr(channel_service, "check_message", boom)
    out = sms(client, demo_number(), PHISH)
    assert out["status"] == "failed" and "1930" in out["replies"][0]


@pytest.mark.parametrize(
    ("text", "lang"),
    [("पैसे गए", "hi"), ("माझे पैसे गेले आहे", "mr"), ("பணம் போனது", "ta"), ("টাকা গেছে", "bn"), ("ধন গ'ল ৰক্ষক", "as"),
     ("mere paise gaye bhai", "hi"), ("I lost money", "en")],
)  # fmt: skip
def test_language_detection(text, lang):
    from backend.services.channel_service import detect_language

    assert detect_language(text, "en")[0] == lang
