"""Meaning matching: what did the person mean, when no rule caught it?

A sentence is compared with the example sentences in backend/data/understanding.json (Hindi, Hinglish and
English) using a multilingual embedding model run by the local Ollama (open source, offline; default
BGE-M3, INTENT_EMBED_MODEL). The closest examples decide - but only when they are clearly close
(MEANING_MATCH_MIN) and clearly closer than any other label (MEANING_MATCH_MARGIN); otherwise the LLM
decides (understand.py), or nobody does. Like the LLM, this only ever picks one of the fixed labels.

The examples are turned into vectors once per process, in the background, so the first message is
not slowed down; until then (or if the model is not pulled) this layer is simply skipped.
"""

from __future__ import annotations

import json
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.config import settings
from backend.utils.logging import get_logger

log = get_logger(__name__)

DATA = Path(__file__).resolve().parent.parent / "data" / "understanding.json"


@lru_cache(maxsize=1)
def examples() -> dict[str, Any]:
    return json.loads(DATA.read_text(encoding="utf-8"))


class _Index:
    """Example vectors for one kind ("intents" or "scam_types")."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.labels: list[str] = []
        self.vectors = None  # numpy array, rows normalised
        self.failed_at = 0.0
        self.loading = False
        self.lock = threading.Lock()

    def texts(self) -> tuple[list[str], list[str]]:
        data = examples()[self.kind]
        labels, texts = [], []
        for label, value in data.items():
            items = value["examples"] if isinstance(value, dict) else value
            labels += [label] * len(items)
            texts += items
        return labels, texts

    def ready(self) -> bool:
        if self.vectors is not None:
            return True
        with self.lock:
            retry = time.monotonic() - self.failed_at > 60
            if not self.loading and retry:
                self.loading = True
                threading.Thread(target=self._build, name=f"meaning-{self.kind}", daemon=True).start()
        return False

    def _build(self) -> None:
        try:
            labels, texts = self.texts()
            vectors = []
            for i in range(0, len(texts), 32):
                vectors += _embed(texts[i : i + 32], timeout=120)
            self.labels, self.vectors = labels, _normalised(vectors)
            log.info("meaning matching ready: %d %s examples (%s)", len(labels), self.kind, settings.INTENT_EMBED_MODEL)
        except Exception as exc:
            self.failed_at = time.monotonic()
            log.info("meaning matching unavailable for now (%s); rules and the LLM decide", exc)
        finally:
            self.loading = False


def _embed(texts: list[str], timeout: float) -> list[list[float]]:
    from backend.ai.ollama_client import get_ollama

    return get_ollama().embed(texts, model=settings.INTENT_EMBED_MODEL, timeout=timeout)


def _normalised(vectors):
    import numpy as np

    m = np.asarray(vectors, dtype=np.float32)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)


_indexes = {"intents": _Index("intents"), "scam_types": _Index("scam_types")}


def scores(text: str, kind: str = "intents") -> dict[str, float] | None:
    """Best similarity per label (0..1), or None when the layer is off, not ready or too slow."""

    from backend.ai.ollama_client import _remaining

    if not settings.MEANING_MATCH_ENABLED or not (text or "").strip():
        return None
    index = _indexes[kind]
    if not index.ready():
        return None
    left = _remaining()
    timeout = min(settings.MEANING_MATCH_TIMEOUT_SECONDS, left) if left is not None else settings.MEANING_MATCH_TIMEOUT_SECONDS
    if timeout <= 0.05:
        return None
    try:
        query = _normalised(_embed([text[:500]], timeout=timeout))[0]
    except Exception as exc:
        log.info("meaning matching skipped: %s", exc)
        return None
    sims = index.vectors @ query
    best: dict[str, float] = {}
    for label, sim in zip(index.labels, sims.tolist(), strict=True):
        best[label] = max(best.get(label, -1.0), float(sim))
    return dict(sorted(best.items(), key=lambda kv: -kv[1]))


def match(text: str, kind: str = "intents") -> tuple[str, float] | None:
    """(label, similarity) when one label is clearly the closest, else None."""
    found = scores(text, kind)
    if not found:
        return None
    (label, top), *rest = found.items()
    second = rest[0][1] if rest else 0.0
    if top >= settings.MEANING_MATCH_MIN and top - second >= settings.MEANING_MATCH_MARGIN:
        return label, top
    return None


def warm_up() -> None:
    """Start building the example vectors (call at start-up; returns at once)."""
    if settings.MEANING_MATCH_ENABLED:
        for index in _indexes.values():
            index.ready()
