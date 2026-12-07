"""Optional Groq for the conversation and call speech-to-text (decision D13): off by default, personal
identifiers masked before text leaves, local models as the fallback, the key never logged."""

import json

import httpx
import pytest

from backend.ai import cloud_llm
from backend.config import settings

KEY = "gsk_test_secret_key_0123456789"


class FakeOllama:
    def __init__(self):
        self.calls = []

    def chat(self, messages, **kw):
        self.calls.append(messages)
        return '{"intent": "status"}' if kw.get("json_mode") else "local answer"


@pytest.fixture
def groq(monkeypatch):
    """A fake Groq server; `state` controls its answers and records the requests."""
    state = {"status": 200, "requests": [], "chat": "cloud answer", "stt": {"language": "hindi", "segments": [
        {"text": " mere paise kat gaye", "avg_logprob": -0.2, "no_speech_prob": 0.01}]}}  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"error": {"message": "rate limit reached"}})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": state["chat"]}}]})
        return httpx.Response(200, json=state["stt"])

    client = httpx.Client(base_url="https://groq.test/openai/v1", transport=httpx.MockTransport(handler))
    monkeypatch.setattr(cloud_llm, "_http", client)
    monkeypatch.setattr(cloud_llm, "_down_until", {})
    monkeypatch.setattr(settings, "GROQ_API_KEY", KEY)
    monkeypatch.setattr(settings, "LLM_ENABLED", True)
    local = FakeOllama()
    monkeypatch.setattr("backend.ai.ollama_client.get_ollama", lambda: local)
    state["local"] = local
    return state


def test_identifiers_are_masked_but_the_meaning_stays():
    text = "mere 20,000 kat gaye, UTR 412345678901, paise fraud.er@ybl ko, call aaya 9876543210 se, mail a.b@gmail.com"
    masked = cloud_llm.mask(text)
    for secret in ("412345678901", "fraud.er@ybl", "9876543210", "a.b@gmail.com"):
        assert secret not in masked
    assert "20,000" in masked and "kat gaye" in masked and "[upi-id]" in masked and "[phone]" in masked


def test_off_by_default_nothing_goes_to_groq(groq, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "ollama")
    assert cloud_llm.conversation_llm().chat([{"role": "user", "content": "hi"}]) == "local answer"
    assert groq["requests"] == []


def test_groq_answers_with_masked_text(groq, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    out = cloud_llm.conversation_llm().chat([{"role": "user", "content": "UTR 412345678901 ka kya karun?"}])
    assert out == "cloud answer" and groq["local"].calls == []
    sent = json.loads(groq["requests"][0].content)
    assert "412345678901" not in json.dumps(sent) and sent["model"] == settings.GROQ_MODEL
    assert groq["requests"][0].headers["authorization"] == f"Bearer {KEY}"
    groq["chat"] = 'Sure: {"intent": "check_message", "topic": null}'
    assert cloud_llm.conversation_llm().chat_json([{"role": "user", "content": "x"}])["intent"] == "check_message"


def test_a_groq_failure_falls_back_to_ollama_and_pauses_the_cloud(groq, monkeypatch, caplog):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    groq["status"] = 429  # rate limit
    assert cloud_llm.conversation_llm().chat([{"role": "user", "content": "hi"}]) == "local answer"
    assert len(groq["requests"]) == 1 and KEY not in caplog.text
    groq["status"] = 200
    assert cloud_llm.conversation_llm().chat([{"role": "user", "content": "hi"}]) == "local answer"
    assert len(groq["requests"]) == 1  # cooling down: straight to the local model


def test_no_key_means_local(groq, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    assert cloud_llm.conversation_llm().chat([{"role": "user", "content": "hi"}]) == "local answer"
    assert groq["requests"] == []


def test_call_speech_to_text_by_groq_with_local_fallback(groq, monkeypatch):
    from types import SimpleNamespace

    from backend.voice import stt

    monkeypatch.setattr(settings, "STT_PROVIDER", "groq")
    heard = stt.transcribe_phone([0.0] * 16000 * 2, None)
    assert heard.text == "mere paise kat gaye" and heard.language == "hi" and heard.confidence > 0.8
    form = groq["requests"][0].content
    assert b"whisper-large-v3" in form and b'name="language"' not in form  # first answer: language detected
    groq["stt"] = {"language": "punjabi", "segments": [{"text": " ok", "avg_logprob": -0.2, "no_speech_prob": 0.0}]}
    assert stt.transcribe_phone([0.0] * 16000 * 2, None).language == "hi"  # neither: Hindi, asked again
    assert b'name="language"' in groq["requests"][-1].content

    class Local:
        device = SimpleNamespace(type="cpu")

    monkeypatch.setattr(stt, "_load_phone", lambda: ("faster", Local()))
    monkeypatch.setattr(stt, "_segments", lambda e, m, s, lang: [{"text": "local words", "avg_logprob": -0.3}])
    groq["status"] = 503
    assert stt.transcribe_phone([0.0] * 16000, "hi").text == "local words"  # Groq down: local Whisper


def test_thinking_models_get_low_effort_and_room_to_answer(groq, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-120b")
    cloud_llm.conversation_llm().chat([{"role": "user", "content": "hi"}], max_tokens=40)
    sent = json.loads(groq["requests"][-1].content)
    assert sent["reasoning_effort"] == "low" and sent["max_tokens"] == 40 + settings.GROQ_REASONING_TOKENS
    groq["chat"] = ""  # all the budget went on thinking: the local model answers instead
    assert cloud_llm.conversation_llm().chat([{"role": "user", "content": "hi"}]) == "local answer"


def test_a_model_without_effort_setting_is_asked_again_without_it(groq, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_MODEL", "qwen/qwen3-32b")
    monkeypatch.setattr(cloud_llm, "_no_effort", {})
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        if "reasoning_effort" in body:
            return httpx.Response(400, json={"error": {"message": "reasoning_effort is not supported"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(cloud_llm, "_http", httpx.Client(base_url="https://g.test", transport=httpx.MockTransport(handler)))
    assert cloud_llm.conversation_llm().chat([{"role": "user", "content": "hi"}]) == "ok"
    assert "reasoning_effort" in seen[0] and "reasoning_effort" not in seen[1]


def test_hindi_detected_as_urdu_is_transcribed_again_in_hindi_script(groq, monkeypatch):
    from backend.voice import stt

    monkeypatch.setattr(settings, "STT_PROVIDER", "groq")
    replies = [{"language": "urdu", "segments": [{"text": " میرے کھاتے سے پیسے کٹ گئے", "avg_logprob": -0.2, "no_speech_prob": 0}]},
               {"language": "hindi", "segments": [{"text": " मेरे खाते से पैसे कट गए", "avg_logprob": -0.2, "no_speech_prob": 0}]}]  # fmt: skip

    def handler(request):
        groq["requests"].append(request)
        return httpx.Response(200, json=replies[min(len(groq["requests"]) - 1, 1)])

    monkeypatch.setattr(cloud_llm, "_http", httpx.Client(base_url="https://g.test", transport=httpx.MockTransport(handler)))
    heard = stt.transcribe_phone([0.0] * 16000 * 3, None)
    assert heard.text == "मेरे खाते से पैसे कट गए" and heard.language == "hi"
    assert b'name="language"' in groq["requests"][1].content  # asked again as Hindi
    groq["requests"].clear()
    stt.transcribe_phone([0.0] * 16000, "hi")  # a short "haan": no hint (Whisper would copy it)
    assert b'name="prompt"' not in groq["requests"][0].content
