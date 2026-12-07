"""'Report this scam': a golden-hour case, a ready-to-paste complaint summary and the official steps.

`create_incident` turns a checked message into a draft golden-hour case (step 2), pre-filled with the
scam type and the scammer's UPI ID / phone / links found in the message. The victim adds the amount,
time and UTR and consents; a human responder approves before anything is filed (mock NCRP / bank).
The AI never files. The copy-paste summary and the official steps (1930, cybercrime.gov.in, Sanchar
Saathi (Chakshu), the bank, SEBI SCORES) stay available as before.
The summary is in English because that is what the national portal and police work with; the
steps around it are in the user's language. Sensitive numbers were already masked at analysis time.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import i18n
from backend.ai.risk_engine import category_label
from backend.ai.url_analysis import extract_links, extract_phone_numbers
from backend.models import Incident, ScamAnalysis, User
from backend.services import incident_service
from backend.services.audit_service import record_audit

UPI_ID = re.compile(r"\b[\w.\-]{2,64}@[a-z]{2,20}\b(?!\.)", re.IGNORECASE)
SOURCE_NAMES = {
    "message": "message",
    "text": "message",
    "image": "screenshot",
    "pdf": "document",
    "social": "social media post",
    "link": "shared link",
}
STEPS = [
    ("report_step_1930", {"tel": "tel:1930"}, ("low", "medium", "high", "critical")),
    ("report_step_portal", {"url": "https://cybercrime.gov.in"}, ("medium", "high", "critical")),
    ("report_step_chakshu", {"url": "https://sancharsaathi.gov.in/sfc/"}, ("medium", "high", "critical")),
    ("report_step_bank", {}, ("medium", "high", "critical")),
    ("report_step_sebi", {"url": "https://scores.sebi.gov.in"}, ("investment",)),
]
INVESTMENT_CATEGORIES = {"fake_advisor", "pump_and_dump", "ponzi_scheme", "guaranteed_returns"}


def _get(db: Session, user_id: uuid.UUID, analysis_id: uuid.UUID) -> ScamAnalysis:
    a = db.get(ScamAnalysis, analysis_id)
    if a is None or a.user_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Analysis not found")
    return a


def identifiers(text: str) -> dict[str, list[str]]:
    """Scammer identifiers worth reporting: phone numbers, UPI IDs, links."""
    text = text or ""
    return {
        "phones": extract_phone_numbers(text)[:5],
        "upi_ids": list(dict.fromkeys(m.group(0) for m in UPI_ID.finditer(text)))[:5],
        "links": [link.url for link in extract_links(text)][:5],
    }


def build_report(db: Session, user_id: uuid.UUID, analysis_id: uuid.UUID, language: str) -> dict[str, Any]:
    a = _get(db, user_id, analysis_id)
    ids = identifiers(a.input_excerpt or "")
    cats = [category_label(c) for c in (a.categories or [])] or ["a possible scam"]
    when = (a.created_at or datetime.now(UTC)).strftime("%d %b %Y, %H:%M UTC")
    parts = [
        f"On {when} I received a suspicious {SOURCE_NAMES.get(a.source_type, 'message')}"
        + (f" on {a.platform}" if a.platform and a.platform != "other" else "")
        + f". Rakshak Guardian rated it {a.risk_level.upper()} risk ({a.risk_score}/100): {', '.join(cats)}."
    ]
    if ids["phones"]:
        parts.append("Phone numbers used: " + ", ".join(ids["phones"]) + ".")
    if ids["upi_ids"]:
        parts.append("UPI IDs used: " + ", ".join(ids["upi_ids"]) + ".")
    if ids["links"]:
        parts.append("Links used: " + ", ".join(ids["links"]) + ".")
    if a.input_excerpt:
        parts.append(f'Message (my sensitive numbers hidden as ••••): "{a.input_excerpt}"')
    parts.append("Amount lost (if any): ____  Date/time of payment: ____  Transaction ID: ____")

    investment = bool(INVESTMENT_CATEGORIES & set(a.categories or []))
    steps = []
    for key, link, when_levels in STEPS:
        if when_levels == ("investment",):
            if not investment:
                continue
        elif a.risk_level not in when_levels:
            continue
        steps.append({"key": key, "text": i18n.t(key, language), **link})
    return {
        "analysis_id": a.id,
        "risk_level": a.risk_level,
        "title": i18n.t("report_title", language),
        "intro": i18n.t("report_intro", language),
        "summary_language": "en",
        "summary": "\n".join(parts),
        "identifiers": ids,
        "steps": steps,
        "reported_at": a.reported_at,
        "incident": _incident_ref(db, a.id),
    }


def _incident_ref(db: Session, analysis_id: uuid.UUID) -> dict[str, Any] | None:
    inc = db.scalar(select(Incident).where(Incident.analysis_id == analysis_id).order_by(Incident.created_at.desc()))
    return {"id": inc.id, "case_no": inc.case_no, "status": inc.status} if inc else None


def snippet(text: str, needle: str, width: int = 45) -> str:
    """The words around a value in the message, shown next to the field on the responder card."""
    i = (text or "").lower().find((needle or "").lower())
    if i < 0:
        return ""
    start, end = max(0, i - width), min(len(text), i + len(needle) + width)
    return ("…" if start else "") + text[start:end].strip() + ("…" if end < len(text) else "")


SCAM_TYPE_CUES = {
    "upi_collect": ("collect request", "collect"),
    "fake_kyc": ("kyc", "electricity", "bill"),
    "digital_arrest": ("digital arrest", "arrest"),
}


def scam_type_for(categories: list[str], text: str) -> str:
    from backend.services import scam_types

    tag = scam_types.classify([text or ""], use_match=False)
    if tag is not None and tag.scam_type not in ("phishing", "card", "impersonation"):
        return tag.scam_type  # a specific kind (job, digital arrest, QR ...); generic ones: the checks below
    low = (text or "").lower()
    if "collect request" in low or "collect" in low and "upi" in low:
        return "upi_collect"
    if "kyc" in low or "electricity" in low or "bill" in low and "pay" in low:
        return "fake_kyc"
    if "digital arrest" in low or "arrest" in low and ("cbi" in low or "police" in low or "customs" in low):
        return "digital_arrest"
    for c in categories or []:
        if c in incident_service.CATEGORY_TO_TYPE:
            return incident_service.CATEGORY_TO_TYPE[c]
    return "other"


def create_incident(db: Session, user: User, analysis_id: uuid.UUID, facts: dict[str, Any]) -> Incident:
    """Open (or return the already-open) golden-hour case for a checked message."""
    a = _get(db, user.id, analysis_id)
    existing = db.scalar(
        select(Incident).where(Incident.analysis_id == a.id, Incident.status.in_([s.value for s in incident_service.OPEN]))
    )
    if existing:
        return incident_service.update_facts(db, existing, user, facts) if facts else existing
    ids = identifiers(a.input_excerpt or "")
    prefill: dict[str, Any] = {
        "scam_type": scam_type_for(a.categories or [], a.input_excerpt or ""),
        "transcript": a.input_excerpt,
        "evidence_links": ids["links"],
    }
    text = a.input_excerpt or ""
    confidence: dict[str, float] = {"scam_type": 0.6}
    sources: dict[str, str] = {}
    cue = next((c for c in SCAM_TYPE_CUES.get(prefill["scam_type"], ()) if c in text.lower()), "")
    sources["scam_type"] = snippet(text, cue) if cue else f"message check: {', '.join(a.categories or []) or 'no category'}"
    if ids["upi_ids"]:
        prefill["scammer_upi"], confidence["scammer_upi"] = ids["upi_ids"][0], 0.9
        sources["scammer_upi"] = snippet(text, ids["upi_ids"][0])
    for phone in ids["phones"]:
        try:
            prefill["scammer_phone"] = incident_service.clean_facts({"scammer_phone": phone})["scammer_phone"]
            confidence["scammer_phone"], sources["scammer_phone"] = 0.8, snippet(text, phone[-6:])
            break
        except HTTPException:
            continue
    if ids["links"]:
        sources["evidence_links"] = snippet(text, ids["links"][0][:30])
    prefill.update(facts)  # what the victim typed wins over what was found in the message
    for key in facts:
        confidence[key], sources[key] = 1.0, "entered by victim (web)"
    try:
        inc = incident_service.create(
            db, user=user, facts=prefill, analysis_id=a.id, field_confidence=confidence, field_sources=sources
        )
    except HTTPException:
        prefill.pop("scammer_upi", None)  # a malformed UPI ID in the message must not block the report
        confidence.pop("scammer_upi", None)
        sources.pop("scammer_upi", None)
        inc = incident_service.create(
            db, user=user, facts=prefill, analysis_id=a.id, field_confidence=confidence, field_sources=sources
        )
    record_audit("analysis.incident_created", user.id, details={"analysis_id": str(a.id), "case_no": inc.case_no})
    return inc


def mark_reported(db: Session, user_id: uuid.UUID, analysis_id: uuid.UUID) -> datetime:
    a = _get(db, user_id, analysis_id)
    if a.reported_at is None:
        a.reported_at = datetime.now(UTC)
        db.commit()
        record_audit("analysis.reported", user_id, details={"analysis_id": str(a.id), "level": a.risk_level})
    return a.reported_at
