"""MOCK National Cyber Crime Reporting Portal (cybercrime.gov.in) complaint intake.

Fields follow the shape of an NCRP "online financial fraud" complaint (category, sub-category,
incident time, complainant, transaction rows with UTR, suspect identifiers, description, evidence),
filled with synthetic data. Nothing is sent to the real portal. Real filing would go through a cyber
cell officer with portal access (pilot) or the I4C CFCFRMS API (scale), see docs/PROJECT_PLAN.md §11.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from backend.integrations.base import MockRejected, reference, simulate

CATEGORY = "Online Financial Fraud"
SUB_CATEGORIES = (
    "UPI Related Frauds",
    "Internet Banking Related Fraud",
    "Debit/Credit Card Fraud",
    "E-Wallet Related Fraud",
    "Fraud Call/Vishing",
    "Online Investment Fraud",
    "Other Financial Fraud",
)
MIN_DESCRIPTION = 100  # mock rule: the description must explain what happened
UTR = re.compile(r"^\d{12}$")
MOBILE = re.compile(r"^\+91[6-9]\d{9}$")

COMPLAINTS: dict[str, dict[str, Any]] = {}  # in-memory, for GET /mock/ncrp/complaints/{ack}


def _when(value: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def validate(c: dict[str, Any]) -> list[str]:
    errors = []
    if c.get("complaint_category") != CATEGORY:
        errors.append(f"complaint_category must be '{CATEGORY}'")
    if c.get("sub_category") not in SUB_CATEGORIES:
        errors.append("sub_category is not a known NCRP financial-fraud sub-category")
    when = _when(c.get("incident_datetime"))
    if when is None:
        errors.append("incident_datetime must be an ISO date-time")
    elif when > datetime.now(UTC) + timedelta(minutes=5):
        errors.append("incident_datetime is in the future")
    person = c.get("complainant") or {}
    if not person.get("name"):
        errors.append("complainant.name is required")
    if not MOBILE.match(person.get("mobile") or ""):
        errors.append("complainant.mobile must be an Indian mobile number (+91XXXXXXXXXX)")
    if person.get("consent") is not True:
        errors.append("complainant.consent must be true")
    rows = c.get("transactions") or []
    if not rows:
        errors.append("at least one transaction is required")
    for i, t in enumerate(rows):
        if not UTR.match(str(t.get("transaction_id", ""))):
            errors.append(f"transactions[{i}].transaction_id must be a 12-digit UTR")
        if not isinstance(t.get("amount"), int) or t["amount"] <= 0:
            errors.append(f"transactions[{i}].amount must be a positive whole number of rupees")
    suspect = c.get("suspect") or {}
    if not any(suspect.get(k) for k in ("upi_id", "mobile", "website", "bank_account")):
        errors.append("give at least one suspect identifier (UPI ID, mobile, website or account)")
    if len(c.get("incident_description") or "") < MIN_DESCRIPTION:
        errors.append(f"incident_description must be at least {MIN_DESCRIPTION} characters")
    return errors


def submit(complaint: dict[str, Any]) -> dict[str, Any]:
    """Register a complaint. Raises MockUnavailable (simulated outage) or MockRejected (invalid)."""
    simulate("ncrp")
    errors = validate(complaint)
    if errors:
        raise MockRejected(errors)
    ack = reference("NCRP", 12)
    received = datetime.now(UTC).isoformat()
    COMPLAINTS[ack] = {**complaint, "acknowledgement_no": ack, "received_at": received}
    return {
        "acknowledgement_no": ack,
        "status": "registered",
        "received_at": received,
        "note": "MOCK acknowledgement. In real life tracking continues on cybercrime.gov.in.",
    }
