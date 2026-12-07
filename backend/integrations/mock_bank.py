"""MOCK bank interface: ask the victim's bank to request a hold (lien) on the money trail.

Synthetic only. In real life the bank, alerted through NCRP/CFCFRMS, asks the beneficiary bank to
hold any funds still in the account; money already withdrawn cannot be held, so we never promise a
refund (docs/PROJECT_PLAN.md §11).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from backend.integrations.base import MockRejected, reference, simulate

UTR = re.compile(r"^\d{12}$")
HOLDS: dict[str, dict[str, Any]] = {}


def validate(r: dict[str, Any]) -> list[str]:
    errors = []
    if not r.get("bank"):
        errors.append("bank is required")
    if not UTR.match(str(r.get("transaction_id", ""))):
        errors.append("transaction_id must be a 12-digit UTR")
    if not isinstance(r.get("amount"), int) or r["amount"] <= 0:
        errors.append("amount must be a positive whole number of rupees")
    if not r.get("ncrp_ack"):
        errors.append("ncrp_ack is required (a hold follows a registered complaint)")
    return errors


def request_hold(req: dict[str, Any]) -> dict[str, Any]:
    simulate("bank")
    errors = validate(req)
    if errors:
        raise MockRejected(errors)
    ref = reference("HOLD", 10)
    HOLDS[ref] = {**req, "hold_reference": ref, "requested_at": datetime.now(UTC).isoformat()}
    return {
        "hold_reference": ref,
        "status": "hold_requested",
        "note": "MOCK bank. A real hold covers only money still in the beneficiary account.",
    }
