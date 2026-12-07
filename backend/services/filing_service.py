"""Filing an approved case with the MOCK NCRP portal, then a MOCK bank hold and a MOCK Chakshu report.

Runs only after a human responder approves (incident_service.approve). Outages are retried with
backoff (backend/integrations/base.py). If NCRP still fails, the case stays where it was, the error is
recorded and audited, and the responder sees it and can approve again; nothing is filed silently.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend.integrations import mock_bank, mock_chakshu, mock_ncrp
from backend.integrations.base import call_with_retries
from backend.models import Incident, User
from backend.models.enums import IncidentStatus
from backend.services import incident_service
from backend.services.audit_service import record_audit_in
from backend.services.priority import inr
from backend.utils.metrics import MOCK_FILINGS as FILINGS

SUB_CATEGORY = {
    "upi_collect": "UPI Related Frauds",
    "fake_kyc": "UPI Related Frauds",
    "phishing": "Internet Banking Related Fraud",
    "card": "Debit/Credit Card Fraud",
    "impersonation": "Fraud Call/Vishing",
    "digital_arrest": "Fraud Call/Vishing",
    "investment": "Online Investment Fraud",
    "customer_care": "Fraud Call/Vishing",
    "relative_impersonation": "Fraud Call/Vishing",
}


def _description(inc: Incident) -> str:
    kind = incident_service.SCAM_TYPES.get(inc.scam_type or "other", "payment fraud").lower()
    when = inc.fraud_time.astimezone(UTC).strftime("%d %b %Y at %H:%M UTC") if inc.fraud_time else "an unknown time"
    parts = [
        f"On {when} I lost {inr(inc.amount or 0)} in a {kind}.",
        f"The money left my account through a transaction with reference (UTR) {inc.utr}"
        + (f" from my {inc.bank} account" if inc.bank else "")
        + ".",
    ]
    if inc.scammer_upi:
        parts.append(f"It was sent to the UPI ID {inc.scammer_upi}.")
    if inc.scammer_phone:
        parts.append(f"The fraudster used the phone number {inc.scammer_phone}.")
    if inc.transcript:
        parts.append(f'What happened, in my words (sensitive numbers hidden): "{inc.transcript[:1500]}"')
    parts.append(f"Prepared with Rakshak Guardian (case {inc.case_no}) and reviewed by a responder before filing.")
    return " ".join(parts)


def ncrp_payload(inc: Incident, user: User | None) -> dict[str, Any]:
    return {
        "complaint_category": mock_ncrp.CATEGORY,
        "sub_category": SUB_CATEGORY.get(inc.scam_type or "", "UPI Related Frauds" if inc.utr else "Other Financial Fraud"),
        "incident_datetime": inc.fraud_time.isoformat() if inc.fraud_time else None,
        "complainant": {
            "name": (user.name if user else None) or "Complainant",
            "mobile": inc.phone,
            "email": user.email if user else None,
            "state": user.state if user else None,
            "district": user.city if user else None,
            "consent": inc.consent_at is not None,
        },
        "transactions": [
            {
                "bank_or_wallet": inc.bank,
                "transaction_id": inc.utr,
                "transaction_datetime": inc.fraud_time.isoformat() if inc.fraud_time else None,
                "amount": inc.amount,
            }
        ],
        "suspect": {"upi_id": inc.scammer_upi, "mobile": inc.scammer_phone, "website": (inc.evidence_links or [None])[0]},
        "incident_description": _description(inc),
        "evidence": inc.evidence_links or [],
        "reference": f"RG-{inc.case_no}",
    }


def file(db: Session, inc: Incident, responder: User) -> Incident:
    victim = db.get(User, inc.user_id) if inc.user_id else None

    # 1. Complaint (mock NCRP). Required: without an acknowledgement nothing is filed.
    res = call_with_retries("ncrp", mock_ncrp.submit, ncrp_payload(inc, victim))
    inc.filing_attempts += res.attempts
    FILINGS.labels("ncrp", "ok" if res.ok else "rejected" if res.rejected else "failed").inc()
    if not res.ok:
        inc.last_error = f"mock NCRP: {res.error}"[:300]
        record_audit_in(
            db, "incident.filing_failed", responder.id, incident_id=inc.id, case_no=inc.case_no,
            service="ncrp", attempts=res.attempts, error=inc.last_error, rejected=res.rejected,
        )  # fmt: skip
        db.commit()
        code = 422 if res.rejected else status.HTTP_503_SERVICE_UNAVAILABLE
        raise HTTPException(
            code,
            {
                "code": "filing_rejected" if res.rejected else "filing_unavailable",
                "detail": inc.last_error,
                "attempts": res.attempts,
                "case_status": inc.status,
            },
        )
    inc.ncrp_ack, inc.filed_at, inc.last_error = res.response["acknowledgement_no"], datetime.now(UTC), None
    inc = incident_service.transition(
        db, inc, IncidentStatus.FILED, responder, "approved by responder", ncrp_ack=inc.ncrp_ack, attempts=res.attempts
    )

    # 2. Bank hold (mock). A failure is recorded; the case stays filed and the hold can be retried.
    hold = call_with_retries(
        "bank",
        mock_bank.request_hold,
        {
            "bank": inc.bank or "Unknown bank",
            "transaction_id": inc.utr,
            "amount": inc.amount,
            "transaction_datetime": inc.fraud_time.isoformat() if inc.fraud_time else None,
            "beneficiary_upi": inc.scammer_upi,
            "beneficiary_mobile": inc.scammer_phone,
            "ncrp_ack": inc.ncrp_ack,
        },
    )
    FILINGS.labels("bank", "ok" if hold.ok else "failed").inc()
    if hold.ok:
        inc.bank_ref = hold.response["hold_reference"]
        inc = incident_service.transition(
            db, inc, IncidentStatus.BANK_HOLD_REQUESTED, None, "mock bank hold requested", bank_ref=inc.bank_ref
        )
    else:
        inc.last_error = f"mock bank: {hold.error}"[:300]
        record_audit_in(
            db, "incident.bank_hold_failed", None, incident_id=inc.id, case_no=inc.case_no,
            attempts=hold.attempts, error=inc.last_error,
        )  # fmt: skip
        db.commit()

    # 3. Chakshu (mock), only when the fraudster's number is known. Best effort.
    if inc.scammer_phone:
        rep = call_with_retries(
            "chakshu",
            mock_chakshu.report,
            {
                "reported_number": inc.scammer_phone,
                "medium": "call" if inc.scam_type in ("digital_arrest", "impersonation") else "other",
                "category": "Financial fraud",
                "description": f"Linked to complaint {inc.ncrp_ack}",
            },
        )
        FILINGS.labels("chakshu", "ok" if rep.ok else "failed").inc()
        if rep.ok:
            inc.chakshu_ref = rep.response["reference"]
        record_audit_in(
            db, "incident.chakshu_reported" if rep.ok else "incident.chakshu_failed", None,
            incident_id=inc.id, case_no=inc.case_no, ref=inc.chakshu_ref, error=rep.error,
        )  # fmt: skip
        db.commit()
    db.refresh(inc)
    return inc
