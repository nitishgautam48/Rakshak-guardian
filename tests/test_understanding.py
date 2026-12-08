"""Wider understanding (D12 follow-up): more ways to say money was lost, the "at risk" situations (no money
gone yet), and meaning matching with example sentences between the rules and the LLM."""

import itertools

import pytest

from backend.services import understand

_numbers = itertools.count(70001)


def demo_number() -> str:
    return f"+9190000{next(_numbers):05d}"


def sms(client, phone, text):
    r = client.post("/channels/sms/inbound", json={"from": phone, "text": text})
    assert r.status_code == 200, r.text
    return r.json()["replies"]


@pytest.mark.parametrize(
    ("text", "intent", "topic"),
    [
        ("online job ke naam pe 5000 le liye", "report_loss", None),
        ("investment app me mere 50000 doob gaye", "report_loss", None),
        ("I lost 20000 rupees", "report_loss", None),
        ("ek aadmi ne bank wala bankar call kiya aur OTP maanga", "at_risk", "risk_contact"),
        ("बैंक के नाम से फ़ोन आया था, OTP माँग रहे थे", "at_risk", "risk_contact"),
        ("I think I am being scammed", "at_risk", "risk_contact"),
        ("maine galti se ek link pe click kar diya", "at_risk", "risk_link"),
        ("मैंने एक लिंक पर क्लिक कर दिया", "at_risk", "risk_link"),
        ("anydesk install karwaya tha", "at_risk", "risk_remote"),
        ("my account got hacked", "at_risk", "risk_hacked"),
        ("mera UPI PIN kisi ko bata diya", "at_risk", "shared_otp"),
        # a message written to the reader is a forwarded scam to check, not the person's own situation
        ("CBI officer here. You are under digital arrest. Stay on video call and transfer money.", "unknown", None),
        ("Your account is hacked, click here to secure it", "unknown", None),
    ],
)
def test_more_ways_of_saying_it(text, intent, topic):
    meaning = understand.rules(text)
    assert (meaning.intent, meaning.topic) == (intent, topic)


def test_at_risk_on_sms_gets_urgent_advice_then_a_report_if_money_went(client, notify_outbox):
    phone = demo_number()
    first = sms(client, phone, "maine galti se ek link pe click kar diya")
    assert first[0].startswith("उस पेज पर कुछ न भरें") and any("पैसा गया" in r for r in first)  # Hinglish -> Hindi
    report = sms(client, phone, "haan")
    assert any("1930" in r for r in report)  # money went: the report starts (advice, then consent)
    other = demo_number()
    sms(client, other, "someone called pretending to be from my bank")
    bye = sms(client, other, "no")[0]  # no money went: a goodbye (its wording changes from turn to turn)
    assert "OTP" in bye or "suspicious" in bye


def test_at_risk_on_a_call(client):
    from tests.test_conversation import Call, said

    call = Call(client, "en")
    call.send("call_start")
    out = call.say("they made me install anydesk on my phone")
    assert "uninstall that app" in said(out) and "Has any money gone" in said(out) and out["expect"] == "speech"
    report = call.say("yes")
    assert "1930" in said(report)  # into the report: advice and consent
    safe = Call(client, "en")
    safe.send("call_start")
    safe.say("someone called pretending to be from my bank")
    assert "anything else" in said(safe.say("no"))


def test_meaning_matching_picks_the_closest_examples(monkeypatch):
    import numpy as np

    from backend.services import meaning

    vocab = ["paise", "job", "link", "anydesk", "status", "hello"]

    def fake_embed(texts, timeout):  # a bag of words stands in for the embedding model
        return [[float(w in t.lower()) for w in vocab] + [0.01] for t in texts]

    monkeypatch.setattr(meaning.settings, "MEANING_MATCH_ENABLED", True)
    monkeypatch.setattr(meaning, "_embed", fake_embed)
    monkeypatch.setattr(meaning.settings, "MEANING_MATCH_MIN", 0.5)
    index = meaning._Index("intents")
    index._build()
    assert index.vectors is not None and np.isclose(np.linalg.norm(index.vectors[0]), 1.0)
    monkeypatch.setitem(meaning._indexes, "intents", index)
    assert meaning.match("anydesk wala kuch hua")[0] == "at_risk:risk_remote"
    assert meaning.match("zzz") is None  # nothing close: the LLM (or nobody) decides
    found = understand.by_examples("unhone anydesk daalne ko bola")
    assert (found.intent, found.topic, found.source) == ("at_risk", "risk_remote", "match")
    assert understand.by_examples("Your anydesk is ready") is None  # written to the reader: a message to check


def test_meaning_matching_is_skipped_when_off_or_not_ready(monkeypatch):
    from backend.services import meaning

    monkeypatch.setattr(meaning.settings, "MEANING_MATCH_ENABLED", False)
    assert meaning.match("anything") is None
    monkeypatch.setattr(meaning.settings, "MEANING_MATCH_ENABLED", True)
    index = meaning._Index("intents")
    index.failed_at = 10**12  # failed just now: no retry yet
    monkeypatch.setitem(meaning._indexes, "intents", index)
    assert meaning.match("anything") is None


def test_rules_alone_understand_most_of_the_evaluation_sentences():
    """A floor, not a target: scripts/eval_understanding.py shows the misses (left for meaning matching and
    the LLM). A change that makes the rules worse fails here."""
    import json

    from backend.services import scam_types
    from backend.services.meaning import DATA

    rows = json.loads((DATA.parent / "understanding_eval.json").read_text(encoding="utf-8"))["rows"]
    right = sum(
        understand.rules(r["text"]).intent == r["intent"] and r["topic"] in (None, understand.rules(r["text"]).topic)
        for r in rows
    )
    assert right / len(rows) >= 0.85, f"{right}/{len(rows)}"
    tagged = [r for r in rows if r["scam_type"]]
    tags = sum(
        (t.scam_type if (t := scam_types.classify([r["text"]], use_match=False)) else None) == r["scam_type"] for r in tagged
    )
    assert tags / len(tagged) >= 0.9, f"{tags}/{len(tagged)}"
