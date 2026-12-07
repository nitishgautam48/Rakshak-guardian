"""Specific, plain-language reasons for an SMS / call verdict, built by code from what was actually found.

"DANGER. sbi-kyc-update.xyz is not SBI's website (that is onlinesbi.sbi). Banks never ask for KYC
through an SMS link." instead of a generic "pushes a link or KYC update". The reasons come from the rule
engine and link checks (never from the LLM), so they are the same with the AI off, and each is a
template in all 12 languages (`ev_*` in backend/i18n/strings) with the real link / UPI ID / amount
filled in. At most two reasons, most telling first, so the SMS stays within 2 parts (D6).
Also recognises an ordinary bank transaction alert, so it is described as one ("looks like a normal
bank alert; not you? call your bank") instead of a vague "not sure". It is never called "safe".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend import i18n
from backend.ai.risk_engine import RuleResult, analyze_rules
from backend.services import extract

BRAND_NAMES = {
    "sbi": "SBI", "hdfc": "HDFC Bank", "icici": "ICICI Bank", "axis": "Axis Bank", "kotak": "Kotak", "paytm": "Paytm",
    "phonepe": "PhonePe", "sebi": "SEBI", "rbi": "RBI", "npci": "NPCI", "incometax": "Income Tax", "uidai": "UIDAI",
    "zerodha": "Zerodha", "groww": "Groww", "upstox": "Upstox", "amazon": "Amazon", "flipkart": "Flipkart",
    "indiapost": "India Post",
}  # fmt: skip
FAKE_SITE = re.compile(r"Mentions '(\w+)' but is not the official domain \(([^)]+)\)")
BANK_ALERT = re.compile(
    r"\b(debited|credited|withdrawn|spent|deducted)\b.{0,80}\b(a/?c|acct|account|card)\b|"
    r"\b(a/?c|acct|account|card)\b.{0,60}\b(debited|credited|withdrawn|spent|deducted)\b",
    re.IGNORECASE,
)
ALERT_REF = re.compile(r"\b(ref(erence)?\.?\s*(no|number)?|txn|upi ref|avl\.? ?bal|balance|info:)\b", re.IGNORECASE)
KYC = re.compile(r"\bkyc\b|केवाईसी", re.IGNORECASE)
MAX_REASONS = 2


@dataclass
class Evidence:
    reasons: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # (ev_* template, values)
    bank_alert: dict[str, Any] | None = None  # {"amount": ..., "to": ...} for an ordinary bank alert

    def text(self, language: str, limit: int = MAX_REASONS) -> str:
        """The first `limit` reasons in `language`, as one string starting with a space (or "")."""
        lines = [i18n.t(key, language, **_localise(values, language)) for key, values in self.reasons[:limit]]
        return (" " + " ".join(lines)) if lines else ""

    def alert_detail(self, language: str) -> str:
        if not self.bank_alert:
            return ""
        v = _localise(self.bank_alert, language)
        if v.get("amount") and v.get("to"):
            return f" ({v['amount']} → {v['to']})" if language != "en" else f" ({v['amount']} to {v['to']})"
        return f" ({v['amount']})" if v.get("amount") else ""


def _money(amount: int, language: str) -> str:
    from backend.services.priority import inr

    return f"Rs {amount:,}" if language == "en" else inr(amount)  # English SMS stays GSM-7 (no ₹)


def _localise(values: dict[str, Any], language: str) -> dict[str, Any]:
    return {k: (_money(v, language) if k == "amount" and isinstance(v, int) else v) for k, v in values.items()}


def for_message(text: str, rules: RuleResult | None = None) -> Evidence:
    rules = rules or analyze_rules(text)
    keys = {f.key for f in rules.flags}
    facts = extract.facts(text)
    out = Evidence()
    add = out.reasons.append

    if "collect_request" in keys:
        if facts.get("amount") and facts.get("scammer_upi"):
            add(("ev_collect", {"amount": int(facts["amount"]), "to": facts["scammer_upi"]}))
        else:
            add(("ev_collect_plain", {}))
    fake = next((m for link in rules.links for issue in link.issues if (m := FAKE_SITE.search(issue))), None)
    fake_host = next((link.host for link in rules.links for issue in link.issues if FAKE_SITE.search(issue)), None)
    if fake:
        add(("ev_fake_site", {"host": fake_host, "brand": BRAND_NAMES.get(fake.group(1), fake.group(1).upper()),
                              "official": fake.group(2)}))  # fmt: skip
        if KYC.search(text):
            add(("ev_kyc", {}))
    short = next((link.host for link in rules.links if any("Shortened link" in i for i in link.issues)), None)
    if short:
        add(("ev_short_link", {"host": short}))
    if "credential_request" in keys:
        add(("ev_otp", {}))
    if "digital_arrest" in keys:
        add(("ev_arrest", {}))
    if keys & {"lottery_prize", "advance_fee"}:
        add(("ev_prize", {}))
    if "task_scam" in keys:
        add(("ev_task", {}))
    if "wrong_transfer" in keys:
        add(("ev_wrong_transfer", {}))
    if keys & {"guaranteed_returns", "unrealistic_profits", "ponzi_referral"}:
        add(("ev_returns", {}))
    risky = [link.host for link in rules.risky_links if link.host not in (fake_host, short)]
    if risky and not fake:
        add(("ev_risky_link", {"host": risky[0]}))
    if KYC.search(text) and not fake and ("impersonation" in keys or rules.links):
        add(("ev_kyc", {}))
    if keys & {"fear", "impersonation"} and not out.reasons:
        add(("ev_threat", {}))
    if keys & {"urgency", "payment_deadline", "fomo"} and not out.reasons:
        add(("ev_pressure", {}))

    looks_like_alert = BANK_ALERT.search(text) and ALERT_REF.search(text)
    if looks_like_alert and not rules.risky_links and not keys & {"credential_request", "collect_request"}:
        out.bank_alert = {"amount": int(facts["amount"]) if facts.get("amount") else None, "to": facts.get("scammer_upi")}
    return out
