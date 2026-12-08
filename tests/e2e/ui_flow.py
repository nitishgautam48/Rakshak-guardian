"""Browser end-to-end test of the web app against a running stack (not collected by pytest).

    pip install playwright && python -m playwright install chromium
    python tests/e2e/ui_flow.py            # BASE_URL=http://localhost:3000 MAILPIT_URL=http://localhost:8025

Flow: phone sign-up with privacy consent (OTP read from Mailpit, SMS_PROVIDER=email_bridge) -> dashboard ->
message scan with confidence + report-to-1930 sheet -> trusted contact -> Get Help -> voice navigation ->
family readiness -> link checker -> alerts -> Hindi interface -> responder desk approves the case. Safety habits and the learning centre are
disabled (step 1): the test checks they are gone. Fails on any JS error.
"""

import json
import os
import re
import sys
import time
import urllib.request

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

BASE = os.environ.get("BASE_URL", "http://localhost:3000")
MAILPIT = os.environ.get("MAILPIT_URL", "http://localhost:8025")
SHOTS = os.environ.get("SCREENSHOT_DIR", "e2e-screenshots")
PHONE = "98201" + str(int(time.time()))[-5:]


def mailpit_otp(phone: str) -> str:
    for _ in range(30):
        msgs = json.load(urllib.request.urlopen(f"{MAILPIT}/api/v1/messages"))["messages"]  # noqa: S310
        for m in msgs:
            if phone in m["Subject"] and "otp" in m["Subject"]:
                body = json.load(urllib.request.urlopen(f"{MAILPIT}/api/v1/message/{m['ID']}"))["Text"]  # noqa: S310
                return re.search(r"\b(\d{6})\b", body).group(1)
        time.sleep(1)
    raise SystemExit("OTP SMS not found in Mailpit")


def check_icons(pg, scope: str) -> None:
    """Every icon in scope must render as a glyph (a missing icon shows its name as wide text)."""
    bad = pg.evaluate(
        """s => [...document.querySelectorAll(s + ' i')].filter(i => i.offsetWidth > parseFloat(getComputedStyle(i).fontSize) * 1.5)
              .map(i => i.textContent)""",
        scope,
    )
    assert not bad, f"icons not in the font subset: {bad}"


def main() -> int:
    os.makedirs(SHOTS, exist_ok=True)
    with sync_playwright() as p:
        kwargs = {"executable_path": os.environ["CHROMIUM_PATH"]} if os.environ.get("CHROMIUM_PATH") else {}
        browser = p.chromium.launch(**kwargs)
        pg = browser.new_page(viewport={"width": 1366, "height": 900})
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))

        pg.goto(BASE, wait_until="networkidle")
        pg.click("button:has-text('Watch Demo')")  # narrated product story (captions-only without a voice)
        pg.wait_for_selector("[data-testid=story-slide]:has-text('Paste or upload the message')")
        check_icons(pg, "[data-testid=story-player]")
        for _ in range(7):
            pg.click("[data-testid=story-next]")
        pg.wait_for_selector("[data-testid=story-end]")
        hrefs = pg.eval_on_selector_all("[data-testid=story-end] a", "els => els.map(e => e.href)")
        assert len(hrefs) == 4 and all(h.startswith("https://") for h in hrefs), hrefs
        pg.screenshot(path=f"{SHOTS}/0-demo-story-end.png")
        pg.click("[data-testid=story-player] button[aria-label=Close]")
        print("PASS landing demo story + official links")
        foot = "[data-testid=footer-links]"
        pg.click(f"{foot} >> text=Privacy Policy")
        pg.wait_for_selector("[data-testid=consent-sheet]")
        pg.click("[data-testid=consent-sheet] button[aria-label=Close]")
        pg.click(f"{foot} >> text=Scam stories")  # the UPI collect-request story
        pg.wait_for_selector("[data-testid=story-slide]:has-text('You are selling something online')")
        pg.wait_for_selector("[data-testid=story-slide]:has-text('A request pops up')", timeout=15000)  # plays on its own
        pg.screenshot(path=f"{SHOTS}/0a-story.png")
        pg.click("[data-testid=story-play]")  # pause
        pg.wait_for_selector("[data-testid=story-play]:has-text('Play')")
        pg.click("[data-testid=story-player] button[aria-label=Close]")
        hrefs = pg.eval_on_selector_all(f"{foot} a", "els => els.map(e => e.getAttribute('href'))")
        assert "tel:1930" in hrefs and "https://cybercrime.gov.in" in hrefs, hrefs
        print("PASS footer links")
        pg.click("text=Get started")
        pg.fill("input[placeholder='Priya Sharma']", "Kamala Iyer")
        pg.select_option("select >> nth=0", "English")
        assert pg.locator("[data-testid=su-city]").count() == 0  # city list appears after a state is chosen
        pg.select_option("[data-testid=su-state]", "Tamil Nadu")
        pg.select_option("[data-testid=su-city]", "__other")
        pg.fill("[data-testid=su-city-other]", "Kumbakonam")  # a town not in the list
        pg.select_option("[data-testid=su-city]", "Chennai")
        assert pg.locator("[data-testid=su-city-other]").count() == 0
        pg.click("text=Senior Citizen")
        pg.fill("input[placeholder='98765 43210']", PHONE)
        pg.click("button:has-text('Send OTP')")
        pg.wait_for_selector("text=Please accept the privacy notice")  # consent is required
        pg.click("[data-testid=consent-toggle]")
        pg.click("button:has-text('Send OTP')")
        pg.wait_for_selector("text=Enter the 6-digit OTP")
        pg.fill("input[maxlength='6']", mailpit_otp("+91" + PHONE))
        pg.click("button:has-text('Verify & create account')")
        pg.wait_for_selector("text=/(Namaste|नमस्ते), Kamala/", timeout=20000)
        assert "Chennai" in pg.locator("header, aside").first.inner_text() or "Chennai" in pg.content()
        pg.wait_for_selector("[data-testid=golden-hour] a[href='tel:1930']")
        assert pg.inner_text("[data-testid=checks-total]") == "0"
        nav = pg.inner_text("aside")
        assert "Safety Habits" not in nav and "Learning Center" not in nav and "XP" not in pg.inner_text("main")
        check_icons(pg, "main")
        pg.screenshot(path=f"{SHOTS}/1-dashboard.png", full_page=True)
        print("PASS sign-up + dashboard (golden-hour card, no habits/learning/XP)")

        pg.click("aside >> text=Message Scanner")
        pg.click("button:has-text('Scan message')")
        if os.environ.get("SLOW_AI"):  # with a slow model, the rules result must appear first
            t0 = time.time()
            pg.wait_for_selector("text=AI is double-checking this result", timeout=3000)
            print(f"PASS instant rules result in {time.time() - t0:.1f}s while the AI runs")
            pg.screenshot(path=f"{SHOTS}/2a-quick.png", full_page=True)
        pg.wait_for_selector("text=/\\d+\\/100/", timeout=30000)
        pg.wait_for_selector("text=/Confidence: (high|medium|low)/")
        assert "1930" in pg.locator("[data-trust]").first.inner_text()
        og = pg.locator("[data-og]").first
        assert og.inner_text().strip() and og.locator("a").first.get_attribute("href").startswith("https://")
        pg.screenshot(path=f"{SHOTS}/2-message.png", full_page=True)
        print("PASS message scan + confidence + what the regulators say")

        pg.click("[data-testid=report-btn]")
        pg.wait_for_selector("[data-testid=report-summary]:has-text('verify.kyc@ybl')", timeout=15000)
        assert pg.get_attribute("[data-testid=report-sheet] a:has-text('1930')", "href") == "tel:1930"
        pg.screenshot(path=f"{SHOTS}/3-report.png")
        # Lost money: start a golden-hour case from the same sheet (step 3).
        pg.fill("[data-testid=case-amount]", "48000")
        pg.select_option("[data-testid=case-when]", "15")
        pg.fill("[data-testid=case-utr]", "412345678901")
        pg.fill("[data-testid=case-bank]", "Demo Bank")
        pg.click("[data-testid=case-submit]")
        pg.wait_for_selector("text=Please tick the consent box first.")  # consent is required
        pg.click("[data-testid=case-consent]")
        pg.click("[data-testid=case-submit]")
        pg.wait_for_selector("[data-testid=case-result]:has-text('Awaiting approval')", timeout=15000)
        case_no = re.search(r"Case (\d+)", pg.inner_text("[data-testid=case-result]")).group(1)
        pg.screenshot(path=f"{SHOTS}/3a-case.png")
        print("PASS victim started golden-hour case", case_no)
        pg.click("button:has-text('I have reported it')")
        pg.wait_for_selector("text=Thank you for reporting")
        print("PASS report-to-1930 sheet")

        pg.click("aside >> text=Elderly Protection")
        # The "Add" button of the Trusted Family card (not the first button anywhere whose text contains "add"),
        # clicked again if a slow first render swallowed the click (seen on CI runners).
        name_box = "input[placeholder='Name (e.g. Rahul Kulkarni)']"
        add_contact = pg.locator("div:has(> div:text-is('Trusted Family')) > button")
        add_contact.wait_for(timeout=15000)
        for _ in range(3):
            if pg.is_visible(name_box):
                break
            add_contact.click()
            try:
                pg.wait_for_selector(name_box, timeout=5000)
            except PlaywrightTimeout:
                continue
        pg.fill(name_box, "Rahul Iyer")
        pg.fill("input[placeholder='Relationship (e.g. Son)']", "Son")
        pg.fill("input[placeholder='Mobile number']", "9820144120")
        pg.click("text=Save contact")
        pg.wait_for_selector("text=Rahul Iyer")
        pg.click("button:has-text('Get Help')")
        pg.wait_for_selector("text=Help is on the way", timeout=20000)
        assert pg.get_attribute("a:has-text('Call Rahul')", "href") == "tel:+919820144120"
        print("PASS trusted contact + Get Help")

        pg.click("[data-toggle=voiceNav]")
        pg.wait_for_selector("[data-testid=voice-fab]")
        intent = pg.evaluate(
            """async () => { const fd = new FormData(); fd.append('text', 'इस संदेश की जाँच करो');
            const r = await fetch('/api/voice/command', {method: 'POST', body: fd,
              headers: {Authorization: 'Bearer ' + localStorage.getItem('sk_access')}}); return (await r.json()).intent; }"""
        )
        assert intent == "scan", intent
        link_intent = pg.evaluate(
            """async () => { const fd = new FormData(); fd.append('text', 'यह लिंक जाँचो');
            const r = await fetch('/api/voice/command', {method: 'POST', body: fd,
              headers: {Authorization: 'Bearer ' + localStorage.getItem('sk_access')}}); return (await r.json()).intent; }"""
        )
        assert link_intent == "link", link_intent
        print("PASS voice navigation button + commands:", intent, link_intent)

        pg.click("aside >> text=Family Readiness")
        pg.wait_for_selector("[data-ready-item=bank_account]")
        pg.click("[data-ready-item=bank_account] >> button:has-text('Added')")
        pg.wait_for_function("document.querySelector('[data-testid=ready-score]').innerText !== '0'")
        pg.screenshot(path=f"{SHOTS}/4-readiness.png", full_page=True)
        print("PASS family readiness:", pg.inner_text("[data-testid=ready-score]") + "%")

        pg.click("aside >> text=Link Checker")
        pg.fill("[data-testid=link-input]", "http://127.0.0.1/admin")  # private address: never fetched (SSRF guard)
        pg.click("[data-testid=link-check]")
        pg.wait_for_selector("[data-testid=link-verdict]", timeout=30000)
        assert "private network" in pg.inner_text("main")  # not opened, and the user is told why
        assert pg.locator("[data-testid=link-checks]").count() == 1
        print("PASS link checker refuses private addresses and explains why")

        pg.click("aside >> text=Dashboard")
        pg.wait_for_selector("[data-testid=checks-total]")
        pg.wait_for_function("(document.querySelector('[data-testid=checks-total]') || {}).innerText >= 2")
        assert "Recent checks" in pg.inner_text("main")
        pg.screenshot(path=f"{SHOTS}/1b-dashboard-after.png", full_page=True)
        print("PASS dashboard counts checks:", pg.inner_text("[data-testid=checks-total]"))

        pg.click("aside >> text=Safety Alerts")
        pg.wait_for_selector("text=/family has been alerted/i", timeout=10000)
        pg.screenshot(path=f"{SHOTS}/5-alerts.png", full_page=True)
        print("PASS alerts")

        pg.click("[data-nav=settings]")
        pg.click("button:has-text('हिन्दी · Hindi')")
        pg.wait_for_selector("[data-nav=settings]:has-text('सेटिंग्स')", timeout=10000)
        pg.click("[data-nav=ready]")
        pg.wait_for_selector("text=परिवार की तैयारी")
        pg.screenshot(path=f"{SHOTS}/6-hindi.png")
        pg.click("[data-nav=settings]")
        pg.click("button:has-text('English')")
        pg.wait_for_selector("[data-nav=settings]:has-text('Settings')", timeout=10000)
        print("PASS Hindi interface + back to English")
        assert pg.locator("aside [data-nav=desk]").count() == 0  # victims do not see the responder desk

        # Responder desk (step 3): the demo responder approves the victim's case.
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
        rp.wait_for_selector("[data-field=utr]:has-text('412345678901')")
        rp.wait_for_selector("[data-field=amount]:has-text('entered by victim')")
        rp.wait_for_selector("[data-msg=case_under_review]")  # opening the case tells the victim
        check_icons(rp, "main")
        rp.screenshot(path=f"{SHOTS}/8-desk.png", full_page=True)
        rp.click("[data-testid=desk-reject]")
        rp.wait_for_selector("text=Write a reason first.")  # reject needs a reason
        rp.fill("[data-testid=desk-note]", "UTR matches the bank SMS")
        rp.click("[data-testid=desk-approve]")
        rp.wait_for_selector("[data-testid=desk-filed]:has-text('MOCK-NCRP-')", timeout=20000)
        rp.wait_for_selector("[data-msg=case_filed]")
        rp.screenshot(path=f"{SHOTS}/9-desk-filed.png", full_page=True)
        subjects = [m["Subject"] for m in json.load(urllib.request.urlopen(f"{MAILPIT}/api/v1/messages"))["messages"]]  # noqa: S310
        assert any("case_filed" in x and PHONE in x for x in subjects), subjects[:5]
        print("PASS responder desk: open, approve, filed (mock NCRP) and victim SMS in Mailpit")
        browser.close()
    if errors:
        print("JS errors:", errors)
        return 1
    print("ALL UI CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
