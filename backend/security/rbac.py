"""Role-based access control.

Roles rank USER < RESPONDER < ADMIN and a role normally inherits every permission of the roles below
it. Exception (separation of duties, docs/PROJECT_PLAN.md §8, decision D7): permissions in
NON_INHERITABLE belong only to the role that lists them. An ADMIN configures the system and reads the
audit trail but cannot approve a fraud case; only a RESPONDER can.
"""

from __future__ import annotations

from backend.models.enums import Role

# Higher number = more privileges. A role satisfies any requirement at or below its rank.
ROLE_RANK = {Role.USER.value: 0, Role.RESPONDER.value: 1, Role.ADMIN.value: 2}

PERMISSIONS: dict[str, set[str]] = {
    Role.USER.value: {"scan", "analyze", "chat", "voice", "alerts", "dashboard"},
    Role.RESPONDER.value: {"cases:read", "cases:approve", "cases:escalate"},
    Role.ADMIN.value: {"users:read", "users:write", "audit:read", "knowledge:ingest"},
}

NON_INHERITABLE: set[str] = {"cases:approve"}


def has_role(user_role: str, required: Role) -> bool:
    return ROLE_RANK.get(user_role, -1) >= ROLE_RANK[required.value]


def permissions_for(role: str) -> set[str]:
    rank = ROLE_RANK.get(role, -1)
    perms: set[str] = set()
    for r, r_rank in ROLE_RANK.items():
        if r_rank <= rank:
            perms |= PERMISSIONS[r] if r == role else PERMISSIONS[r] - NON_INHERITABLE
    return perms


def has_permission(role: str, permission: str) -> bool:
    return permission in permissions_for(role)
