"""Check the optional Groq setup (decision D13) from inside the backend or callcontrol container.

    docker compose exec backend python scripts/cloud_check.py

Checks the key, that GROQ_MODEL and GROQ_STT_MODEL are offered by Groq (models are retired over time),
and times one masked conversation reply. Prints what will be used for calls and SMS. Nothing personal is
sent: the test question is fixed text.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    import httpx

    from backend.ai import cloud_llm
    from backend.config import settings

    print(f"LLM_PROVIDER={settings.LLM_PROVIDER}  STT_PROVIDER={settings.STT_PROVIDER}")
    if not settings.GROQ_API_KEY:
        print("No GROQ_API_KEY in .env: everything runs on the local models (this is the default).")
        return 0 if settings.LLM_PROVIDER == "ollama" and settings.STT_PROVIDER == "local" else 1
    try:
        resp = httpx.get(f"{settings.GROQ_BASE_URL.rstrip('/')}/models", timeout=10,
                         headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"})  # fmt: skip
    except httpx.HTTPError as exc:
        print(f"FAIL cannot reach Groq ({type(exc).__name__}). Internet? Calls fall back to the local models.")
        return 1
    if resp.status_code in (401, 403):
        print("FAIL Groq refused the key (401/403): check GROQ_API_KEY in .env, then recreate the containers.")
        return 1
    if resp.status_code >= 400:
        print(f"FAIL Groq answered HTTP {resp.status_code}")
        return 1
    offered = {m.get("id") for m in resp.json().get("data", [])}
    ok = True
    for name, model in (("GROQ_MODEL", settings.GROQ_MODEL), ("GROQ_STT_MODEL", settings.GROQ_STT_MODEL)):
        if model in offered:
            print(f"PASS {name}={model} is offered")
        else:
            ok = False
            skip = ("guard", "orpheus", "tts", "playai")  # safety classifiers and voices: not chat models
            near = sorted(m for m in offered if m and ("whisper" in m) == ("whisper" in model)
                          and not any(word in m for word in skip))  # fmt: skip
            print(f"FAIL {name}={model} is not offered by Groq. Pick one of: {', '.join(near)}")
    start = time.monotonic()
    try:
        answer = cloud_llm.ConversationLLM()._groq(
            [{"role": "system", "content": "Answer in one short Hindi sentence."},
             {"role": "user", "content": "UPI fraud ho jaye to sabse pehle kya karein?"}], False, 0.2, 80,
        )  # fmt: skip
        print(f"PASS conversation reply in {time.monotonic() - start:.1f} s: {answer.strip()[:120]!r}")
        intent = cloud_llm.ConversationLLM()._groq(
            [{"role": "system", "content": 'Reply ONLY with JSON {"intent": "report_loss" or "other"}.'},
             {"role": "user", "content": "mere account se paise kat gaye"}], True, 0.0, 40,
        )  # fmt: skip
        print(f"PASS short JSON reply (as the call uses it): {intent.strip()[:80]}")
    except Exception as exc:
        ok = False
        print(f"FAIL conversation reply: {cloud_llm._safe(exc)[:200]}")
    if settings.STT_PROVIDER == "groq":
        print("Speech-to-text on calls: Groq (check it with scripts/voice_check.py in the callcontrol container).")
    print("ALL GROQ CHECKS PASSED" if ok else "Some checks failed: calls and SMS still work on the local models.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
