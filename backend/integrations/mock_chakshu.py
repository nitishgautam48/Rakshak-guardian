"""MOCK Sanchar Saathi "Chakshu" report of a suspected fraud call / SMS / WhatsApp message.

Synthetic only; the real service is at sancharsaathi.gov.in.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from backend.integrations.base import MockRejected, reference, simulate

MEDIUMS = ("call", "sms", "whatsapp", "other")
NUMBER = re.compile(r"^\+?\d{10,13}$")
REPORTS: dict[str, dict[str, Any]] = {}


def validate(r: dict[str, Any]) -> list[str]:
    errors = []
    if not NUMBER.match(str(r.get("reported_number", ""))):
        errors.append("reported_number must be a phone number")
    if r.get("medium") not in MEDIUMS:
        errors.append(f"medium must be one of {', '.join(MEDIUMS)}")
    if not r.get("category"):
        errors.append("category is required")
    return errors


def report(req: dict[str, Any]) -> dict[str, Any]:
    simulate("chakshu")
    errors = validate(req)
    if errors:
        raise MockRejected(errors)
    ref = reference("CHAKSHU", 8)
    REPORTS[ref] = {**req, "reference": ref, "received_at": datetime.now(UTC).isoformat()}
    return {"reference": ref, "status": "received", "note": "MOCK Chakshu report."}
