"""Replies that sound like a person who looked at the message (docs/PROJECT_PLAN.md §9, §10.1).

Specific reasons built by code from what was found (fake link host vs the brand's real site, a collect
request with its amount and payee, a 'digital arrest' call ...), an ordinary bank alert described as
one, "Got it: ..." before the next question, a calm consent ask, and calls that say the reason in
words instead of reading out a score.
"""

import itertools
import uuid

from backend.services import evidence

_numbers = itertools.count(30001)
PHISH = "Dear customer your SBI account will be blocked today. Update KYC now at http://sbi-kyc-update.xyz/claim"
COLLECT = "You have received a UPI collect request of Rs 4999 from refund.desk@ybl. Approve to receive money."


def demo_number() -> str:
    return f"+9190000{next(_numbers):05d}"


def sms(client, phone, text):
    r = client.post("/channels/sms/inbound", json={"from": phone, "text": text})
    assert r.status_code == 200, r.text
    return r.json()["replies"]


def test_collect_request_names_the_amount_and_who_gets_it(client):
    verdict = sms(client, demo_number(), COLLECT)[0]
    assert verdict.startswith("DANGER.")
    assert "Approving this collect request SENDS Rs 4,999 to refund.desk@ybl" in verdict


def test_awareness_message_about_collect_requests_is_not_flagged():
    ev = evidence.for_message("Never approve a collect request to receive money - it only sends money.")
    assert ev.reasons == []


def test_digital_arrest_and_otp_requests_get_their_own_reason(client):
    arrest = sms(client, demo_number(), "CBI officer here. You are under digital arrest. Stay on video call and transfer money.")[
        0
    ]
    assert "Police and CBI never arrest anyone or ask for money on a video call" in arrest
    otp = sms(client, demo_number(), "Share the OTP you received now to stop your account being blocked today")[0]
    assert "No bank or app ever asks for your OTP, PIN or CVV" in otp


def test_in_hindi_a_reason_that_does_not_fit_follows_whole_in_its_own_sms(client):
    replies = sms(client, demo_number(), "मेरा SBI खाता ब्लॉक होगा, KYC अपडेट करें http://sbi-kyc-update.xyz/claim")
    verdict, why, details, *_ = replies
    assert verdict.startswith("खतरा।") and "1930" in verdict
    assert why.startswith("कारण: sbi-kyc-update.xyz SBI की वेबसाइट नहीं है (असली: onlinesbi.sbi)")  # nothing cut
    assert "..." not in why and details.startswith("विवरण:")


def test_answers_are_acknowledged_before_the_next_question(client):
    phone = demo_number()
    consent = sms(client, phone, "FRAUD")[-1]
    assert consent.startswith("Don't panic, we will help.")
    sms(client, phone, "YES")
    replies = sms(client, phone, "bees hazar gaye 10 min pehle")
    after_amount = " ".join(replies)
    assert after_amount.startswith("Got it: Rs 20,000 (twenty thousand),") and "golden hour" in after_amount
    assert "UTR" in replies[-1]  # the next question comes last
    unclear = sms(client, phone, "I am not sure what you mean")[0]
    assert not unclear.startswith("Got it")  # nothing new understood: no acknowledgement

    hindi = demo_number()
    assert sms(client, hindi, "मेरे पैसे चले गए")[-1].startswith("घबराइए नहीं, हम मदद करेंगे।")  # report started in Hindi
    sms(client, hindi, "हाँ")
    assert sms(client, hindi, "बीस हज़ार गए दस मिनट पहले")[0].startswith("ठीक है: ₹20,000 (बीस हज़ार)")


def test_a_call_says_the_reason_in_words_not_a_score(client):
    phone, cid = demo_number(), f"call-{uuid.uuid4().hex[:6]}"

    def call(event, **kw):
        r = client.post("/channels/voice/event", json={"event": event, "from": phone, "call_id": cid, "language": "en", **kw})
        return " ".join(s["text"] for s in r.json()["say"])

    call("call_start")
    call("digits", digits="2")
    call("speech", text="s b i dash k y c dash update dot x y z slash claim")
    verdict = call("digits", digits="1")
    assert "Warning. This looks like a scam. sbi-kyc-update.xyz is not SBI's website" in verdict
    assert "out of 100" not in verdict
