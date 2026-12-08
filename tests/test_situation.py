"""Replies that follow the person's situation (backend/services/situation.py): a tip for their kind of
scam, a calm line when they panic, "on their behalf" for a parent, the golden hour, where the UTR is in
their app, and the scammer's number asked first when it is the best lead."""

import itertools
import uuid

import pytest

from backend.services import situation

_numbers = itertools.count(90001)  # own range: test_conversation counts up from 50001


def demo_number() -> str:
    return f"+9190000{next(_numbers):05d}"


def sms(client, phone, text):
    r = client.post("/channels/sms/inbound", json={"from": phone, "text": text})
    assert r.status_code == 200, r.text
    return r.json()["replies"]


class Call:
    def __init__(self, client, language="hi"):
        self.client, self.phone, self.cid, self.language = client, demo_number(), f"sit-{uuid.uuid4().hex[:8]}", language

    def send(self, event, **kw):
        body = {"event": event, "from": self.phone, "call_id": self.cid, "language": self.language, **kw}
        r = self.client.post("/channels/voice/event", json=body)
        assert r.status_code == 200, r.text
        return r.json()

    def say(self, text):
        return self.send("speech", text=text)


def said(out) -> str:
    return " ".join(s["text"] for s in out["say"])


def case_of(phone):
    from backend.database.session import SessionLocal
    from backend.models import Incident

    with SessionLocal() as db:
        return db.query(Incident).filter(Incident.phone == phone).order_by(Incident.created_at.desc()).first()


# ------------------------------------------------------------------ reading the situation
@pytest.mark.parametrize(
    ("text", "scam_type"),
    [
        ("CBI officer ne video call pe digital arrest bola, 50000 bhej diye", "digital_arrest"),
        ("I scanned a QR code to receive money and 5000 went", "upi_collect"),
        ("customer care number from google, they made me install an app", "customer_care"),
        ("part time job task me 20000 laga diye", "job_task"),
        ("mere account se paise kat gaye", None),
    ],
)
def test_scam_type_is_read_from_the_words(text, scam_type):
    assert situation.read([text]).scam_type == scam_type


@pytest.mark.parametrize(
    ("text", "distress", "on_behalf", "app"),
    [
        ("please help, all my savings are gone", True, None, None),
        ("bahut pareshan hu, kya karu, sab chala gaya", True, None, None),
        ("मेरे पापा के खाते से फोनपे से पैसे गए, क्या करूँ", True, "मेरे पापा", "phonepe"),
        ("my father lost 20000 on google pay", False, "my father", "gpay"),
        ("mummy ke paytm se 5000 kat gaye", False, "mummy ke", "paytm"),
        ("I lost 20000 rupees", False, None, None),
    ],
)
def test_distress_family_and_app(text, distress, on_behalf, app):
    sit = situation.read([text])
    assert (sit.distress, sit.on_behalf, sit.app) == (distress, on_behalf, app)


def test_each_line_is_said_once_and_at_most_two_per_turn():
    state = {"known": {}}
    texts = ["please help, my father did a digital arrest video call with CBI"]
    first = situation.lines(state, texts)
    assert first == ["chat_sit_calm", "chat_sit_on_behalf"]  # the tip waits for the next turn
    assert situation.lines(state, texts) == ["chat_tip_digital_arrest"]
    assert situation.lines(state, texts) == []
    assert state["situation"]["on_behalf"] == "my father"


def test_nothing_is_stored_before_consent():
    state = {"known": {}}
    assert situation.lines(state, ["my father was scared, scanned a QR"], store=False) == [
        "chat_sit_calm",
        "chat_tip_upi_collect",
    ]
    assert "situation" not in state  # only which lines were said, nothing about the person


# ------------------------------------------------------------------ SMS
def test_sms_digital_arrest_report_follows_the_story(client, notify_outbox):
    phone = demo_number()
    first = sms(client, phone, "please help, CBI officer kept me on video call for digital arrest and I paid 50000 20 min ago")
    assert first[0].startswith("I understand")  # calm first, then the usual advice
    assert "1930" in first[1]
    assert any("video call" in r and "arrest" in r for r in first)  # their scam, not a generic line
    assert "YES" in first[-1]
    asked = sms(client, phone, "yes")
    text = " ".join(asked)
    assert "Rs 50,000" in text and "golden hour" in text
    assert "number" in asked[-1].lower() or "upi" in asked[-1].lower()  # the scammer's contact before the UTR
    assert "UTR" not in asked[-1]
    sms(client, phone, "9876501234")
    sms(client, phone, "pata nahi")
    inc = case_of(phone) or None
    assert inc is None  # not filed before the read-back is confirmed


def test_sms_no_utr_explains_where_it_is_in_their_app(client, notify_outbox):
    phone = demo_number()
    sms(client, phone, "my father lost 20000 on PhonePe 10 min ago to fraud.er@ybl")
    asked = sms(client, phone, "yes")
    assert any("on their behalf" in r for r in asked)
    assert "UTR" in asked[-1]
    later = sms(client, phone, "don't know")
    assert any("PhonePe" in r and "History" in r for r in later)
    sms(client, phone, "yes")
    inc = case_of(phone)
    assert inc.amount == 20000 and inc.utr is None
    assert inc.transcript.startswith('[Reported by a family member: "my father"]')


def test_sms_hindi_tip_and_acknowledgement_both_arrive(client, notify_outbox):
    phone = demo_number()
    sms(client, phone, "QR code scan kiya aur 15000 kat gaye 10 minute pehle")
    asked = sms(client, phone, "haan")
    text = " ".join(asked)
    assert "₹15,000" in text and "गोल्डन ऑवर" in text  # the read-back is never dropped for a long line


def test_plain_report_is_unchanged(client, notify_outbox):
    phone = demo_number()
    first = sms(client, phone, "I lost 20000 rupees")
    assert len(first) == 2 and "1930" in first[0] and "YES" in first[1]


# ------------------------------------------------------------------ calls
def test_call_follows_the_callers_story(client, notify_outbox):
    call = Call(client)
    call.send("call_start")
    consent = call.say("mere papa ne customer care ko phone kiya, unhone app dalwaya aur 30000 kat gaye")
    assert "कस्टमर केयर" in said(consent) and "हाँ या ना" in said(consent)
    q = call.say("haan ji")
    assert "उनकी ओर से" in said(q)  # for her father
    assert "UTR" not in said(q)  # a fake customer care: the number they called is asked first
