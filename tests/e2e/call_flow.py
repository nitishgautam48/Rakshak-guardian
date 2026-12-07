"""Browser test of the failure paths on /phone (step 6) against a running stack (not collected by pytest).

    python tests/e2e/call_flow.py      # BASE_URL=http://localhost:3000

Uses the call simulator (the same call events Asterisk sends) and needs the Celery beat (or the dev
server's loop) for call-backs; with Docker the first call-back comes within ~30-60 s.
Flow: call -> "is this message real?" -> hang up -> forward the fake KYC SMS -> DANGER SMS + call-back
saying the verdict; call -> keypad 2 -> say a link -> read-back -> "yes" -> verdict on the call + SMS copy
-> "anything else?"; call -> "I lost money" -> advice + consent asked by voice;
missed call -> SMS + call-back; a call that ends before any choice -> call-back; an SMS report finished with the LLM off shows "rules only" on the
responder desk. Fails on any JS error.
"""

import json
import os
import sys
import urllib.request
import uuid

from playwright.sync_api import sync_playwright

BASE = os.environ.get("BASE_URL", "http://localhost:3000")
API = os.environ.get("API_URL", BASE + "/api")
SHOTS = os.environ.get("SCREENSHOT_DIR", "e2e-screenshots")
WAIT = int(os.environ.get("CALLBACK_WAIT_MS", "90000"))
THREAD = "[data-testid=phone-thread]"


def sms(phone: str, text: str) -> dict:
    body = json.dumps({"from": phone, "text": text, "message_id": f"e2e-{uuid.uuid4().hex}"}).encode()
    req = urllib.request.Request(API + "/channels/sms/inbound", data=body, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req))  # noqa: S310


def call_line(pg, text: str, timeout: int = 30000) -> None:
    pg.wait_for_selector(f"{THREAD} [data-dir=call]:has-text({text!r})", timeout=timeout)


def main() -> int:
    os.makedirs(SHOTS, exist_ok=True)
    with sync_playwright() as p:
        kwargs = {"executable_path": os.environ["CHROMIUM_PATH"]} if os.environ.get("CHROMIUM_PATH") else {}
        browser = p.chromium.launch(**kwargs)
        pg = browser.new_page(viewport={"width": 1280, "height": 1000})
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))

        pg.goto(BASE + "/phone", wait_until="networkidle")
        pg.select_option("[data-testid=phone-number]", "+919000034567")
        pg.wait_for_timeout(2500)
        before = pg.locator(f"{THREAD} [data-dir=call]:has-text('1930X called you')").count()

        # Path 2: call, press 2, hang up, forward the SMS -> verdict SMS + call-back with the verdict
        pg.click("[data-testid=call-start]")
        call_line(pg, "Please tell me, what happened?")  # no menu: the caller just talks
        pg.click("[data-testid=call-say-check]")
        call_line(pg, "forward it to 1930X")
        pg.click("[data-testid=call-hangup]")
        pg.wait_for_selector("[data-testid=call-status]:has-text('No call')")
        pg.click("button:has-text('Forward a fake KYC SMS')")
        pg.wait_for_selector(f"{THREAD} [data-dir=received]:has-text('DANGER')", timeout=30000)
        pg.wait_for_function(
            "([sel, n]) => [...document.querySelectorAll(sel)].filter(e => e.innerText.includes('1930X called you')).length > n",
            arg=[f"{THREAD} [data-dir=call]", before],
            timeout=WAIT,
        )
        last = pg.locator(f"{THREAD} [data-dir=call]:has-text('1930X called you')").last.inner_text()
        assert "result for the message you forwarded" in last and "Warning" in last, last
        pg.screenshot(path=f"{SHOTS}/call-1-path2-callback.png")
        print("PASS check a message on a call -> forwarded SMS -> DANGER SMS + call-back with the verdict")

        # Spoken link: read back, press 1, verdict spoken + SMS copy
        pg.click("[data-testid=call-start]")
        pg.wait_for_selector("[data-testid=call-status]:has-text('On a call')")
        pg.click("[data-testid=call-press-2]")
        pg.click("[data-testid=call-say-link]")
        call_line(pg, "I heard: s b i dash k y c dash u p d a t e dot x y z slash c l a i m")
        pg.click("[data-testid=call-say-yes]")
        call_line(pg, "This looks like a scam")
        call_line(pg, "anything else I can help you with")  # the conversation goes on
        pg.click("[data-testid=call-hangup]")
        pg.wait_for_selector("[data-testid=call-status]:has-text('No call')")
        print("PASS spoken link -> read-back -> yes -> verdict on the call + SMS copy -> anything else?")

        # Lost money, said in words: advice first, then consent asked by voice
        pg.click("[data-testid=call-start]")
        pg.wait_for_selector("[data-testid=call-status]:has-text('On a call')")
        pg.click("[data-testid=call-say-loss]")
        call_line(pg, "Shall I write down your complaint")
        pg.click("[data-testid=call-say-yes]")
        call_line(pg, "UTR")  # amount and time came from what they said: the next question is the UTR
        pg.click("[data-testid=call-hangup]")
        pg.wait_for_selector("[data-testid=call-status]:has-text('No call')")
        print("PASS 'I lost money' in words -> advice + consent by voice -> next question")

        # Missed call -> SMS now, call-back shortly
        pg.select_option("[data-testid=phone-number]", "+919000012345")
        pg.wait_for_timeout(2500)
        pg.click("[data-testid=call-missed]")
        pg.wait_for_selector(f"{THREAD} [data-dir=received]:has-text('we missed your call')", timeout=30000)
        call_line(pg, "You called us a moment ago", timeout=WAIT)
        pg.screenshot(path=f"{SHOTS}/call-2-missed-call.png")
        print("PASS missed call -> SMS + call-back")

        # Call that drops before the caller chooses anything -> call-back
        pg.click("[data-testid=call-start]")
        pg.wait_for_selector("[data-testid=call-status]:has-text('On a call')")
        pg.click("[data-testid=call-hangup]")
        call_line(pg, "Our call was cut off", timeout=WAIT)
        print("PASS call dropped before any choice -> call-back")

        # LLM off: an SMS report still becomes a case; the desk says the facts came from the rules only
        phone = "+9190000" + str(uuid.uuid4().int)[:5]
        for text in ("FRAUD", "YES", "Rs 5000 10 min ago UTR 412345678901 to a.b@ybl", "1"):
            sms(phone, text)
        case_no = sms(phone, "STATUS")["replies"][0].split(":")[0].split()[-1]
        rp = browser.new_page(viewport={"width": 1366, "height": 900})
        rp.on("pageerror", lambda e: errors.append(str(e)))
        rp.goto(BASE, wait_until="networkidle")
        rp.click("button:has-text('Log in')")
        rp.click("button:has-text('Email')")
        rp.fill("input[placeholder='priya@example.com']", os.environ.get("RESPONDER_EMAIL", "responder@example.com"))
        rp.fill("input[type=password]", os.environ.get("RESPONDER_PASSWORD", "ChangeMe123"))
        rp.click("button:has-text('Log in') >> nth=-1")
        rp.click("aside [data-nav=desk]", timeout=20000)
        rp.click(f"[data-case='{case_no}']", timeout=15000)
        if os.environ.get("EXPECT_LLM", "off") == "off":
            rp.wait_for_selector("[data-testid=desk-rules-only]")
        rp.screenshot(path=f"{SHOTS}/call-3-desk-rules-only.png", full_page=True)
        print(f"PASS SMS case {case_no} on the desk (rules-only note when the LLM is off)")
        browser.close()
    if errors:
        print("JS errors:", errors)
        return 1
    print("ALL CALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
