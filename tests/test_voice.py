"""Step 5: voice calls through Asterisk (docs/PROJECT_PLAN.md §10.2).

The call flow is decided by the backend (POST /channels/voice/event); call control (backend/callcontrol)
only does telephony and audio. These tests cover the backend side of a voice report, press-0 transfer,
the spoken read-back, call control's helpers, and the Asterisk configuration files. The live path was
also run against a real Asterisk 20 (scripts/test_call.py and a WebRTC call from the browser phone).
"""

import asyncio
import hashlib
import hmac
import itertools
import json
import re
import uuid
from pathlib import Path

import pytest

from backend.config import settings

_numbers = itertools.count(40001)
ROOT = Path(__file__).resolve().parent.parent


def demo_number() -> str:
    return f"+9190000{next(_numbers):05d}"


class Phone:
    def __init__(self, client, language="en"):
        self.client, self.number, self.cid, self.language = client, demo_number(), f"v-{uuid.uuid4().hex[:8]}", language

    def send(self, event, **kw):
        body = {"event": event, "from": self.number, "call_id": self.cid, "language": self.language, **kw}
        r = self.client.post("/channels/voice/event", json=body)
        assert r.status_code == 200, r.text
        return r.json()


def text(out) -> str:
    return " ".join(s["text"] for s in out["say"])


# ------------------------------------------------------------------ the voice report (menu 1)
def test_keypad_1_still_runs_the_guided_report_by_voice_and_keypad(client, notify_outbox):
    """The keypad is a backup at any point: 1 = lost money, 1 / 2 = yes / no."""
    from backend.database.session import SessionLocal
    from backend.models import Incident

    phone = Phone(client)
    hello = phone.send("call_start")
    assert "what happened" in text(hello) and hello["expect"] == "speech"  # no menu: the caller just talks
    advice = phone.send("digits", digits="1")
    assert "call 1930 as soon as this call ends" in text(advice) and "say yes or no" in text(advice)
    assert advice["expect"] == "speech"  # consent by voice or keypad (D5)
    q1 = phone.send("digits", digits="1")
    assert text(q1).startswith("How much money was taken?") and q1["expect"] == "speech"
    q2 = phone.send("speech", text="bees hazar gaye das minute pehle")
    assert text(q2).startswith("Okay, I have noted: twenty thousand rupees, ")  # spoken ack, amount in words
    q3 = phone.send("digits", digits="412345678901")  # UTR typed on the keypad
    assert "4 1 2 3 4 5 6 7 8 9 0 1" in text(q3) and "Where did the money go?" in text(q3)
    back = phone.send("speech", text="fraud.er@ybl")
    assert text(back).startswith("Let me read it back: twenty thousand rupees")
    assert "f r a u d dot e r at y b l" in text(back) and back["expect"] == "speech"
    done = phone.send("digits", digits="1")
    assert re.search(r"registered as case \d+", text(done)) and done["hangup"] and done["case_no"]
    with SessionLocal() as db:
        inc = db.query(Incident).filter(Incident.phone == phone.number).one()
        assert inc.case_no == done["case_no"] and inc.amount == 20000 and inc.utr == "412345678901"
    assert any(n["template"] == "case_received" for n in notify_outbox)  # and the SMS goes out
    assert phone.send("hangup")["status"] == "processed"


def test_declining_consent_on_a_call_saves_nothing(client):
    from backend.database.session import SessionLocal
    from backend.models import Incident

    phone = Phone(client, "hi")
    phone.send("call_start")
    phone.send("digits", digits="1")
    no = phone.send("digits", digits="2")
    assert "कुछ भी सेव नहीं" in text(no) and no["hangup"]
    with SessionLocal() as db:
        assert db.query(Incident).filter(Incident.phone == phone.number).count() == 0


def test_star_skips_a_question_and_hash_ends_typed_digits(client):
    phone = Phone(client)
    phone.send("call_start")
    phone.send("digits", digits="1")
    phone.send("digits", digits="1")
    after_amount = phone.send("digits", digits="5000#")
    assert "five thousand rupees" in text(after_amount) and "When did it happen?" in text(after_amount)
    skipped = phone.send("digits", digits="*")
    assert "UTR" in text(skipped)  # the time was skipped, the next question follows


def test_a_report_started_by_sms_continues_on_the_call(client):
    phone = Phone(client)
    for t in ("FRAUD", "YES", "Rs 7000"):
        client.post("/channels/sms/inbound", json={"from": phone.number, "text": t})
    phone.send("call_start")
    cont = phone.send("digits", digits="1")
    assert text(cont).startswith("When did it happen?")  # carries on where the SMS left off


# ------------------------------------------------------------------ press 0
def test_press_0_transfers_to_the_responder_with_the_case_number(client, monkeypatch):
    monkeypatch.setattr(settings, "RESPONDER_EXTENSION", "2001")
    phone = Phone(client)
    for t in ("FRAUD", "YES", "Rs 5000 10 min ago UTR 412345678901 to a.b@ybl", "1"):
        client.post("/channels/sms/inbound", json={"from": phone.number, "text": t})
    phone.send("call_start")
    out = phone.send("digits", digits="0")
    assert out["transfer"] == "2001" and out["case_no"] and "Connecting you to a responder" in text(out)


def test_no_responder_free_means_a_call_back(client):
    from backend.database.session import SessionLocal
    from backend.models import Callback

    phone = Phone(client)
    phone.send("call_start")
    phone.send("digits", digits="0")
    failed = phone.send("transfer_failed")
    assert "No responder is free" in text(failed) and failed["hangup"]
    with SessionLocal() as db:
        assert db.query(Callback).filter(Callback.phone == phone.number).count() == 1


# ------------------------------------------------------------------ call control helpers
def test_extension_mapping_both_ways():
    from backend.callcontrol.app import extension_for
    from backend.services.followup_service import extension_phone

    assert extension_phone("ext:1003") == "+919000034567" and extension_for("+919000034567") == "1003"
    assert extension_for("+919820144120") is None  # real numbers need a SIP trunk (finals)


def test_call_events_are_signed(monkeypatch):
    from backend.callcontrol.api import Api

    api, sent = Api("http://backend.test", "s3cret"), {}

    async def fake_post(path, content=None, headers=None):
        sent.update(path=path, body=content, sig=headers["X-Rakshak-Signature"])

        class R:
            status_code = 200

            def json(self):
                return {"say": []}

        return R()

    monkeypatch.setattr(api.http, "post", fake_post)
    asyncio.run(api.event("digits", "ext:1001", "c1", digits="2"))
    assert sent["path"] == "/channels/voice/event"
    assert sent["sig"] == "sha256=" + hmac.new(b"s3cret", sent["body"], hashlib.sha256).hexdigest()
    assert json.loads(sent["body"])["digits"] == "2"


def test_fixed_lines_play_prompts_and_others_fall_back_without_tts(tmp_path, monkeypatch):
    from backend.callcontrol import media
    from backend.services.followup_service import voice_text

    voice = media.Voice(str(tmp_path))
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "voice_menu.wav").write_bytes(b"RIFF")
    menu = {"template_id": "voice_menu", "text": voice_text("voice_menu", "en")}
    assert asyncio.run(voice.media(menu, "en")) == "sound:rakshak/en/voice_menu"

    def no_tts(*a, **k):
        raise RuntimeError("no TTS here")

    monkeypatch.setattr(media, "synthesize_to", no_tts)
    case = {"template_id": "voice_case_registered", "text": voice_text("voice_case_registered", "en", case_no=4821)}
    assert asyncio.run(voice.media(case, "en")) == "sound:beep"  # never stalls the call

    monkeypatch.setattr(
        media, "synthesize_to", lambda text, lang, dest: dest.parent.mkdir(parents=True, exist_ok=True) or dest.write_bytes(b"x")
    )
    uri = asyncio.run(voice.media(case, "en"))
    assert uri.startswith("sound:rakshak/dyn/") and (tmp_path / "dyn" / (uri.rsplit("/", 1)[1] + ".wav")).exists()


def test_spoken_read_back_reads_digits_and_spells_upi_ids():
    from backend.services.dialog_service import summary

    known = {"amount": 20000, "utr": "412345678901", "scammer_upi": "fraud.er@ybl"}
    assert (
        summary(known, "en", spoken=True) == "twenty thousand rupees, UTR 4 1 2 3 4 5 6 7 8 9 0 1, to f r a u d dot e r at y b l"
    )
    assert summary(known, "hi", spoken=True).startswith("बीस हज़ार रुपये")


# ------------------------------------------------------------------ Asterisk configuration
@pytest.fixture
def rendered():
    """deploy/asterisk/conf as docker-entrypoint.sh renders it (only our variables substituted)."""
    env = {"ARI_USER": "rakshak", "ARI_PASSWORD": "a", "SIP_1001_PASSWORD": "b", "SIP_1002_PASSWORD": "c",
           "SIP_1003_PASSWORD": "d", "SIP_2001_PASSWORD": "e", "ASTERISK_EXTERNAL_IP": "192.168.1.20"}  # fmt: skip
    out = {}
    for f in (ROOT / "deploy" / "asterisk" / "conf").iterdir():
        body = f.read_text(encoding="utf-8")
        if f.suffix == ".tmpl":
            body = re.sub(r"\$\{(\w+)\}", lambda m: env.get(m.group(1), m.group(0)), body)
        out[f.name.removesuffix(".tmpl")] = body
    return out


def test_asterisk_config_has_the_endpoints_dialplan_and_ari(rendered):
    pjsip = rendered["pjsip.conf"]
    for ext in ("1001", "1002", "1003", "2001"):
        assert f"[{ext}](endpoint-common)" in pjsip
    assert "${" not in pjsip and "external_media_address=192.168.1.20" in pjsip
    assert "protocol=tcp" in pjsip and "protocol=wss" in pjsip  # D2: SIP over TCP; WebRTC for the browser
    assert "webrtc=yes" in pjsip and "context=rakshak-browser" in pjsip
    dialplan = rendered["extensions.conf"]
    assert "Stasis(golden-hour,inbound)" in dialplan and "golden-hour-fallback,s,1" in dialplan
    assert "#include golden-hour-fallback.conf" in dialplan
    browser = dialplan.split("[rakshak-browser]")[1].split("[")[0]
    assert "1930" in browser and "Dial(" not in browser  # the open browser phone cannot ring other phones
    assert "rtpstart=10000" in rendered["rtp.conf"] and "rtpend=10100" in rendered["rtp.conf"]
    assert "[rakshak]" in rendered["ari.conf"] and "password=a" in rendered["ari.conf"]
    assert "noload => chan_sip.so" in rendered["modules.conf"]


def test_every_fixed_prompt_exists_in_hindi_and_english():
    from scripts.generate_prompts import fixed_lines

    lines = fixed_lines()
    assert set(lines["hi"]) == set(lines["en"])
    assert {"voice_menu", "voice_service_busy", "voice_hello", "voice_one_moment", "voice_faq_money_back"} <= set(lines["en"])
    files = [ROOT / "backend/services/call_service.py", ROOT / "backend/services/followup_service.py",
             *(ROOT / "backend/callcontrol").glob("*.py")]  # fmt: skip
    code = "".join(p.read_text(encoding="utf-8") for p in files)
    spoken = set(re.findall(r'"(voice_[a-z_]+)"', code)) - {"voice_recording"}  # a request kind, not a line
    from backend.services.followup_service import _voice_lines

    assert spoken <= set(_voice_lines("en")) | {"voice_"}, spoken - set(_voice_lines("en"))  # no missing line


def test_prompt_list_is_skipped_where_there_is_no_docs_folder(tmp_path, monkeypatch):
    """Inside the callcontrol container there is no docs/ folder: recording must still go ahead."""
    from scripts import generate_prompts

    monkeypatch.setattr(generate_prompts, "ROOT", tmp_path)
    assert generate_prompts.write_list(generate_prompts.fixed_lines()) is None


# ------------------------------------------------------------------ Hindi voice (XTTS-v2)
def test_hindi_numbers_are_spoken_as_words_because_xtts_cannot_read_digits():
    import json

    from backend.voice.tts import speakable

    assert speakable("1930 पर कॉल करें", "hi") == "एक नौ तीन शून्य पर कॉल करें"  # a helpline: digit by digit
    assert speakable("1930X पर भेजें", "hi").startswith("एक नौ तीन शून्य एक्स")
    assert speakable("12 अंकों का", "hi") == "बारह अंकों का" and speakable("1 दबाइए", "hi") == "एक दबाइए"
    assert speakable("07:46 और ₹20,000", "hi") == "सात बजकर छियालीस मिनट और बीस हज़ार रुपये"
    assert speakable("call 1930", "en") == "call 1930"  # English (VITS) reads digits itself
    lines = json.loads((ROOT / "backend/i18n/voice/hi.json").read_text(encoding="utf-8"))
    lines.pop("_meta")
    assert not [k for k, v in lines.items() if re.search(r"\d", speakable(v, "hi"))]  # every Hindi line


def test_long_hindi_text_is_spoken_in_pieces_under_the_xtts_limit(monkeypatch):
    import io

    import soundfile as sf

    from backend.voice import tts

    spoken = []

    class FakeXtts:
        synthesizer = type("S", (), {"output_sample_rate": 1000})()

        def tts(self, text, **kw):
            assert len(text) <= tts.XTTS_CHUNK and kw["language"] == "hi" and not re.search(r"\d", text)
            spoken.append(text)
            return [0.1] * 100

    monkeypatch.setattr(tts, "_get", lambda language: (FakeXtts(), "tts_models/multilingual/multi-dataset/xtts_v2"))
    from backend.services.followup_service import voice_text

    wav = tts.synthesize(voice_text("voice_faq_what_1930", "hi"), "hi")
    assert len(spoken) == 2 and spoken[0].startswith("एक नौ तीन शून्य")
    assert len(sf.read(io.BytesIO(wav))[0]) == 2 * 100 + 150  # two pieces and a short pause between them


def test_hindi_voice_gets_no_latin_letters_and_english_sentences_are_spoken_in_english(monkeypatch):
    import json

    from backend.voice import hindi_text, tts

    # Every fixed Hindi line reaches the Hindi voice without English letters (XTTS garbled "OTP", "UPI" ...)
    lines = json.loads((ROOT / "backend/i18n/voice/hi.json").read_text(encoding="utf-8"))
    lines.pop("_meta")
    for key, text in lines.items():
        for lang, run in hindi_text.split_languages(text):
            assert lang == "en" or not re.search(r"[A-Za-z0-9@/_]", hindi_text.for_voice(run)), key
    assert hindi_text.for_voice("OTP या PIN कभी न बताएँ।") == "ओटीपी या पिन कभी न बताएँ।"
    assert hindi_text.for_voice("बैंक SBI है") == "बैंक एस बी आई है"
    assert hindi_text.for_voice("रमेश: ramesh@ybl, ₹5,000, ठीक?").startswith("रमेश: रमेश एट वाई बी एल, पाँच हज़ार रुपये,")
    assert hindi_text.for_voice("केस RG-2026-0012") == "केस आर जी दो शून्य दो छह शून्य शून्य एक दो"
    assert [hindi_text.phonetic(w) for w in ("ramesh", "priya", "sharma")] == ["रमेश", "प्रिया", "शर्मा"]

    spoken = []

    class FakeXtts:
        synthesizer = type("S", (), {"output_sample_rate": 1000})()

        def tts(self, text, **kw):
            spoken.append((kw["language"], text))
            return [0.1] * 100

    monkeypatch.setattr(tts, "_get", lambda language: (FakeXtts(), "tts_models/multilingual/multi-dataset/xtts_v2"))
    tts.synthesize(lines["voice_hello"], "hi")
    assert [lang for lang, _ in spoken] == ["hi", "en", "hi"]  # the English sentence in the greeting, in English
    assert spoken[1][1] == "For English, please speak in English."


def test_prompts_are_checked_by_whisper_and_babble_is_recorded_again_or_reported():
    from scripts import generate_prompts as gp

    assert gp.match("जी।", "जी", "hi") == 1.0
    assert gp.match("क्या आपके पास बैंक SMS वाला 12 अंकों का UTR नंबर है?",
                    "क्या आपके पास बैंक एसएमएस वाला बारह अंकों का यूटीआर नमबर है", "hi") > 0.85  # fmt: skip
    assert gp.match("एक सेकंड रुकिए।", "जानुनौनौनौनौनौनौ", "hi") < gp.PASS_SCORE  # the babble from a real call
    takes = iter([b"babble", b"babble", b"clear"])
    heard = {b"babble": "I can't say no on son", b"clear": "एक सेकंड रुकिए"}
    temps = []

    def synth(text, lang, temperature):
        temps.append(temperature)
        return next(takes)

    wav, score, said = gp.record("एक सेकंड रुकिए।", "hi", synth, 4, lambda wav, lang: heard[wav])
    assert wav == b"clear" and score >= gp.PASS_SCORE  # third try passed, no fourth
    assert temps == [None, 0.5, 0.35]  # the model's own setting first, then steadier
    wav, score, said = gp.record("जी।", "hi", lambda text, lang, t: b"babble", 2, lambda wav, lang: heard[wav])
    assert score < gp.PASS_SCORE and said == "I can't say no on son"  # reported for a person to check
    assert {"voice_hmm_1", "voice_one_moment"} <= gp.SAY_RIGHT_OR_NOTHING  # an ack that never passes is not kept


def test_a_babbling_ack_prompt_is_never_played(tmp_path):
    import wave

    from backend.callcontrol import media

    def write(key: str, seconds: float) -> None:
        (tmp_path / "hi").mkdir(exist_ok=True)
        with wave.open(str(tmp_path / "hi" / f"{key}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\0\0" * int(8000 * seconds))

    voice = media.Voice(str(tmp_path))
    write("voice_hmm_1", 0.6)
    write("voice_hmm_2", 7.0)  # "अच्छा।" as 7 s of babble
    assert voice.prompt_sounds_right("hi", "voice_hmm_1")
    assert not voice.prompt_sounds_right("hi", "voice_hmm_2")
    assert not voice.prompt_sounds_right("hi", "voice_hmm_3")  # not recorded


def test_hinglish_is_hindi_and_only_real_english_switches_a_call_to_english():
    from backend.voice import hindi_text, stt

    assert hindi_text.looks_hinglish("mere account se 5000 kat gaye")
    assert not hindi_text.looks_hinglish("my account was hacked yesterday")
    assert hindi_text.looks_english("I lost money from my account") and not hindi_text.looks_english("ramesh at ybl dot com")
    seg = [{"text": " mere account se paise kat gaye", "avg_logprob": -0.2, "no_speech_prob": 0.0}]
    assert stt._result(seg, "en", 0.9).language == "hi"  # Whisper said "English": it is Hinglish


def test_call_control_warms_up_the_speech_models(monkeypatch):
    from backend.callcontrol import app
    from backend.voice import stt, tts

    loaded = []
    monkeypatch.setattr(stt, "_load_phone", lambda: loaded.append("whisper") or ("faster", object()))
    monkeypatch.setattr(tts, "_get", lambda language: loaded.append(language))
    ready = app._warm_up_sync()
    assert [r.split()[0] for r in ready] == ["Speech-to-text", "Hindi", "English"] and "(faster)" in ready[0]
    assert loaded == ["whisper", "hi", "en"]

    def broken():
        raise RuntimeError("no model")

    monkeypatch.setattr(stt, "_load_phone", broken)
    assert [r.split()[0] for r in app._warm_up_sync()] == ["Hindi", "English"]  # one failure does not stop the rest


def test_voice_device_follows_the_setting_and_the_gpu(monkeypatch):
    import sys
    import types

    from backend.voice import tts

    fake = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: True))
    monkeypatch.setitem(sys.modules, "torch", fake)
    monkeypatch.setattr(settings, "TTS_DEVICE", "auto")
    assert tts.device() == "cuda"
    monkeypatch.setattr(settings, "TTS_DEVICE", "cpu")
    assert tts.device() == "cpu"
    fake.cuda.is_available = lambda: False  # CPU build of PyTorch, or no GPU access in Docker
    monkeypatch.setattr(settings, "TTS_DEVICE", "cuda")
    assert tts.device() == "cpu"


def test_slow_line_gets_one_moment_first_and_a_hang_up_is_not_an_error(monkeypatch):
    import httpx

    from backend.callcontrol import call as call_mod

    played = []

    class FakeAri:
        async def play(self, channel, media, pid):
            played.append(media)
            if media == "gone":
                raise httpx.HTTPStatusError("404", request=httpx.Request("POST", "http://x"),
                                            response=httpx.Response(404))  # fmt: skip

    class SlowVoice:
        def prompt_sounds_right(self, lang, key):
            return True

        async def media(self, line, lang):
            if line["template_id"] != "voice_one_moment":
                await asyncio.sleep(0.3)  # longer than the filler threshold below
            return "sound:" + line["template_id"]

    monkeypatch.setattr(call_mod, "FILLER_AFTER", 0.05)
    app = type("A", (), {"ari": FakeAri(), "api": None, "voice": SlowVoice()})()
    c = call_mod.Call(app, {"id": "ch1", "caller": {"number": "1001"}})
    c_pids = []
    real_play = c._play

    async def spy(pid, media):
        c_pids.append(pid)
        await real_play(pid, media)

    c._play = spy

    async def flow():
        line = {"template_id": "voice_ack", "text": "x"}
        ready, maker = c._make([line])
        task = asyncio.create_task(c._media(ready[0], line))
        while not played:
            await asyncio.sleep(0.01)
        assert played == ["sound:voice_one_moment"]  # the filler started while the line was being made
        c.deliver({"type": "PlaybackFinished", "playback": {"id": c_pids[-1]}})
        return await task

    assert asyncio.run(flow()) == "sound:voice_ack"
    with pytest.raises(call_mod.Hangup):
        asyncio.run(real_play("p1", "gone"))  # the caller hung up: a clean Hangup, not a crash
    assert c.ended
