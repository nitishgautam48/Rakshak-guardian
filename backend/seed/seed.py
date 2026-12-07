"""Idempotent database seeding at start-up: the bootstrap admin and the demo responder.

The demo story (Ramesh, 65, Kota, and a desk full of cases) is separate and loaded on request:
`python scripts/seed_demo.py`.
"""

from __future__ import annotations

from backend.database.session import session_scope
from backend.services.auth_service import bootstrap_admin, bootstrap_responder
from backend.utils.logging import configure_logging


def run() -> None:
    configure_logging()
    with session_scope() as db:
        bootstrap_admin(db)
        bootstrap_responder(db)


if __name__ == "__main__":
    run()
