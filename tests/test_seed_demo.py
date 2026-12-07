"""Step 7: the demo seed (scripts/seed_demo.py) is synthetic, deterministic and safe to run twice."""

import re

from scripts import seed_demo


def _demo_cases(db):
    from backend.models import Incident

    return db.query(Incident).filter(Incident.phone.in_(seed_demo.DEMO_PHONES)).order_by(Incident.case_no).all()


def test_seed_loads_once_and_removes_cleanly(client, notify_outbox):
    from backend.database.session import SessionLocal
    from backend.models import EmergencyContact, User
    from backend.services import incident_service

    assert seed_demo.main(["--reset"]) == 0
    assert seed_demo.main([]) == 0  # second run: already loaded, nothing added
    with SessionLocal() as db:
        ramesh = db.query(User).filter(User.phone == seed_demo.RAMESH).one()
        assert (ramesh.city, ramesh.user_type) == ("Kota", "senior_citizen")
        contact = db.query(EmergencyContact).filter(EmergencyContact.user_id == ramesh.id).one()
        assert contact.phone == seed_demo.AMIT and contact.relationship == "son"
        cases = _demo_cases(db)
        assert len(cases) == 8
        assert {c.status for c in cases} >= {"awaiting_approval", "awaiting_info", "escalated", "rejected",
                                             "bank_hold_requested", "closed"}  # fmt: skip
        for c in cases:  # synthetic only (D7): demo numbers, @demo UPI IDs, MOCK references
            assert c.phone.startswith("+9190000")
            assert c.scammer_upi is None or c.scammer_upi.endswith("@demo")
            assert c.scammer_phone is None or c.scammer_phone.startswith("+9190000")
            for ref in (c.ncrp_ack, c.bank_ref, c.chakshu_ref):
                assert ref is None or ref.startswith("MOCK-")
            assert c.utr is None or re.fullmatch(r"\d{12}", c.utr)
        top = next(c for c in incident_service.queue(db) if c.phone in seed_demo.DEMO_PHONES)
        assert top.phone == seed_demo.RAMESH and top.amount == 20000  # golden hour running: first of the demo cases
    assert notify_outbox == []  # loading demo data sends no SMS

    assert seed_demo.main(["--remove"]) == 0
    with SessionLocal() as db:
        assert _demo_cases(db) == [] and db.query(User).filter(User.phone == seed_demo.RAMESH).count() == 0


def test_seed_people_are_the_same_every_run():
    first, second = seed_demo.Demo(), seed_demo.Demo()
    assert [first.fake.name() for _ in range(3)] == [second.fake.name() for _ in range(3)]
    assert first.utr() == second.utr()
