"""Load the demo story: Ramesh, 65, from Kota, and a responder desk with cases in every state.

    docker compose exec backend python scripts/seed_demo.py           # load (does nothing if already loaded)
    docker compose exec backend python scripts/seed_demo.py --reset   # remove the demo data and load it again
    docker compose exec backend python scripts/seed_demo.py --remove  # only remove it

Everything here is synthetic (docs/PROJECT_PLAN.md D7):
- names and cities come from Faker (en_IN) with a fixed seed, so every run gives the same people;
- phone numbers are in the +91 90000 xxxxx demo range (never a real subscriber); Ramesh is
  +91 90000 12345, the same number as softphone 1001, so his calls and SMS join his history;
- UPI IDs end in @demo, UTRs are random 12-digit numbers, filing references start with MOCK-.

Ramesh's two cases:
1. 18 minutes ago he approved a "refund" collect request and lost Rs 20,000. The case is waiting for a
   responder's approval, top of the desk, with the golden hour running.
2. Three days ago, Rs 4,999 to a fake KYC link: already filed with the (mock) NCRP portal and a bank hold
   requested.
Six other victims fill the desk: one missing the UTR, one escalated, one rejected (a duplicate), one
closed, two more waiting for approval. His son Amit is his trusted contact.

The script writes rows directly and marks every status change in the audit log as "demo data", so no SMS
goes out and nothing is filed when it runs. Removing deletes everything linked to the demo numbers below,
including cases you made from those numbers during a demo.
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from faker import Faker  # noqa: E402
from sqlalchemy import delete, or_, select  # noqa: E402

from backend import i18n  # noqa: E402
from backend.database.session import session_scope  # noqa: E402
from backend.models import AuditLog, EmergencyContact, Incident, SmsMessage, User  # noqa: E402
from backend.models.enums import IncidentStatus as S  # noqa: E402
from backend.services.audit_service import record_audit_in  # noqa: E402
from backend.services.incident_service import _next_case_no, refresh  # noqa: E402

SEED = 4821
RAMESH = "+919000012345"  # softphone 1001
AMIT = "+919000056789"
NOTE = "demo data (scripts/seed_demo.py)"
# Demo numbers for the other victims: +91 90000 2xxxx. Kept apart from the test range (40001+) and from
# softphones 1002 (23456) / 1003 (34567).
OTHERS = [f"+9190000{n}" for n in (21001, 21002, 21003, 21004, 21005, 21006)]
DEMO_PHONES = [RAMESH, AMIT, *OTHERS]

# Path through the status machine to each final status (every step gets an audit entry).
PATHS = {
    S.AWAITING_INFO: [S.AWAITING_INFO],
    S.AWAITING_APPROVAL: [S.AWAITING_APPROVAL],
    S.ESCALATED: [S.AWAITING_APPROVAL, S.ESCALATED],
    S.REJECTED: [S.AWAITING_APPROVAL, S.REJECTED],
    S.FILED: [S.AWAITING_APPROVAL, S.FILED],
    S.BANK_HOLD_REQUESTED: [S.AWAITING_APPROVAL, S.FILED, S.BANK_HOLD_REQUESTED],
    S.CLOSED: [S.AWAITING_APPROVAL, S.FILED, S.BANK_HOLD_REQUESTED, S.CLOSED],
}
REASONS = {
    S.AWAITING_INFO: "submitted with missing details",
    S.AWAITING_APPROVAL: "victim confirmed details and consented",
    S.FILED: "approved by responder",
    S.BANK_HOLD_REQUESTED: "mock bank hold requested",
}


SCAM_STORY = {
    "digital_arrest": "A man in police uniform on a video call said my Aadhaar was used for smuggling and "
    "kept me on the call for two hours until I paid.",
    "investment": "A WhatsApp group promised 3% a day on a trading app. I could not withdraw and they asked for a 'release fee'.",
    "impersonation": "Caller said he was from customer care and needed to verify my account. I sent the "
    "money to the UPI ID he gave.",
    "upi_collect": "A buyer said he would pay for my sofa and sent a request. I approved it and money went "
    "out instead of coming in.",
    "phishing": "SMS said the electricity would be cut tonight. I paid the 'pending bill' on the link.",
}


class Demo:
    def __init__(self) -> None:
        self.fake = Faker("en_IN")
        self.fake.seed_instance(SEED)
        self.rnd = random.Random(SEED)
        self.now = datetime.now(UTC)

    def utr(self) -> str:
        return str(self.rnd.randint(10**11, 10**12 - 1))

    def mock_ref(self, prefix: str, digits: int) -> str:
        return f"MOCK-{prefix}-" + "".join(self.rnd.choice("0123456789") for _ in range(digits))

    def upi(self, handle: str) -> str:
        return f"{handle}{self.rnd.randint(10, 99)}@demo"


def is_loaded(db) -> bool:
    return db.scalar(select(User.id).where(User.phone == RAMESH)) is not None


def remove(db) -> int:
    """Delete the demo users, cases, SMS threads and their audit entries. Returns the number of cases."""
    ids = list(db.scalars(select(Incident.id).where(Incident.phone.in_(DEMO_PHONES))))
    user_ids = list(db.scalars(select(User.id).where(User.phone.in_(DEMO_PHONES))))
    if ids:
        db.execute(delete(AuditLog).where(AuditLog.incident_id.in_(ids)))
        db.execute(delete(Incident).where(Incident.id.in_(ids)))
    if user_ids:
        db.execute(delete(AuditLog).where(AuditLog.user_id.in_(user_ids)))
        db.execute(delete(Incident).where(Incident.user_id.in_(user_ids)))
        db.execute(delete(EmergencyContact).where(EmergencyContact.user_id.in_(user_ids)))
        db.execute(delete(User).where(User.id.in_(user_ids)))
    db.execute(delete(SmsMessage).where(or_(*(SmsMessage.phone == p for p in DEMO_PHONES))))
    return len(ids)


def add_case(db, d: Demo, *, user: User | None, phone: str, status: S, minutes_ago: int, channel: str,
             language: str, reason: str = "", **facts) -> Incident:  # fmt: skip
    created = d.now - timedelta(minutes=minutes_ago)
    inc = Incident(
        case_no=_next_case_no(db),
        user_id=user.id if user else None,
        phone=phone,
        channel=channel,
        language=language,
        status=S.DRAFT.value,
        evidence_links=facts.pop("evidence_links", []),
        field_confidence={},
        field_sources={},
        consent_at=created + timedelta(minutes=4),
        **facts,
    )
    inc.field_sources = {k: f"entered by victim ({channel})" for k in ("amount", "utr", "scammer_upi", "fraud_time")
                         if getattr(inc, k)}  # fmt: skip
    inc.field_confidence = {k: 1.0 for k in inc.field_sources}
    refresh(inc, now=d.now)
    db.add(inc)
    db.flush()
    inc.created_at = created
    record_audit_in(db, "incident.created", user.id if user else None, incident_id=inc.id, case_no=inc.case_no,
                    channel=channel, role="system", note=NOTE)  # fmt: skip
    previous = S.DRAFT
    for step in PATHS[status]:
        why = reason if step == status and reason else REASONS.get(step, "")
        record_audit_in(db, "incident.status", None, incident_id=inc.id, case_no=inc.case_no, from_status=previous.value,
                        to_status=step.value, reason=why, role="system", note=NOTE)  # fmt: skip
        previous = step
    inc.status = status.value
    if status in (S.REJECTED, S.ESCALATED, S.AWAITING_INFO):
        inc.status_reason = (reason or REASONS.get(status, ""))[:300]
    if status in (S.FILED, S.BANK_HOLD_REQUESTED, S.CLOSED):
        inc.ncrp_ack, inc.filed_at, inc.filing_attempts = d.mock_ref("NCRP", 12), created + timedelta(minutes=25), 1
        inc.chakshu_ref = d.mock_ref("CHAKSHU", 8)
    if status in (S.BANK_HOLD_REQUESTED, S.CLOSED):
        inc.bank_ref = d.mock_ref("HOLD", 10)
    inc.last_status_at = created + timedelta(minutes=min(minutes_ago, 30))
    return inc


def load(db) -> dict:
    d = Demo()
    ramesh = User(
        name="Ramesh Kumar Sharma",
        phone=RAMESH,
        phone_verified=True,
        city="Kota",
        state="Rajasthan",
        user_type="senior_citizen",
        preferences={"elder_mode": True},
        language="hi",
        auth_provider="phone",
    )
    db.add(ramesh)
    db.flush()
    db.add(EmergencyContact(user_id=ramesh.id, name="Amit Sharma", relationship="son", phone=AMIT, language="hi",
                            is_primary=True, notify_on_high_risk=True, notified_added_at=d.now))  # fmt: skip

    cases = [
        add_case(db, d, user=ramesh, phone=RAMESH, status=S.AWAITING_APPROVAL, minutes_ago=18, channel="voice",
                 language="hi", fraud_time=d.now - timedelta(minutes=18), amount=20000, utr=d.utr(),
                 scammer_upi=d.upi("refund.desk"), scam_type="upi_collect", bank="State Bank of India",
                 victim_age=65, vulnerable=True, ongoing_danger=True,
                 transcript="Caller said he was from the electricity board and a refund of Rs 20,000 was due. "
                            "Asked me to approve a request on PhonePe and enter my PIN. Money went out."),
        add_case(db, d, user=ramesh, phone=RAMESH, status=S.BANK_HOLD_REQUESTED, minutes_ago=3 * 24 * 60,
                 channel="sms", language="hi", fraud_time=d.now - timedelta(days=3, minutes=40), amount=4999,
                 utr=d.utr(), scammer_upi=d.upi("kyc.update"), scam_type="fake_kyc", bank="State Bank of India",
                 victim_age=65, vulnerable=True, evidence_links=["http://sbi-kyc-update.demo/verify"]),
    ]  # fmt: skip
    people = [(d.fake.name(), d.fake.city()) for _ in OTHERS]
    stories = [
        dict(status=S.AWAITING_INFO, minutes_ago=40, channel="sms", language="hi", amount=15000,
             scammer_phone="+919000029001", scam_type="digital_arrest", victim_age=58,
             reason="UTR missing: please send the 12-digit reference from your bank SMS"),
        dict(status=S.ESCALATED, minutes_ago=95, channel="web", language="en", amount=250000, utr=d.utr(),
             scammer_upi=d.upi("wealth.growth"), scam_type="investment", victim_age=44,
             reason="Large amount, several transfers over a week: needs the cyber cell inspector"),
        dict(status=S.AWAITING_APPROVAL, minutes_ago=120, channel="sms", language="en", amount=8500, utr=d.utr(),
             scammer_upi=d.upi("customercare.help"), scam_type="impersonation", victim_age=31),
        dict(status=S.AWAITING_APPROVAL, minutes_ago=50, channel="voice", language="hi", amount=12000, utr=d.utr(),
             scammer_upi=d.upi("army.officer"), scam_type="impersonation", victim_age=70, vulnerable=True),
        dict(status=S.REJECTED, minutes_ago=26 * 60, channel="sms", language="en", amount=3000, utr=d.utr(),
             scammer_upi=d.upi("olx.buyer"), scam_type="upi_collect", victim_age=27,
             reason="Duplicate of an earlier case from the same number"),
        dict(status=S.CLOSED, minutes_ago=6 * 24 * 60, channel="web", language="en", amount=6200, utr=d.utr(),
             scammer_upi=d.upi("electric.bill"), scam_type="phishing", victim_age=52),
    ]  # fmt: skip
    for phone, story, (name, city) in zip(OTHERS, stories, people, strict=True):
        story["fraud_time"] = d.now - timedelta(minutes=story["minutes_ago"] + 10)
        story["transcript"] = f"{name}, {city}. {SCAM_STORY[story['scam_type']]}"
        cases.append(add_case(db, d, user=None, phone=phone, **story))

    thread = [("sys", "Call from softphone 1001: lost money, voice report (Hindi)"),
              ("out", i18n.t("sms_consent_ask", "hi")),
              ("out", i18n.t("case_received", "hi", case_no=cases[0].case_no))]  # fmt: skip
    for direction, text in thread:
        db.add(SmsMessage(phone=RAMESH, direction=direction, text=text, encoding="gsm7" if direction == "sys" else "ucs2",
                          template_id=None if direction == "sys" else "seed_demo"))  # fmt: skip
    return {"ramesh": ramesh.name, "contact": "Amit Sharma (son)", "cases": [(c.case_no, c.status) for c in cases],
            "others": [n for n, _ in people]}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = p.add_mutually_exclusive_group()
    g.add_argument("--reset", action="store_true", help="remove the demo data, then load it again")
    g.add_argument("--remove", action="store_true", help="only remove the demo data")
    a = p.parse_args(argv)
    with session_scope() as db:
        if a.reset or a.remove:
            print(f"removed {remove(db)} demo cases")
            db.flush()
        if a.remove:
            return 0
        if is_loaded(db):
            print("demo data already loaded (use --reset to load it again)")
            return 0
        out = load(db)
    print(f"loaded: {out['ramesh']}, 65, Kota ({RAMESH}, softphone 1001); trusted contact {out['contact']}")
    for no, st in out["cases"]:
        print(f"  case {no}: {st}")
    print("open the responder desk to see them; Ramesh's newest case is at the top")
    return 0


if __name__ == "__main__":
    sys.exit(main())
