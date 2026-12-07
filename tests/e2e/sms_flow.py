"""Browser test of the SMS chat box (/phone) against a running stack (not collected by pytest).

    python tests/e2e/sms_flow.py      # BASE_URL=http://localhost:3000

Flow: forward a fake-KYC SMS -> DANGER verdict -> details link opens the explanation; on another demo
number FRAUD -> YES -> guided questions (Hinglish answers) -> read-back -> 1 -> case -> "case received"
SMS -> STATUS; basic-phone skin. Fails on any JS error.
"""

import os
import re
import sys

from playwright.sync_api import sync_playwright

BASE = os.environ.get("BASE_URL", "http://localhost:3000")
SHOTS = os.environ.get("SCREENSHOT_DIR", "e2e-screenshots")


def last_reply(pg) -> str:
    return pg.locator("[data-testid=phone-thread] [data-dir=received]").last.inner_text()


RECEIVED = "[data-testid=phone-thread] [data-dir=received]"


def send(pg, text: str, expect: str, timeout: int = 30000) -> str:
    """Send one SMS and wait for a NEW reply containing `expect` (old thread messages don't count)."""
    before = pg.locator(RECEIVED).count()
    pg.fill("[data-testid=phone-input]", text)
    pg.click("[data-testid=phone-send]")
    pg.wait_for_function(
        """([sel, n, want]) => [...document.querySelectorAll(sel)].slice(n).some(e => e.innerText.includes(want))""",
        arg=[RECEIVED, before, expect],
        timeout=timeout,
    )
    return last_reply(pg)


def main() -> int:
    os.makedirs(SHOTS, exist_ok=True)
    with sync_playwright() as p:
        kwargs = {"executable_path": os.environ["CHROMIUM_PATH"]} if os.environ.get("CHROMIUM_PATH") else {}
        browser = p.chromium.launch(**kwargs)
        pg = browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))

        pg.goto(BASE + "/phone", wait_until="networkidle")
        pg.wait_for_selector("[data-testid=phone-smart]")
        pg.select_option("[data-testid=phone-number]", "+919000034567")
        pg.click("button:has-text('Forward a fake KYC SMS')")
        pg.wait_for_selector("[data-testid=phone-thread] [data-dir=received]:has-text('DANGER')", timeout=30000)
        pg.wait_for_selector("[data-testid=phone-thread]:has-text('automated assistant')")
        pg.screenshot(path=f"{SHOTS}/sms-1-verdict.png")
        href = pg.get_attribute("[data-testid=phone-details]", "href")
        assert re.search(r"#d=\d+-[0-9a-f]{10}$", href), href
        print("PASS fake KYC SMS -> DANGER verdict + details link")

        dp = browser.new_page(viewport={"width": 900, "height": 900})
        dp.on("pageerror", lambda e: errors.append(str(e)))
        dp.goto(href.replace("http://localhost:3000", BASE), wait_until="networkidle")
        dp.wait_for_selector("[data-testid=details-level]:has-text('Critical risk')", timeout=15000)
        dp.screenshot(path=f"{SHOTS}/sms-2-details.png", full_page=True)
        print("PASS details page opens without login")

        pg.select_option("[data-testid=phone-number]", "+919000023456")
        pg.wait_for_timeout(2500)  # let the thread of this number load
        send(pg, "STOP", "Stopped")  # start clean, so the test can be re-run on the same stack
        send(pg, "FRAUD", "Reply YES")
        send(pg, "YES", "How much money")
        send(pg, "bees hazar gaye", "When did it happen")
        send(pg, "10 min pehle", "12-digit UTR")
        send(pg, "UTR 4123 4567 8901", "Where did the money go")
        readback = send(pg, "fraud.er@ybl", "Please check")
        assert "Rs 20,000 (twenty thousand)" in readback, readback
        send(pg, "1", "received")
        status = send(pg, "STATUS", "with a responder")
        assert re.search(r"Case \d+: with a responder", status), status
        pg.screenshot(path=f"{SHOTS}/sms-3-fraud-dialog.png")
        print("PASS FRAUD -> guided questions -> read-back -> case -> STATUS")

        pg.click("[data-testid=phone-skin]")
        pg.wait_for_selector("[data-testid=phone-basic]:has-text('with a responder')")
        pg.click("[data-key='1']")
        assert "> 1_" in pg.inner_text("[data-testid=phone-basic]")
        pg.screenshot(path=f"{SHOTS}/sms-4-basic-phone.png")
        print("PASS basic-phone skin")
        browser.close()
    if errors:
        print("JS errors:", errors)
        return 1
    print("ALL SMS CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
