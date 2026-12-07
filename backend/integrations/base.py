"""Shared behaviour of the mock services: random latency, a configurable failure rate, retries."""

from __future__ import annotations

import random
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from backend.config import settings
from backend.utils.logging import get_logger

log = get_logger(__name__)
_rng = random.Random()


class MockUnavailable(Exception):
    """The mock service simulated an outage (HTTP 503). Safe to retry."""


class MockRejected(Exception):
    """The mock service refused the request as invalid (HTTP 422). Retrying will not help."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def simulate(service: str) -> None:
    """Wait a random time, then fail with probability MOCK_FAILURE_RATE."""
    lo, hi = settings.MOCK_LATENCY_MS_MIN, max(settings.MOCK_LATENCY_MS_MIN, settings.MOCK_LATENCY_MS_MAX)
    if hi > 0:
        time.sleep(_rng.uniform(lo, hi) / 1000)
    if should_fail(service):
        raise MockUnavailable(f"mock {service} is temporarily unavailable")


def should_fail(service: str) -> bool:  # separate so tests can force failures
    return _rng.random() < settings.MOCK_FAILURE_RATE


def reference(prefix: str, digits: int = 10) -> str:
    """Synthetic reference number, always marked MOCK so nobody mistakes it for a real one."""
    return f"MOCK-{prefix}-" + "".join(secrets.choice("0123456789") for _ in range(digits))


@dataclass
class CallResult:
    ok: bool
    attempts: int
    response: dict[str, Any] | None = None
    error: str | None = None
    rejected: bool = False


def call_with_retries(service: str, fn: Callable[[dict[str, Any]], dict[str, Any]], payload: dict[str, Any]) -> CallResult:
    """Call a mock service, retrying outages with exponential backoff. Validation errors are not retried."""
    delay, last = settings.MOCK_RETRY_BACKOFF_SECONDS, ""
    for attempt in range(1, settings.MOCK_RETRIES + 1):
        try:
            return CallResult(ok=True, attempts=attempt, response=fn(payload))
        except MockRejected as exc:
            return CallResult(ok=False, attempts=attempt, error=str(exc), rejected=True)
        except MockUnavailable as exc:
            last = str(exc)
            log.warning("%s attempt %d/%d failed: %s", service, attempt, settings.MOCK_RETRIES, exc)
            if attempt < settings.MOCK_RETRIES and delay > 0:
                time.sleep(delay)
                delay *= 2
    return CallResult(ok=False, attempts=settings.MOCK_RETRIES, error=last)
