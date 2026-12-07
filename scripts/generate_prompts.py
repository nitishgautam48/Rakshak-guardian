"""Record the fixed Hindi / English call prompts once (docs/PROJECT_PLAN.md §10.2, decision D10).

    docker compose --profile voice run --rm callcontrol python scripts/generate_prompts.py [--engine xtts|parler] [--force]
    python scripts/generate_prompts.py --list            # only write docs/VOICE_PROMPTS.md for review

Every line in backend/i18n/voice/{hi,en}.json without a value in it (menu, advice, questions, the busy
message ...) becomes <VOICE_MEDIA_DIR>/<hi|en>/<key>.wav, 8 kHz mono for Asterisk. Lines with values
(amounts, case numbers, read-backs) are spoken live by call control. Engines:
- xtts (default): the Coqui voices already used by the app (VITS for English, XTTS-v2 for Hindi; the
  XTTS-v2 weights are non-commercial - replace before any paid deployment);
- parler: AI4Bharat Indic Parler-TTS, more natural Hindi. Decision D10: confirm its licence first and
  record it in the README; needs `pip install parler-tts` (not in the image).
docs/VOICE_PROMPTS.md lists every prompt with its text so a person can review the wording.

Every recording is checked by ear, by Whisper: it is played back through the same phone-quality path and
transcribed, and must say its words (PASS_SCORE). XTTS-v2 sometimes babbles on a line (a real call had
"जी।" and "एक सेकंड रुकिए।" as 3-10 s of nonsense), so a Hindi line gets up to --tries attempts and the best
one is kept; lines that never pass are listed at the end to be checked by a person. --no-verify skips it.
"""

from __future__ import annotations

import argparse
import difflib
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

VOICE_DIR = ROOT / "backend" / "i18n" / "voice"
PARLER_VOICE = {
    "hi": "Divya speaks in a calm, clear and slow voice with a close recording and no background noise.",
    "en": "Mary speaks in a calm, clear and slow Indian English voice with a close recording and no background noise.",
}


def fixed_lines() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for lang in ("hi", "en"):
        data = json.loads((VOICE_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        data.pop("_meta", None)
        out[lang] = {k: v for k, v in sorted(data.items()) if "{" not in v}
    return out


def write_list(lines: dict[str, dict[str, str]]) -> Path | None:
    """docs/VOICE_PROMPTS.md for review. Skipped inside the container, which has no docs/ folder."""
    path = ROOT / "docs" / "VOICE_PROMPTS.md"
    if not path.parent.is_dir():
        return None
    rows = ["# Call prompts (recorded once by scripts/generate_prompts.py)", "",
            "Review the wording here; edit backend/i18n/voice/{hi,en}.json and run the script again. Lines with",
            "values (amounts, case numbers, read-backs) are not listed: call control speaks them live.", "",
            "| Key | Hindi | English |", "|---|---|---|"]  # fmt: skip
    for key in lines["en"]:
        rows.append(f"| `{key}` | {lines['hi'].get(key, '')} | {lines['en'][key]} |")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def parler_synth():
    import numpy as np
    import soundfile as sf
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer

    name = "ai4bharat/indic-parler-tts"
    model = ParlerTTSForConditionalGeneration.from_pretrained(name)
    tok, desc_tok = AutoTokenizer.from_pretrained(name), AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)

    def synth(text: str, lang: str) -> bytes:
        with torch.no_grad():
            audio = model.generate(
                input_ids=desc_tok(PARLER_VOICE[lang], return_tensors="pt").input_ids,
                prompt_input_ids=tok(text, return_tensors="pt").input_ids,
            )
        buf = io.BytesIO()
        sf.write(buf, np.asarray(audio.cpu().numpy().squeeze(), dtype=np.float32), model.config.sampling_rate, format="WAV")
        return buf.getvalue()

    return synth


PASS_SCORE = 0.65  # how close what Whisper heard must be to the line (0..1, characters compared)


def _norm(text: str, lang: str) -> str:
    """Comparable form: Hindi with digits and Latin letters in Devanagari, no nukta / chandrabindu, no
    spaces or punctuation (Whisper spells some words differently: "बताईए" / "बताइए")."""
    if lang == "hi":
        from backend.voice import hindi_text

        text = hindi_text.for_voice(text)
    text = text.lower().replace("़", "").replace("ँ", "ं")
    return re.sub(r"[\s।॥.,!?;:'\"()\-–—…]", "", text)


def match(expected: str, heard: str, lang: str) -> float:
    """0..1: how much of the line Whisper heard back."""
    a, b = _norm(expected, lang), _norm(heard, lang)
    if not a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def heard_back(wav: bytes, lang: str) -> str:
    """What a caller would hear: the recording at 8 kHz, as Asterisk plays it, transcribed by Whisper."""
    from backend.callcontrol.media import to_asterisk_wav
    from backend.voice import stt

    with tempfile.TemporaryDirectory() as folder:
        dest = Path(folder) / "prompt.wav"
        to_asterisk_wav(wav, dest)
        samples, _ = stt.phone_audio(dest.read_bytes())
    return stt.transcribe_phone(samples, lang).text


# XTTS sampling for each try: the model's own setting first, then steadier (less random) ones.
TEMPERATURES = (None, 0.5, 0.35, 0.2, 0.5, 0.35, 0.2, 0.1)

# Short lines played between turns: better silent than wrong, so they are kept only if Whisper heard them right.
SAY_RIGHT_OR_NOTHING = {"voice_hmm_1", "voice_hmm_2", "voice_hmm_3", "voice_one_moment"}


def record(text: str, lang: str, synth, tries: int, verify) -> tuple[bytes, float, str]:
    """The best of up to `tries` recordings: (wav, score, what was heard). Stops at the first that passes.
    `synth(text, lang, temperature)`; later tries are steadier (TEMPERATURES)."""
    best: tuple[bytes, float, str] | None = None
    for attempt in range(max(tries, 1)):
        wav = synth(text, lang, TEMPERATURES[attempt % len(TEMPERATURES)])
        if verify is None:
            return wav, 1.0, ""
        heard = verify(wav, lang)
        score = match(text, heard, lang)
        if best is None or score > best[1]:
            best = (wav, score, heard)
        if score >= PASS_SCORE:
            break
    return best


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", choices=("xtts", "parler"), default="xtts")
    parser.add_argument("--force", action="store_true", help="record again even if the file exists")
    parser.add_argument("--list", action="store_true", help="only write docs/VOICE_PROMPTS.md")
    parser.add_argument("--short", type=int, metavar="N", help="only lines of at most N characters (with --force: "
                        "record them again, e.g. --short 30 --force after the XTTS overrun fix)")  # fmt: skip
    parser.add_argument("--language", choices=("hi", "en"), help="only this language (e.g. --language hi --force "
                        "after a change to how Hindi lines are spoken)")  # fmt: skip
    parser.add_argument("--keys", help="only these prompts, comma-separated (e.g. voice_hmm_1,voice_one_moment)")
    parser.add_argument("--tries", type=int, default=8, help="attempts per Hindi line until Whisper hears it right")
    parser.add_argument("--no-verify", action="store_true", help="do not check the recordings with Whisper")
    args = parser.parse_args()
    lines = fixed_lines()
    listed = write_list(lines)
    print("prompt list:", listed or "skipped (no docs/ folder here; run with --list on the host to update it)")
    if args.list:
        return 0

    from backend.callcontrol.media import to_asterisk_wav
    from backend.config import settings

    if args.engine == "parler":
        parler = parler_synth()

        def synth(text: str, lang: str, temperature: float | None = None) -> bytes:
            return parler(text, lang)
    else:
        from backend.voice import tts

        def synth(text: str, lang: str, temperature: float | None = None) -> bytes:
            return tts.synthesize(text, lang, temperature=temperature)

    out_dir = Path(settings.VOICE_MEDIA_DIR)
    keys = set(filter(None, (args.keys or "").split(",")))
    verify = None if args.no_verify else heard_back
    made = failed = 0
    doubtful: list[str] = []
    for lang, items in lines.items():
        if args.language and lang != args.language:
            continue
        for key, text in items.items():
            if (args.short and len(text) > args.short) or (keys and key not in keys):
                continue
            dest = out_dir / lang / f"{key}.wav"
            if dest.exists() and not args.force:
                continue
            tries = args.tries if lang == "hi" and args.engine == "xtts" else 1  # VITS says a line the same way each time
            try:
                try:
                    wav, score, heard = record(text, lang, synth, tries, verify)
                except Exception as exc:
                    if verify is None or type(exc).__name__ != "STTUnavailable":
                        raise
                    print(f"  (no speech-to-text here, recordings not checked: {exc})", file=sys.stderr)
                    verify = None
                    wav, score, heard = record(text, lang, synth, tries, verify)
                if score < PASS_SCORE and key in SAY_RIGHT_OR_NOTHING:
                    dest.unlink(missing_ok=True)  # call control then says nothing here, rather than babble
                    print(f"  {lang}/{key}.wav  not kept, heard {score:.0%}: {heard!r} (the call stays silent there)")
                    doubtful.append(f"{lang}/{key}: wanted {text!r}, heard {heard!r} - not kept")
                    continue
                to_asterisk_wav(wav, dest)
                made += 1
                note = "" if verify is None else f"  heard {score:.0%}" + ("" if score >= PASS_SCORE else f": {heard!r}")
                print(f"  {lang}/{key}.wav{note}")
                if score < PASS_SCORE:
                    doubtful.append(f"{lang}/{key}: wanted {text!r}, heard {heard!r}")
            except Exception as exc:
                failed += 1
                print(f"  FAILED {lang}/{key}: {exc}", file=sys.stderr)
    print(f"done: {made} recorded, {failed} failed, in {out_dir}")
    if doubtful:
        print(f"\n{len(doubtful)} recording(s) Whisper did not hear right after {args.tries} tries - listen to them, "
              "and run again with --force --keys <key> to record them again:")  # fmt: skip
        for item in doubtful:
            print("  " + item)
    return 1 if failed or doubtful else 0


if __name__ == "__main__":
    sys.exit(main())
