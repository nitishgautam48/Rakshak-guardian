"""Call 1930 without a softphone: a scripted test call through Asterisk and call control.

    docker compose --profile voice exec callcontrol python scripts/test_call.py

Places a call into extension 1930 through an Asterisk Local channel with the caller ID of softphone
1001 (demo number +91 90000 12345). The caller's side joins this script's own ARI app
("rakshak-test", deploy/asterisk/conf/extensions.conf), so the script can press keys on it. A test line
carries no audio, so the script answers with the keypad (the backup that always works), one key per
turn: it waits until the backend has handled the previous turn (it reads the call's requests in the
database) before pressing the next key, so slow voices or a model still loading do not break it.
Checks:
1. voice report: lost money (1), consent (1), the amount typed (20000#), the other questions answered
   with an unusable "1" (asked twice, then skipped), read-back confirmed (1) -> a case is created and
   its SMS (Hindi or English) is in the number's thread (needs SMS_SIMULATOR_ENABLED);
2. missed call: hang up while it rings -> "we missed your call" SMS.
Settings come from the environment (the callcontrol container has them): ARI_URL, ARI_USER,
ARI_PASSWORD, CALLCONTROL_API_URL, DATABASE_URL.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ARI_URL = os.environ.get("ARI_URL", "http://127.0.0.1:8088").rstrip("/")
AUTH = (os.environ.get("ARI_USER", "rakshak"), os.environ.get("ARI_PASSWORD", ""))
API = os.environ.get("CALLCONTROL_API_URL", "http://localhost:8000").rstrip("/")
PHONE = os.environ.get("TEST_PHONE", "+919000012345")
EXT = os.environ.get("TEST_EXTENSION", "1001")
APP = "rakshak-test"
TURN_TIMEOUT = float(os.environ.get("TEST_TURN_TIMEOUT", "90"))  # a model loading on the first call is slow
CASE_SMS = re.compile(r"(?:case|\u0915\u0947\u0938) \d{4,}")  # "case 4821" / Hindi "kes 4821"
MISSED_SMS = ("missed your call", "\u0915\u0949\u0932 \u091b\u0942\u091f \u0917\u0908")  # English / Hindi


def handled_turns(since_id: int) -> int | None:
    """Voice requests from the test number processed after `since_id` (None: no database access)."""
    try:
        from sqlalchemy import func, select

        from backend.database.session import SessionLocal
        from backend.models import ChannelRequest

        with SessionLocal() as db:
            return db.scalar(
                select(func.count()).where(
                    ChannelRequest.id > since_id, ChannelRequest.channel == "voice",
                    ChannelRequest.caller == PHONE, ChannelRequest.status != "received",
                )
            )  # fmt: skip
    except Exception:
        return None


def last_request_id() -> int:
    try:
        from sqlalchemy import func, select

        from backend.database.session import SessionLocal
        from backend.models import ChannelRequest

        with SessionLocal() as db:
            return db.scalar(select(func.max(ChannelRequest.id))) or 0
    except Exception:
        return 0


async def keep_app_registered(ready: asyncio.Event) -> None:
    from websockets.asyncio.client import connect

    url = ARI_URL.replace("http", "ws", 1) + f"/ari/events?app={APP}&api_key={quote(AUTH[0])}:{quote(AUTH[1])}"
    async with connect(url) as ws:
        ready.set()
        async for _ in ws:  # events are not needed, the connection just keeps the app registered
            pass


async def main() -> int:
    ari = httpx.AsyncClient(base_url=f"{ARI_URL}/ari", auth=AUTH, timeout=10)
    api = httpx.AsyncClient(base_url=API, timeout=10)
    ready = asyncio.Event()
    listener = asyncio.create_task(keep_app_registered(ready))
    await asyncio.wait_for(ready.wait(), 10)

    async def thread() -> list[str]:
        r = await api.get("/channels/sms/outbox", params={"caller": PHONE})
        r.raise_for_status()
        return [m["text"] for m in r.json()["messages"]]

    async def wait_turns(since: int, count: int) -> bool:
        """Until the backend has handled `count` turns of this call (fixed pause without the database)."""
        deadline = time.monotonic() + TURN_TIMEOUT
        while time.monotonic() < deadline:
            n = await asyncio.to_thread(handled_turns, since)
            if n is None:
                await asyncio.sleep(6)
                return True
            if n >= count:
                await asyncio.sleep(0.8)  # let call control start the next prompt
                return True
            await asyncio.sleep(0.5)
        return False

    async def call(ring: float) -> str:
        r = await ari.post("/channels", params={"endpoint": "Local/1930@rakshak", "context": "rakshak-test",
                                                 "extension": "hold", "priority": 1, "callerId": f"Test <{EXT}>"})  # fmt: skip
        r.raise_for_status()
        await asyncio.sleep(ring)
        return r.json()["id"]

    async def press(leg: str, digits: str) -> bool:
        r = await ari.post(f"/channels/{leg}/dtmf", params={"dtmf": digits, "between": 250, "duration": 150})
        if r.status_code == 404:  # the call has ended (e.g. after "your complaint is registered")
            return False
        r.raise_for_status()
        return True

    try:
        before = len(await thread())
        start = await asyncio.to_thread(last_request_id)
        print(f"Calling 1930 as extension {EXT} ({PHONE}) ...")
        leg = await call(ring=4)  # rings ~3 s, then the greeting
        if not await wait_turns(start, 1):
            print("FAIL the call was not answered (is call control running? docker compose logs callcontrol)")
            return 1
        turns = 1
        for keys in ["1", "1", "20000#"] + ["1"] * 12:  # lost money, yes, the amount, then "1" until the read-back
            if CASE_SMS.search(" ".join((await thread())[before:])) or not await press(leg, keys):
                break
            turns += 1
            if not await wait_turns(start, turns):
                print(f"FAIL no answer from the backend within {TURN_TIMEOUT:.0f} s (turn {turns})")
                break
        await asyncio.sleep(3)
        new = (await thread())[before:]
        await ari.delete(f"/channels/{leg}")
        received = [t for t in new if CASE_SMS.search(t)]
        if not received:
            print("FAIL no case SMS after the voice report. Thread:", new)
            return 1
        print("PASS voice report by keypad -> case + SMS:", received[0][:90])

        before = len(await thread())
        leg = await call(ring=1)
        await ari.delete(f"/channels/{leg}")  # hang up while it rings
        await asyncio.sleep(4)
        new = (await thread())[before:]
        if not any(m in t for t in new for m in MISSED_SMS):
            print("FAIL no missed-call SMS. Thread:", new)
            return 1
        print("PASS missed call -> SMS (a call-back is scheduled)")
        print("ALL TEST-CALL CHECKS PASSED")
        return 0
    finally:
        listener.cancel()
        await ari.aclose()
        await api.aclose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
