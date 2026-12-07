"""Scam-type tags on every case (SMS, call, web), "what to ask" for the responder, counts per type."""

import itertools
import json

import pytest

from backend.services import incident_service, scam_types
from tests.test_responder import _user

_numbers = itertools.count(80001)  # own range: no other test uses these demo numbers


def demo_number() -> str:
    return f"+9190000{next(_numbers):05d}"


def sms(client, phone, text):
    r = client.post("/channels/sms/inbound", json={"from": phone, "text": text})
    assert r.status_code == 200, r.text
    return r.json()["replies"]


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("online job ke naam pe 5000 le liye", "job_task"),
        ("video call pe police ne digital arrest kiya", "digital_arrest"),
        ("डिजिटल अरेस्ट करके पैसे लिए", "digital_arrest"),
        ("QR code scan kiya aur paise kat gaye", "upi_collect"),
        ("google pe customer care number mila unhone paise kaat liye", "customer_care"),
        ("trading app me paise lagaye", "investment"),
        ("olx pe army wale ne advance liya", "shopping_seller"),
        ("dost ki DP lagakar paise mange", "relative_impersonation"),
        ("loan app wale dhamki de rahe", "loan_app"),
        ("mere account se paise kat gaye", None),  # says nothing about how: not guessed
    ],
)
def test_tags_from_the_victims_words(text, kind):
    tag = scam_types.classify([text], use_match=False)
    assert (tag.scam_type if tag else None) == kind


def test_every_type_in_the_examples_file_is_a_case_type_with_a_label_and_what_to_ask():
    data = json.loads(scam_types.meaning.DATA.read_text(encoding="utf-8"))["scam_types"]
    assert set(data) == set(incident_service.SCAM_TYPES)
    for kind, entry in data.items():
        assert entry["label"]["en"] and entry["label"]["hi"] and entry["ask"], kind


def test_an_sms_report_is_tagged_and_the_responder_sees_why_and_what_to_ask(client, register, notify_outbox):
    phone = demo_number()
    for text in ("online job ke naam pe 7000 le liye", "haan", "15 min pehle", "412345678901", "task.pay@ybl", "haan sahi hai"):
        sms(client, phone, text)
    h, _ = _user(client, register, role="responder")
    case = next(c for c in client.get("/incidents/queue", headers=h).json() if c["phone"] == phone)
    assert case["scam_type"] == "job_task" and case["scam_type_label"] == "Online job / task scam"
    assert case["amount"] == 7000  # "7000 le liye": the amount is read too
    assert "job" in case["field_sources"]["scam_type"] and "Telegram" in case["scam_type_ask"]
    fixed = client.patch(f"/incidents/{case['id']}", headers=h, json={"scam_type": "investment"})
    assert fixed.status_code == 200 and fixed.json()["scam_type"] == "investment"  # a responder can correct it


def test_stats_for_the_responder_console(client, register, notify_outbox):
    h, _ = _user(client, register, role="responder")
    phone = demo_number()
    for text in ("QR code scan kiya aur paise kat gaye", "haan", "10 min pehle", "412345678902", "qr.pay@ybl", "haan"):
        sms(client, phone, text)
    stats = client.get("/incidents/stats", headers=h, params={"days": 7}).json()
    assert stats["open"] >= 1 and stats["days"] == 7
    qr = next(r for r in stats["by_scam_type"] if r["scam_type"] == "upi_collect")
    assert qr["count"] >= 1 and qr["label"].startswith("UPI collect")
    victim, _ = _user(client, register)
    assert client.get("/incidents/stats", headers=victim).status_code == 403  # responders and admins only
