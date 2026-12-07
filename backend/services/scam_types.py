"""Scam-type tags for cases: job / task, digital arrest, QR code, fake customer care ...

Every case gets a label from what the victim said or forwarded (SMS, call or web): keywords first, then
meaning matching against example sentences (backend/data/understanding.json, an open embedding model).
The label helps the responder ("what to ask" for that kind of scam) and the counts per type show which
scams are going round. It is a label only: it never changes the priority, never files and never closes a
case, and a responder can correct it (PATCH /incidents/{id} {"scam_type": ...}).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from backend.services import meaning
from backend.services.understand import norm


@dataclass(frozen=True)
class Tag:
    scam_type: str
    cue: str  # the words that decided it (shown to the responder as the source)
    source: str  # rules | match


def _data() -> dict:
    return meaning.examples()["scam_types"]


@lru_cache(maxsize=1)
def _keywords() -> list[tuple[str, re.Pattern[str]]]:
    """(type, pattern) in the file's order: on a tie the more specific type, listed first, wins."""
    out = []
    for kind, entry in _data().items():
        for word in entry.get("keywords", []):
            w = norm(word)
            pattern = re.escape(w) if not w.isascii() else rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])"
            out.append((kind, re.compile(pattern)))
    return out


def classify(texts: list[str], use_match: bool = True) -> Tag | None:
    """The best-fitting scam type for what the victim said or forwarded, or None if nothing fits."""
    text = norm(" ".join(t for t in texts if t))
    if not text:
        return None
    hits: dict[str, list[str]] = {}
    for kind, rx in _keywords():
        m = rx.search(text)
        if m and m.group(0) not in hits.get(kind, []):
            hits.setdefault(kind, []).append(m.group(0))
    if hits:
        order = list(_data())
        best = max(hits, key=lambda k: (len(hits[k]), -order.index(k)))
        return Tag(best, ", ".join(hits[best][:3]), "rules")
    if use_match:
        found = meaning.match(text[-500:], "scam_types")
        if found is not None and found[0] != "other":
            return Tag(found[0], f"similar to known {found[0].replace('_', ' ')} reports ({found[1]:.2f})", "match")
    return None


def label(scam_type: str | None, language: str = "en") -> str | None:
    entry = _data().get(scam_type or "")
    if not entry:
        return None
    return entry["label"].get(language) or entry["label"]["en"]


def ask(scam_type: str | None) -> str | None:
    """What a responder should ask about this kind of scam."""
    entry = _data().get(scam_type or "")
    return entry.get("ask") if entry else None
