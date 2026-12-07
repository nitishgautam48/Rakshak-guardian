"""Case priority: RULES ONLY, every point explained (docs/PROJECT_PLAN.md §7).

The LLM never decides priority. The score (0-100) adds four transparent parts and returns the reasons
a responder sees on the case card, e.g. "22 min left in golden hour · ₹48,000 · age 67".

| Part             | Points                                                                       |
|------------------|------------------------------------------------------------------------------|
| Golden hour      | inside the window 30-60 (more as time runs out); unknown time 25;             |
|                  | up to 24 h late 15; older 5                                                   |
| Amount           | ≥ ₹1,00,000: 20 · ≥ ₹50,000: 15 · ≥ ₹10,000: 10 · any amount: 5               |
| Vulnerability    | age ≥ 60, or elder mode / senior citizen: 10                                  |
| Ongoing danger   | money still going or scammer still in contact: 15                              |
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from backend.config import settings

SENIOR_AGE = 60


@dataclass(frozen=True)
class Priority:
    score: int
    reasons: list[str]

    @property
    def summary(self) -> str:
        return " · ".join(self.reasons)


def inr(amount: int) -> str:
    """Indian digit grouping: 1234567 -> ₹12,34,567."""
    s = str(int(amount))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return "₹" + s


def deadline_for(fraud_time: datetime | None) -> datetime | None:
    if fraud_time is None:
        return None
    return _aware(fraud_time) + timedelta(minutes=settings.GOLDEN_HOUR_MINUTES)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _ago(minutes: float) -> str:
    if minutes < 60:
        return f"{int(minutes)} min"
    if minutes < 48 * 60:
        return f"{int(minutes // 60)} h"
    return f"{int(minutes // (24 * 60))} days"


def score(
    *,
    fraud_time: datetime | None,
    amount: int | None,
    victim_age: int | None = None,
    vulnerable: bool = False,
    ongoing_danger: bool = False,
    now: datetime | None = None,
) -> Priority:
    now = now or datetime.now(UTC)
    window = settings.GOLDEN_HOUR_MINUTES
    points, reasons = 0, []

    if fraud_time is None:
        points += 25
        reasons.append("fraud time unknown")
    else:
        left = (_aware(fraud_time) + timedelta(minutes=window) - now).total_seconds() / 60
        if left > 0:
            points += round(30 + 30 * (1 - min(left, window) / window))
            reasons.append(f"{max(1, int(left))} min left in golden hour")
        elif left > -(24 * 60 - window):
            points += 15
            reasons.append(f"golden hour passed {_ago(-left)} ago")
        else:
            points += 5
            reasons.append(f"fraud {_ago(window - left)} ago")

    if amount:
        points += 20 if amount >= 100_000 else 15 if amount >= 50_000 else 10 if amount >= 10_000 else 5
        reasons.append(inr(amount))

    if victim_age is not None and victim_age >= SENIOR_AGE:
        points += 10
        reasons.append(f"age {victim_age}")
    elif vulnerable:
        points += 10
        reasons.append("senior / elder mode")

    if ongoing_danger:
        points += 15
        reasons.append("money still going / scammer in contact")

    return Priority(score=min(100, points), reasons=reasons)
