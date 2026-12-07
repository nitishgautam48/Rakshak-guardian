"""MOCK external services (synthetic data only, never real): NCRP complaint intake, bank hold, Chakshu.

The filing service calls these mocks in-process; the HTTP routes exist so the demo and tests can call
them directly. Each call waits a random time and fails with probability MOCK_FAILURE_RATE (503).
Responders and admins only, because submitted payloads contain names and phone numbers.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.api.deps import require_permission
from backend.integrations import mock_bank, mock_chakshu, mock_ncrp
from backend.integrations.base import MockRejected, MockUnavailable

router = APIRouter(prefix="/mock", tags=["Mock integrations"], dependencies=[Depends(require_permission("cases:read"))])


def _run(fn, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return fn(payload)
    except MockRejected as exc:
        raise HTTPException(422, {"errors": exc.errors}) from exc
    except MockUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.post("/ncrp/complaints", status_code=status.HTTP_201_CREATED)
def ncrp_complaint(payload: dict[str, Any]):
    return _run(mock_ncrp.submit, payload)


@router.get("/ncrp/complaints/{ack}")
def ncrp_lookup(ack: str):
    if ack not in mock_ncrp.COMPLAINTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown acknowledgement number")
    return mock_ncrp.COMPLAINTS[ack]


@router.post("/bank/hold", status_code=status.HTTP_201_CREATED)
def bank_hold(payload: dict[str, Any]):
    return _run(mock_bank.request_hold, payload)


@router.post("/chakshu/report", status_code=status.HTTP_201_CREATED)
def chakshu_report(payload: dict[str, Any]):
    return _run(mock_chakshu.report, payload)
