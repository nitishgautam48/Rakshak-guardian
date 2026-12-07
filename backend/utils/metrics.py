"""Prometheus metrics. Works with several uvicorn workers via PROMETHEUS_MULTIPROC_DIR (set in start.sh)."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
    multiprocess,
)

HTTP_REQUESTS = Counter("rakshak_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "rakshak_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120),
)
ANALYSES = Counter("rakshak_analyses_total", "Scam analyses performed", ["source_type", "risk_level", "llm_used"])
LLM_CALLS = Counter("rakshak_llm_requests_total", "Ollama requests", ["model", "kind", "outcome"])
LLM_LATENCY = Histogram(
    "rakshak_llm_request_duration_seconds",
    "Ollama request latency",
    ["model", "kind"],
    buckets=(0.1, 0.5, 1, 2, 5, 10, 20, 40, 80, 160, 300),
)
RAG_RETRIEVALS = Counter("rakshak_rag_retrievals_total", "RAG retrievals", ["outcome"])  # hit | empty | error
EMAILS = Counter("rakshak_emails_total", "Transactional emails", ["template", "outcome"])
SMS_MESSAGES = Counter("rakshak_sms_total", "SMS messages", ["provider", "purpose", "outcome"])
AUTH_EVENTS = Counter("rakshak_auth_events_total", "Authentication events", ["event"])
MOCK_FILINGS = Counter("rakshak_mock_filings_total", "Mock NCRP / bank / Chakshu calls", ["service", "outcome"])
INCIDENT_TRANSITIONS = Counter("rakshak_incident_transitions_total", "Golden-hour case status changes", ["to_status"])
GUARDRAIL_BLOCKS = Counter("rakshak_guardrail_blocks_total", "Advice requests / outputs blocked", ["stage"])


@contextmanager
def track_llm(model: str, kind: str) -> Iterator[None]:
    start = time.perf_counter()
    try:
        yield
    except Exception:
        LLM_CALLS.labels(model, kind, "error").inc()
        raise
    else:
        LLM_CALLS.labels(model, kind, "ok").inc()
    finally:
        LLM_LATENCY.labels(model, kind).observe(time.perf_counter() - start)


def render_latest() -> tuple[bytes, str]:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry) + dependency_metrics(), CONTENT_TYPE_LATEST
    return generate_latest(REGISTRY) + dependency_metrics(), CONTENT_TYPE_LATEST


_DEPS: dict = {"at": 0.0, "text": b""}


def dependency_metrics(max_age: float = 15.0) -> bytes:
    """Is each dependency up right now (checked at most every 15 s), plus failure-path backlogs, so
    Prometheus can alert on "Ollama down" even when nobody is sending messages (deploy/prometheus/alerts.yml).
    Written as text, not Gauges, so it works the same with several uvicorn workers."""
    if time.monotonic() - _DEPS["at"] < max_age and _DEPS["text"]:
        return _DEPS["text"]
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    from sqlalchemy import func, select, text

    from backend.ai.ollama_client import get_ollama
    from backend.config import settings
    from backend.database.session import SessionLocal
    from backend.models import Callback
    from backend.utils.cache import redis_ping

    up = {"ollama": False, "redis": False, "database": False}
    overdue = 0
    try:
        up["ollama"] = bool(get_ollama().ping())
    except Exception:  # noqa: S110 - down is the answer
        pass
    up["redis"] = redis_ping()
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            up["database"] = True
            late = datetime.now(UTC) - timedelta(minutes=5)
            overdue = db.scalar(select(func.count()).where(Callback.status == "scheduled", Callback.due_at < late)) or 0
    except Exception:  # noqa: S110
        pass
    spool = Path(settings.VOICE_SPOOL_DIR)
    pending = len([*spool.glob("*.call"), *spool.glob("*.json")]) if spool.is_dir() else 0
    lines = ["# HELP rakshak_dependency_up 1 if the dependency answered the last check", "# TYPE rakshak_dependency_up gauge"]
    lines += [f'rakshak_dependency_up{{dependency="{k}"}} {int(v)}' for k, v in up.items()]
    lines += ["# HELP rakshak_callbacks_overdue Call-backs due more than 5 minutes ago and not made",
              "# TYPE rakshak_callbacks_overdue gauge", f"rakshak_callbacks_overdue {overdue}",
              "# HELP rakshak_voice_spool_pending Calls recorded while the backend was down, not yet processed",
              "# TYPE rakshak_voice_spool_pending gauge", f"rakshak_voice_spool_pending {pending}"]  # fmt: skip
    _DEPS.update(at=time.monotonic(), text=("\n".join(lines) + "\n").encode())
    return _DEPS["text"]
