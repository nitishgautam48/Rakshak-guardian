"""How well is the caller / SMS sender understood? Accuracy of each layer on the evaluation sentences.

    docker compose exec backend python scripts/eval_understanding.py [--misses]

Runs backend/data/understanding_eval.json (Hindi, Hinglish, English; not the matching examples) through:
  1. rules only (no model needed);
  2. rules + meaning matching (BGE-M3 in Ollama: `ollama pull bge-m3`), when available;
  3. rules + meaning matching + the LLM (local or Groq), when available;
and the scam-type tags (keywords, then keywords + meaning matching). --misses lists every wrong answer, to
add as examples or rules. MEANING_MATCH_MIN in .env moves the matching threshold.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DATA = Path(__file__).resolve().parent.parent / "backend" / "data" / "understanding_eval.json"


def wait_for_matching(seconds: float = 120) -> bool:
    from backend.services import meaning

    if not meaning.settings.MEANING_MATCH_ENABLED:
        return False
    meaning.warm_up()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if all(index.vectors is not None for index in meaning._indexes.values()):
            return True
        if any(index.failed_at for index in meaning._indexes.values()):
            return False
        time.sleep(0.5)
    return False


def main() -> int:
    from backend.config import settings
    from backend.services import scam_types, understand

    show = "--misses" in sys.argv
    rows = json.loads(DATA.read_text(encoding="utf-8"))["rows"]
    matching = wait_for_matching()
    print(f"{len(rows)} sentences. Meaning matching: {'on (' + settings.INTENT_EMBED_MODEL + ')' if matching else 'not available'}; "
          f"LLM: {'on (' + settings.LLM_PROVIDER + ')' if settings.LLM_ENABLED else 'off'}")  # fmt: skip

    def ok(m, row) -> bool:
        return m.intent == row["intent"] and (row["topic"] is None or m.topic == row["topic"])

    layers = {"rules": lambda t: understand.rules(t)}
    if matching:
        layers["rules + matching"] = lambda t: (
            understand.rules(t) if understand.rules(t).intent != "unknown" else (understand.by_examples(t) or understand.rules(t))
        )
    if settings.LLM_ENABLED:
        layers["rules + matching + LLM"] = lambda t: understand.understand(t)
    for name, run in layers.items():
        start, misses = time.monotonic(), []
        for row in rows:
            got = run(row["text"])
            if not ok(got, row):
                misses.append((row, got))
        took = (time.monotonic() - start) / len(rows)
        print(f"  {name:24} {len(rows) - len(misses):3}/{len(rows)} right ({100 * (1 - len(misses) / len(rows)):.0f}%), "
              f"{took * 1000:.0f} ms a sentence")  # fmt: skip
        if show:
            for row, got in misses:
                print(f"      want {row['intent']}/{row['topic']}, got {got.intent}/{got.topic} ({got.source}): {row['text']}")
    tagged = [r for r in rows if r["scam_type"]]
    for use_match in (False, True) if matching else (False,):
        misses = []
        for row in tagged:
            tag = scam_types.classify([row["text"]], use_match=use_match)
            if (tag.scam_type if tag else None) != row["scam_type"]:
                misses.append((row, tag))
        name = "scam type: keywords" + (" + matching" if use_match else "")
        print(f"  {name:24} {len(tagged) - len(misses):3}/{len(tagged)} right")
        if show:
            for row, tag in misses:
                print(f"      want {row['scam_type']}, got {tag.scam_type if tag else None}: {row['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
