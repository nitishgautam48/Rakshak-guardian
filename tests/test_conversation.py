"""Natural back-and-forth on SMS and calls (decision D12): no keywords or menus needed, side questions
answered without losing the place, keywords and the keypad still work as a backup."""

import asyncio
import itertools
import uuid

import pytest

from backend.services import understand
from backend.services.extract import answer_yes_no

_numbers = itertools.count(50001)


def demo_number() -> str:
    return f"+9190000{next(_numbers):05d}"


def sms(client, phone, text):
    r = client.post("/channels/sms/inbound", json={"from": phone, "text": text})
    assert r.status_code == 200, r.text
    return r.json()["replies"]


class Call:
    def __init__(self, client, language="hi"):
        self.client, self.phone, self.cid, self.language = client, demo_number(), f"conv-{uuid.uuid4().hex[:8]}", language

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


# ------------------------------------------------------------------ understanding
@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("mere account se 20000 kat gaye", "report_loss"),
        ("मेरे खाते से पैसे कट गए", "report_loss"),
        ("my father was scammed by a fake bank call", "report_loss"),
        ("I lost 20000 rupees on UPI ten minutes ago", "report_loss"),
        ("someone took 5000 from my account", "report_loss"),
        ("I lost my phone", "unknown"),
        ("ye message sahi hai kya?", "check_message"),
        ("I got a message, can you check if it is real?", "check_message"),
        ("meri complaint ka kya hua", "status"),
        ("what happened to my complaint?", "status"),
        ("officer se baat karni hai", "human"),
        ("namaste ji", "greet"),
        ("ok thanks", "bye"),
        ("paise wapas milenge kya?", "question"),
        ("asdf qwer", "unknown"),
    ],
)
def test_intents_in_hindi_hinglish_and_english(text, intent):
    assert understand.rules(text).intent == intent


def test_a_forwarded_bank_style_scam_is_a_message_to_check_not_a_loss():
    forwarded = "Dear customer Rs 5000 debited from your account. If not you, call 9876543210 http://sbi-help.xyz"
    assert understand.rules(forwarded).intent != "report_loss"
    assert understand.rules("mera 5000 kat gaya, ye link aaya tha http://sbi-help.xyz").intent == "report_loss"


@pytest.mark.parametrize(
    ("text", "answer"),
    [("haan ji likh lijiye", True), ("bilkul", True), ("जी हाँ", True), ("nahi chahiye", False), ("sahi nahi hai", False),
     ("galat hai", False), ("1", True), ("2", False), ("mere paise kat gaye 10 min pehle", None)],
)  # fmt: skip
def test_natural_yes_and_no(text, answer):
    assert answer_yes_no(text) is answer


def test_the_llm_only_picks_from_the_fixed_intents(monkeypatch):
    class FakeLLM:
        def chat_json(self, messages, **kw):
            return {"intent": "file_the_case_now", "topic": None}  # not an intent: ignored

    monkeypatch.setattr("backend.ai.ollama_client.get_ollama", lambda: FakeLLM())
    monkeypatch.setattr(understand.settings, "LLM_ENABLED", True)
    assert understand.understand("blah blah something odd").intent == "unknown"


# ------------------------------------------------------------------ SMS
def test_sms_report_without_keywords_with_a_side_question(client, notify_outbox):
    phone = demo_number()
    first = sms(client, phone, "mere account se 20000 kat gaye 10 min pehle")  # Hinglish -> Hindi replies
    assert "1930" in first[0] and "YES" in first[-1]  # advice first, then consent (D5)
    asked = sms(client, phone, "haan ji likh lijiye")
    assert "₹20,000" in asked[0] and "UTR" in asked[-1]  # what was said first is used once they agree
    assert "गोल्डन ऑवर" in " ".join(asked)  # 10 minutes ago: still inside the golden hour
    side = sms(client, phone, "paise wapas milenge kya?")
    assert side[0].startswith("पैसे वापस आने का वादा नहीं")
    assert side[1].startswith("शिकायत पर लौटते हैं:") and "UTR" in side[1]  # same question, not lost
    sms(client, phone, "412345678901")
    sms(client, phone, "fraud.er@ybl")
    sms(client, phone, "haan sahi hai")
    inc = case_of(phone)
    assert inc.amount == 20000 and inc.utr == "412345678901" and inc.scammer_upi == "fraud.er@ybl"
    assert inc.channel == "sms" and inc.status in ("awaiting_approval", "awaiting_info")


def test_sms_greeting_check_status_human_and_bye(client):
    phone = demo_number()
    hello = sms(client, phone, "hello")
    assert "automated assistant" in hello[0] and len(hello) == 1  # a greeting, not a keyword list
    ask = sms(client, phone, "is this message real?")
    assert "send me the message" in ask[0] or "Forward or paste" in ask[0]
    verdict = sms(client, phone, "Your SBI KYC expired. Update now at sbi-kyc-update.xyz")
    assert verdict[0].startswith("DANGER")
    assert sms(client, phone, "what happened to my complaint?")[0].startswith("No case found")
    assert "call 1930" in sms(client, phone, "I want to talk to an officer")[0]
    byes = sms(client, phone, "thank you")[0] + sms(client, phone, "thanks")[0]  # two wordings, in turn
    assert "OTP" in byes and "suspicious" in byes
    assert "did not" in sms(client, phone, "asdf qwer")[0]  # "Sorry, I did not follow ..."


def test_sms_question_answered_by_the_llm_or_honestly_not(client, monkeypatch):
    phone = demo_number()
    monkeypatch.setattr(understand, "answer_question", lambda text, language, spoken=False: "Banks never ask for your PIN.")
    assert sms(client, phone, "why do banks never ask for pin?")[0] == "Banks never ask for your PIN."
    monkeypatch.setattr(understand, "answer_question", lambda text, language, spoken=False: None)  # LLM off / slow
    assert sms(client, phone, "why do banks never ask for pin?")[0].startswith("Sorry, I cannot answer that one")


def test_sms_consent_declined_in_words_saves_nothing(client):
    phone = demo_number()
    sms(client, phone, "I lost money")
    assert "nothing was saved" in sms(client, phone, "no thanks")[0]
    hindi = demo_number()
    sms(client, hindi, "paise kat gaye")
    assert "कुछ सेव नहीं हुआ" in sms(client, hindi, "nahi chahiye")[0]  # a "no", not a STOP
    assert case_of(hindi) is None
    assert case_of(phone) is None


def test_sms_hindi_report_gets_hindi_replies(client):
    replies = sms(client, demo_number(), "मेरे खाते से पैसे कट गए")
    assert "1930" in replies[0] and "पैसे" in replies[0]


# ------------------------------------------------------------------ calls
def test_call_report_by_free_speech_end_to_end(client, notify_outbox):
    call = Call(client)
    hello = call.send("call_start")
    assert "क्या हुआ" in said(hello) and hello["expect"] == "speech"
    consent = call.say("mere account se bees hazar kat gaye das minute pehle")
    assert "1930" in said(consent) and "हाँ या ना" in said(consent)
    q = call.say("haan ji")
    assert "बीस हज़ार" in said(q) and "UTR" in said(q)  # the facts said first are read back
    side = call.say("paise wapas milenge kya?")
    assert "वादा नहीं" in said(side) and "शिकायत पर लौटते हैं" in said(side) and side["expect"] == "speech"
    call.say("nahi hai")  # no UTR: skipped
    back = call.say("fraud.er@ybl")
    assert "दोबारा सुनिए" in said(back)
    done = call.say("haan sahi hai")
    assert done["case_no"] and done["hangup"]
    inc = case_of(call.phone)
    assert inc.channel == "voice" and inc.amount == 20000 and inc.field_sources["amount"].startswith("Call from victim")


def test_call_side_talk_questions_human_and_goodbye(client, monkeypatch):
    monkeypatch.setattr("backend.config.settings.RESPONDER_EXTENSION", "2001")
    call = Call(client, "en")
    call.send("call_start")
    assert "how can I help" in said(call.say("hello"))
    who = call.say("are you a robot?")
    assert "computer program" in said(who) and "anything else" in said(who)
    assert call.say("no thanks")["hangup"]

    call2 = Call(client, "en")
    call2.send("call_start")
    officer = call2.say("I want to talk to a real person")
    assert officer["transfer"] == "2001" and "Connecting you" in said(officer)


def test_call_stop_inside_a_report_and_silence_handling(client):
    call = Call(client, "en")
    call.send("call_start")
    call.say("I lost money on UPI just now")
    call.say("yes")
    stopped = call.say("leave it")
    assert "stopped" in said(stopped) and stopped["hangup"]

    quiet = Call(client, "en")
    quiet.send("call_start")
    first = quiet.say("")
    assert "could not hear you" in said(first) and first["expect"] == "speech"
    second = quiet.say("")
    assert "keypad" in said(second)  # the keypad is offered
    third = quiet.say("")
    assert third["hangup"]


def test_call_message_read_out_is_checked_on_the_call(client):
    call = Call(client, "en")
    call.send("call_start")
    out = call.say("someone called me saying my account will be blocked today, share the OTP to stop it")
    assert "Let me check that message" in said(out) and "anything else" in said(out)


def phone_wav(seconds=1.0, level=0.02, rate=8000, freq=300.0) -> bytes:
    """A telephone recording as Asterisk makes it: 8 kHz mono 16-bit, a tone at `level` (0 = silence)."""
    import io
    import math
    import struct
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        n = int(seconds * rate)
        w.writeframes(b"".join(struct.pack("<h", int(level * 32767 * math.sin(2 * math.pi * freq * t / rate))) for t in range(n)))
    return buf.getvalue()


def test_phone_audio_is_cleaned_up_for_whisper():
    from backend.voice import stt

    samples, stats = stt.phone_audio(phone_wav(1.0, level=0.05))
    assert len(samples) == 16000  # 8 kHz -> 16 kHz, what Whisper expects
    assert -32 < stats["rms_db"] < -28 and abs(stats["seconds"] - 1.0) < 0.01  # a quiet line (-29 dBFS)
    assert 0.85 < float(abs(samples).max()) < 0.91  # brought up to a normal level
    faint, _ = stt.phone_audio(phone_wav(1.0, level=0.002))
    assert float(abs(faint).max()) < 0.07  # at most +30 dB: line noise is not blown up into "speech"
    _, silent = stt.phone_audio(phone_wav(0.5, level=0))
    assert silent["rms_db"] == -120.0


class FakeFaster:
    """faster-whisper's interface: detect_language(audio) and transcribe() -> (segments, info)."""

    def __init__(self, probs, segments):
        self.probs, self.segments, self.calls = probs, segments, []

    def detect_language(self, audio):
        best = max(self.probs, key=self.probs.get)
        return best, self.probs[best], list(self.probs.items())

    def transcribe(self, samples, **kw):
        from types import SimpleNamespace

        self.calls.append(kw)
        return iter(SimpleNamespace(**seg) for seg in self.segments), None


SEGMENTS = [{"text": " mere paise kat gaye", "no_speech_prob": 0.1, "avg_logprob": -0.3},
            {"text": " Thank you.", "no_speech_prob": 0.9, "avg_logprob": -1.2}]  # invented on line noise  # fmt: skip


def test_whisper_hallucinations_on_noise_are_dropped_and_language_is_hindi_or_english(monkeypatch):
    from backend.voice import stt

    model = FakeFaster({"en": 0.2, "ur": 0.5, "hi": 0.1}, SEGMENTS)
    monkeypatch.setattr(stt, "_load_phone", lambda: ("faster", model))
    heard = stt.transcribe_phone([0.0] * 16000, None)
    assert heard.text == "mere paise kat gaye" and heard.language == "hi"  # Urdu counts as Hindi
    assert 0.7 < heard.confidence < 0.8  # exp(-0.3), from the segment kept
    kw = model.calls[-1]
    assert kw["language"] == "hi" and kw["condition_on_previous_text"] is False
    assert kw["vad_filter"] is True and kw["max_new_tokens"] and kw["initial_prompt"] is None  # 1 s: no hint
    stt.transcribe_phone([0.0] * 16000 * 3, "hi")
    hint = model.calls[-1]["initial_prompt"]
    assert hint and "\u0928\u0939\u0940\u0902" not in hint  # a longer answer gets the hint, never "nahin" in it
    model.probs = {"en": 0.7, "hi": 0.2}
    assert stt.transcribe_phone([0.0] * 16000, None).language == "hi"  # said "English", but the words are Hinglish
    model.segments = [{"text": " my money was taken", "no_speech_prob": 0.1, "avg_logprob": -0.3}]
    assert stt.transcribe_phone([0.0] * 16000, None).language == "en"
    assert stt.transcribe_phone([0.0] * 16000, "hi").language == "hi"  # later answers: the call's language


def test_a_clear_switch_of_language_mid_call_is_followed(monkeypatch):
    from backend.voice import stt

    model = FakeFaster({"en": 0.95, "hi": 0.05}, [{"text": " I want to talk in English", "no_speech_prob": 0.0,
                                                   "avg_logprob": -0.2}])  # fmt: skip
    monkeypatch.setattr(stt, "_load_phone", lambda: ("faster", model))
    long_answer = [0.0] * 16000 * 2
    assert stt.transcribe_phone(long_answer, "hi", switchable=True).language == "en"  # clearly English now
    model.probs = {"en": 0.6, "hi": 0.4}
    assert stt.transcribe_phone(long_answer, "hi", switchable=True).language == "hi"  # not sure: stay in Hindi
    model.probs = {"en": 0.99, "hi": 0.01}
    assert stt.transcribe_phone([0.0] * 8000, "hi", switchable=True).language == "hi"  # "yes" is too short to tell


def test_openai_whisper_is_the_fallback_engine(monkeypatch):
    import sys
    from types import SimpleNamespace

    from backend.voice import stt

    class OldWhisper:
        device = SimpleNamespace(type="cpu")
        dims = SimpleNamespace(n_mels=80)

        def detect_language(self, mel):
            return None, {"hi": 0.8, "en": 0.2}

        def transcribe(self, samples, **kw):
            return {"text": "x", "segments": SEGMENTS}

    fake = SimpleNamespace(log_mel_spectrogram=lambda a, n_mels: SimpleNamespace(to=lambda d: a), pad_or_trim=lambda a: a)
    monkeypatch.setitem(sys.modules, "whisper", fake)
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # not installed
    monkeypatch.setattr(stt, "_phone", None)
    monkeypatch.setattr(stt, "_load", lambda: OldWhisper())
    monkeypatch.setattr(stt.settings, "VOICE_ENABLED", True)
    assert stt.phone_engine() == "whisper"
    assert stt.transcribe_phone([0.0] * 16000, None).text == "mere paise kat gaye"
    monkeypatch.setattr(stt, "_phone", None)


def test_silence_is_not_sent_to_whisper_and_answers_are_logged(monkeypatch, caplog):
    from types import SimpleNamespace

    from backend.callcontrol import media
    from backend.voice import stt

    calls = []

    def fake(samples, language, switchable=False):
        calls.append(language)
        return SimpleNamespace(text="my money is gone", language="en", confidence=0.9, language_probability=0.9)

    monkeypatch.setattr(stt, "transcribe_phone", fake)
    voice = media.Voice("/tmp")
    caplog.set_level("INFO")
    assert asyncio.run(voice.transcribe(phone_wav(1.0, level=0), None, tag="t-1")).text == ""
    assert calls == [] and "silent" in caplog.text
    heard = asyncio.run(voice.transcribe(phone_wav(1.0, level=0.05), None, tag="t-2"))
    assert heard == ("my money is gone", "en", 0.9, 0.9)
    assert calls == [None] and "t-2: 1.0 s" in caplog.text and "my money" not in caplog.text  # words are not logged
    assert asyncio.run(voice.transcribe(b"not a wav file" * 400, "hi")).text == ""  # never crashes a call


class EventAri:
    """Fake ARI: records what call control asks for; the test plays Asterisk's events."""

    def __init__(self, call_ref):
        self.call_ref, self.ops = call_ref, []

    async def record(self, channel, name, max_silence, max_duration=60, beep=False):
        self.ops.append(("record", max_silence))
        self.name = name

    async def stop_recording(self, name):
        self.ops.append(("stop", round(__import__("time").monotonic() - self.t0, 1)))
        self.call_ref[0].deliver({"type": "RecordingFinished", "recording": {"name": name}})

    async def recording_file(self, name):
        return b"audio"

    async def delete_recording(self, name):
        self.ops.append(("delete",))


def listening_call(monkeypatch, start_seconds=0.5):
    import time

    from backend.callcontrol import call as call_mod

    monkeypatch.setattr(call_mod.settings, "CALL_START_SECONDS", start_seconds)
    ref = [None]
    ari = EventAri(ref)
    ari.t0 = time.monotonic()

    from backend.callcontrol.media import Heard

    class Voice:
        said = ["haan ji"]

        async def transcribe(self, audio, language, tag="", switchable=False):
            return Heard(self.said.pop(0) if audio and self.said else "", "hi", 0.8) if audio else Heard("", None, 0.0)

    app = type("A", (), {"ari": ari, "api": None, "voice": Voice()})()
    c = call_mod.Call(app, {"id": "ch1", "caller": {"number": "1001"}})
    c.talk_detect = True
    ref[0] = c
    return c, ari


def test_an_answer_ends_when_the_caller_stops_talking_not_on_asterisk_silence(monkeypatch):
    c, ari = listening_call(monkeypatch, start_seconds=5)

    async def flow():
        task = asyncio.create_task(c.listen())
        await asyncio.sleep(0.6)  # a pause before answering is fine
        c.deliver({"type": "ChannelTalkingStarted"})
        await asyncio.sleep(0.2)
        c.deliver({"type": "ChannelTalkingFinished"})
        return await task

    assert asyncio.run(flow()) == ("speech", "haan ji")
    assert ari.ops[0] == ("record", 0)  # no Asterisk silence cut-off (it trims a quiet answer to nothing)
    assert ari.ops[1][0] == "stop" and ari.ops[1][1] >= 0.7


def test_no_talking_heard_still_looks_at_the_recording_and_a_key_press_wins(monkeypatch):
    c, ari = listening_call(monkeypatch, start_seconds=0.3)
    assert asyncio.run(c.listen()) == ("speech", "haan ji")  # a voice too quiet for talk detection is still heard
    assert ari.ops[1][0] == "stop"

    c, ari = listening_call(monkeypatch, start_seconds=5)

    async def keyed():
        task = asyncio.create_task(c.listen())
        await asyncio.sleep(0.1)
        c.deliver({"type": "ChannelDtmfReceived", "digit": "1"})
        return await task

    assert asyncio.run(keyed()) == ("digits", "1")
    assert ("delete",) in ari.ops


def test_info_needed_sms_asks_for_the_missing_detail_and_skip_goes_back_to_the_responder(client, notify_outbox):
    phone = demo_number()
    for text in ("I lost money", "yes", "Rs 7000", "15 min ago", "SKIP", "x.y@ybl", "yes"):
        sms(client, phone, text)
    inc = case_of(phone)
    assert inc.status == "awaiting_info"
    asked = [n for n in notify_outbox if n["template"] == "case_info_needed"][-1]
    assert "UTR" in asked["text"] and "submitted with missing details" not in asked["text"]  # a question, not an audit note
    sms(client, phone, "don't have it")
    assert case_of(phone).status == "awaiting_approval"  # the responder decides without it


def test_call_with_hindi_as_whisper_writes_it(client, notify_outbox):
    """Whisper ends Hindi sentences with a danda and writes numbers as digits: "हां।", "20,000"."""
    call = Call(client)
    call.send("call_start")
    consent = call.say("मेरे खाते से 20,000 रुपए कट गए।")
    assert "हाँ या ना" in said(consent)
    asked = call.say("हां।")
    assert "बीस हज़ार" in said(asked) and "कब हुआ" in said(asked)  # the amount was understood; the time is next
    out = call.say("दस मिनट पहले।")
    for _ in range(8):  # the other questions: "नहीं पता।" until the read-back, then "हां जी, सही है।"
        out = call.say("हां जी, सही है।" if "दोबारा सुनिए" in said(out) else "नहीं पता।")
        if out.get("case_no"):
            break
    assert out["case_no"] and case_of(call.phone).amount == 20000
    nope = Call(client)
    nope.send("call_start")
    nope.say("मेरे पैसे कट गए।")
    assert "कुछ सेव नहीं" in said(nope.say("नहीं।")) or case_of(nope.phone) is None


# ------------------------------------------------------------------ more like a person (D12 follow-up)
def ids(out) -> list[str]:
    return [s["template_id"] for s in out["say"]]


def test_repeated_lines_change_wording_turn_to_turn(client, monkeypatch):
    monkeypatch.setattr("backend.config.settings.CALL_LINE_VARIANTS", True)
    call = Call(client, "en")
    call.send("call_start")
    first, second = call.say(""), call.say("")
    sorry = [i for i in ids(first) + ids(second) if i.startswith("voice_no_input")]
    assert len(sorry) == 2 and sorry[0] != sorry[1]  # not the same sentence twice in a row


def test_a_detail_heard_with_low_confidence_is_read_back_first(client):
    call = Call(client)
    call.send("call_start")
    call.say("mere paise kat gaye")
    asked = call.say("haan")
    assert "कितने पैसे" in said(asked)
    check = call.send("speech", text="bees hazar", confidence=0.3)  # a bad line: Whisper unsure
    assert ids(check) == ["voice_heard_check"] and "बीस हज़ार" in said(check)
    again = call.send("speech", text="nahi", confidence=0.9)
    assert ids(again) == ["voice_heard_again"] and "कितने पैसे" in said(again)
    check = call.send("speech", text="tees hazar", confidence=0.3)
    assert "तीस हज़ार" in said(check)
    ok = call.send("speech", text="haan sahi", confidence=0.9)
    assert "तीस हज़ार" in said(ok) and "कब हुआ" in said(ok)  # accepted, the next question
    clear = Call(client)
    clear.send("call_start")
    clear.say("mere paise kat gaye")
    clear.say("haan")
    assert "कब हुआ" in said(clear.send("speech", text="bees hazar", confidence=0.9))  # sure: no check


def test_a_returning_caller_is_greeted_with_their_case(client, notify_outbox):
    call = Call(client, "en")
    call.send("call_start")
    for text in ("I lost 5000 rupees on UPI 10 minutes ago", "yes", "412345678901", "x.y@ybl", "yes"):
        out = call.say(text)
    case_no = out["case_no"]
    again = Call(client, "en")
    again.phone = call.phone
    hello = again.send("call_start")
    assert ids(hello) == ["voice_hello_known"] and str(case_no) in said(hello)
    status = again.say("yes")
    assert str(case_no) in said(status) and "anything else" in said(status)
    other = Call(client, "en")
    other.phone = call.phone
    other.send("call_start")
    assert ids(other.say("no, something new happened")) == ["voice_how_help"]


def test_transfer_briefs_the_responder_so_the_caller_need_not_repeat(client, monkeypatch):
    monkeypatch.setattr("backend.config.settings.RESPONDER_EXTENSION", "2001")
    call = Call(client)
    call.send("call_start")
    call.say("mere 20000 kat gaye")
    call.say("haan")
    out = call.say("officer se baat karni hai")
    assert out["transfer"] == "2001" and "voice_transfer_warm" in ids(out)
    assert out["brief"]["language"] == "en" and "twenty thousand rupees" in out["brief"]["text"]
    assert "not yet filed" in out["brief"]["text"]
    new = Call(client, "en")
    new.send("call_start")
    fresh = new.say("I want to talk to a real person")
    assert "voice_transfer" in ids(fresh) and "nothing reported yet" in fresh["brief"]["text"]


def test_call_back_after_a_dropped_report_recaps_and_asks_for_the_missing_detail(client, notify_outbox):
    from sqlalchemy import select

    from backend.database.session import SessionLocal
    from backend.models import Callback

    call = Call(client, "en")
    call.send("call_start")
    call.say("I lost 7000 rupees")
    call.say("yes")
    call.say("15 minutes ago")
    call.send("hangup")  # cut off before the UTR question was answered
    with SessionLocal() as db:
        cb = db.scalars(select(Callback).where(Callback.phone == call.phone)).all()[-1]
        script = [line["template_id"] for line in cb.script]
        text = " ".join(line["text"] for line in cb.script)
    assert script == ["voice_callback_drop", "voice_ask_missing"]
    assert "You told us: seven thousand rupees" in text and "UTR" in text
    back = Call(client, "en")  # the call-back: the answer updates the case
    back.phone = call.phone
    back.cid = f"cb-{back.cid}"
    updated = back.say("412345678901")
    assert "voice_case_updated" in ids(updated)[0] and case_of(call.phone).utr == "412345678901"


def test_an_unfinished_answer_is_listened_to_longer_and_joined(monkeypatch):
    from backend.callcontrol.media import Heard

    c, ari = listening_call(monkeypatch, start_seconds=0.3)
    monkeypatch.setattr("backend.config.settings.CALL_CONTINUE_SECONDS", 0.3)
    parts = ["mere paise kat gaye aur", "phir unhone OTP maanga"]

    class Voice:
        async def transcribe(self, audio, language, tag="", switchable=False):
            return Heard(parts.pop(0), "hi", 0.8)

    c.voice = Voice()
    assert asyncio.run(c.listen()) == ("speech", "mere paise kat gaye aur phir unhone OTP maanga")
    assert [op[0] for op in ari.ops].count("record") == 2  # listened once more after "aur"


def test_the_caller_hears_ji_at_once_and_long_lines_start_after_the_first_sentence(monkeypatch, tmp_path):
    from backend.callcontrol import call as call_mod
    from backend.callcontrol.media import Voice

    (tmp_path / "hi").mkdir()
    import wave

    for key in ("voice_hmm_1", "voice_hmm_2", "voice_hmm_3"):
        with wave.open(str(tmp_path / "hi" / f"{key}.wav"), "wb") as w:  # half a second, like a real "ji"
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\0\0" * 4000)
    events = []

    class Ari:
        async def play(self, channel, media, pid):
            events.append(("play", media))
            c.deliver({"type": "PlaybackFinished", "playback": {"id": pid}})

    class SlowVoice(Voice):
        async def media(self, line, lang):
            await asyncio.sleep(0.05)
            events.append(("ready", line["text"]))
            return "sound:" + line["text"][:12]

    class Api:
        async def event(self, *a, **kw):
            await asyncio.sleep(0.2)
            return {"say": [], "expect": "none"}

    app = type("A", (), {"ari": Ari(), "api": Api(), "voice": SlowVoice(str(tmp_path))})()
    c = call_mod.Call(app, {"id": "ch1", "caller": {"number": "1001"}})
    asyncio.run(c.backend("speech", ack=True, text="haan"))
    assert events[0][0] == "play" and events[0][1].startswith("sound:rakshak/hi/voice_hmm_")  # before the reply
    events.clear()
    line = {
        "template_id": "voice_case_registered",
        "text": "Dhanyavaad. Aapki shikayat case 4821 hai. Ek jaanchkarta ise dekhega.",
    }
    asyncio.run(c.say([line]))
    assert [e[0] for e in events] == ["ready", "play", "ready", "play"]  # part 1 plays before part 2 is ready


def test_warm_transfer_plays_the_summary_to_the_responder_before_connecting(monkeypatch):
    from backend.callcontrol import call as call_mod

    ops = []

    class Ari:
        async def bridge(self):
            return "br1"

        async def add_to_bridge(self, bridge, channel):
            ops.append(("bridge", channel))

        async def play_on_bridge(self, bridge, media, pid):
            ops.append(("ringback", media))

        async def originate(self, endpoint, app_args, caller_id, timeout):
            ops.append(("dial", caller_id))
            asyncio.get_running_loop().call_later(0.05, c.deliver, {"type": "TransferAnswered", "peer": "resp1"})
            return {"id": "resp1"}

        async def play(self, channel, media, pid):
            ops.append(("play", channel, media))
            asyncio.get_running_loop().call_later(0.05, c.deliver, {"type": "PlaybackFinished", "playback": {"id": pid}})
            asyncio.get_running_loop().call_later(0.2, c.deliver, {"type": "PeerLeft"})

        async def stop_playback(self, pid):
            ops.append(("stop ringback",))

    class Voice:
        async def media(self, line, lang):
            return f"sound:brief-{lang}"

    app = type("A", (), {"ari": Ari(), "api": None, "voice": Voice(), "transfers": {}})()
    c = call_mod.Call(app, {"id": "caller1", "caller": {"number": "1001"}})
    brief = {"template_id": "voice_responder_brief", "text": "Case 4821 ...", "language": "en"}
    asyncio.run(c.transfer({"transfer": "2001", "case_no": 4821, "brief": brief}))
    assert ops == [("bridge", "caller1"), ("ringback", "tone:ring;tonezone=in"), ("dial", '"Case 4821" <1930>'),
                   ("play", "resp1", "sound:brief-en"), ("stop ringback",), ("bridge", "resp1")]  # fmt: skip


def test_a_whisper_loop_is_cut_and_marked_unsure(monkeypatch):
    from backend.voice import stt

    loop = ", ".join(["\u0928\u0939\u0940\u0902"] * 30)  # "nahin, nahin, ..." from line noise
    model = FakeFaster({"hi": 0.9, "en": 0.1}, [{"text": loop, "no_speech_prob": 0.1, "avg_logprob": -0.2}])
    monkeypatch.setattr(stt, "_load_phone", lambda: ("faster", model))
    heard = stt.transcribe_phone([0.0] * 16000 * 3, "hi")
    assert heard.text.split() == ["\u0928\u0939\u0940\u0902"] * 2 and heard.confidence < 0.45  # read back first
    assert stt.collapse_loops("mere paise kat gaye") == ("mere paise kat gaye", False)


def test_the_hindi_voice_overrunning_a_short_line_is_made_again_or_cut(monkeypatch):
    import numpy as np

    from backend.voice import tts

    rate = 24000
    calls = []

    class Xtts:
        def tts(self, text, **kw):
            calls.append(kw)
            seconds = 8.0 if len(calls) == 1 else 0.6  # first try babbles on, the second is right
            return list(np.full(int(rate * seconds), 0.3, dtype=np.float32))

    piece = tts._xtts_piece(Xtts(), "\u091c\u0940\u0964", {"language": "hi"}, rate)
    assert len(piece) == int(rate * 0.6) and calls[1].get("temperature") == 0.3

    class Babbler:
        def tts(self, text, **kw):
            return list(np.full(rate * 8, 0.3, dtype=np.float32))

    cut = tts._xtts_piece(Babbler(), "\u091c\u0940\u0964", {"language": "hi"}, rate)
    assert len(cut) <= rate * tts.longest("\u091c\u0940\u0964") and abs(cut[-1]) < 0.01  # cut, faded out
    quiet = np.concatenate([np.zeros(rate), np.full(rate, 0.3), np.zeros(rate)]).astype(np.float32)
    assert len(tts.trim(quiet, rate)) < rate * 1.2  # silence trimmed off both ends
