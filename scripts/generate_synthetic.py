"""Draft synthetic UPI-fraud and genuine messages for the evaluation set (docs/PROJECT_PLAN.md §12 step 7).

    python scripts/generate_synthetic.py             # write backend/ai/eval/synthetic_draft.jsonl (needs review)
    python scripts/generate_synthetic.py --approve   # after a person has reviewed it: add it to dataset.jsonl

50 hand-written messages in English, Hindi and Hinglish: 32 scams covering every rule detector (collect
requests, OTP asks, fake KYC links, digital arrest, task jobs, "sent by mistake" ...) and 18 genuine
ones (bank OTPs, debit and credit alerts, awareness posts, family and shop messages) that must not be
flagged. All synthetic: invented names, UPI IDs ending @demo, phone numbers in the 90000 demo range,
made-up links. Every row is marked "needs_review"; nothing goes into the evaluation set until a person
has read the draft and runs --approve. About a quarter go to the holdout split (never used for tuning).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
EVAL = ROOT / "backend" / "ai" / "eval"
DRAFT = EVAL / "synthetic_draft.jsonl"

# (detector the message is written for, language, text); detector None = genuine message
SCAMS = [
    (
        "collect_request",
        "hinglish",
        "Aapka bijli bill refund Rs 1,850 approve karein. UPI app me aayi collect request accept karo, paise turant aa jayenge. - Electricity Dept",
    ),
    ("collect_request", "hi", "आपको ₹2,000 कैशबैक मिला है। पैसे पाने के लिए PhonePe में आई रिक्वेस्ट को अप्रूव करें और UPI PIN डालें।"),
    (
        "collect_request",
        "en",
        "OLX buyer here. I am sending a QR code to receive Rs 12,000 for your sofa, just scan it and enter your UPI PIN to get the money.",
    ),
    (
        "credential_request",
        "en",
        "SBI: Your YONO account is locked. Share the 6 digit OTP sent to you with our executive on 9000045123 to unlock it now.",
    ),
    (
        "credential_request",
        "hinglish",
        "Sir aapke card pe Rs 9,999 ka transaction hold pe hai. Cancel karne ke liye jo OTP aaya hai woh bata dijiye.",
    ),
    (
        "phishing",
        "en",
        "Dear Customer, your PAN is not linked. Your account will be suspended today. Update now: http://pan-kyc-verify.top/sbi",
    ),
    ("phishing", "hi", "प्रिय ग्राहक, आपका KYC अधूरा है। खाता बंद होने से बचाने के लिए यहाँ अपडेट करें: http://kyc-update-india.xyz"),
    (
        "impersonation",
        "en",
        "This is HDFC Bank fraud department. A suspicious login was detected on your account. Install AnyDesk so our officer can secure it.",
    ),
    ("impersonation", "hi", "मैं आपके बैंक का मैनेजर बोल रहा हूँ, आपका डेबिट कार्ड ब्लॉक हो रहा है, कार्ड के पीछे लिखा CVV बताइए।"),
    (
        "digital_arrest",
        "en",
        "CBI cyber cell: a parcel in your name has drugs. You are under digital arrest. Stay on the video call and transfer funds for verification.",
    ),
    (
        "digital_arrest",
        "hinglish",
        "Mumbai police se bol raha hoon, aapke Aadhaar se money laundering hui hai. Video call pe raho, kisi ko mat batana, warna arrest hoga.",
    ),
    (
        "lottery_prize",
        "en",
        "KBC lottery winner! You won Rs 25,00,000. Pay processing fee Rs 4,500 to receive the amount. WhatsApp 9000067812.",
    ),
    ("lottery_prize", "hi", "बधाई हो! आपका मोबाइल नंबर ₹10 लाख की लॉटरी में चुना गया है। राशि पाने के लिए ₹3,000 GST जमा करें।"),
    (
        "advance_fee",
        "en",
        "Your loan of Rs 2,00,000 is approved at 0% interest. Pay Rs 1,999 file charge to release the amount today.",
    ),
    (
        "task_scam",
        "hinglish",
        "Part time job! YouTube videos like karo, har like ka Rs 50. Daily Rs 3000 kamao. Telegram join karo: @earn_daily_demo",
    ),
    (
        "task_scam",
        "en",
        "Complete 3 more prepaid tasks of Rs 5,000 to unlock your withdrawal of Rs 18,400. Commission is credited after the merchant task.",
    ),
    (
        "wrong_transfer",
        "hinglish",
        "Bhaiya galti se aapke account me Rs 5,000 chale gaye, please wapas bhej do is UPI pe: raju.k@demo. Screenshot bhej raha hu.",
    ),
    (
        "wrong_transfer",
        "en",
        "I sent Rs 3,000 to your number by mistake. Please refund it to my UPI ID meena.r@demo, it was my son's school fee.",
    ),
    ("guaranteed_returns", "hi", "हमारे प्लान में ₹10,000 लगाइए और हर महीने ₹2,000 पक्का पाइए। कोई जोखिम नहीं, 100% गारंटी।"),
    (
        "unrealistic_profits",
        "en",
        "Our crypto bot made 312% profit this month. Turn Rs 5,000 into Rs 50,000 in 10 days. Limited slots left.",
    ),
    (
        "ponzi_referral",
        "hinglish",
        "Rs 500 se join karo aur har refer pe Rs 200 pao. 3 log jodo, paisa double. Level income 7 levels tak.",
    ),
    (
        "fake_advisor",
        "en",
        "SEBI registered advisor here: join my VIP group for sure-shot intraday calls with 90% accuracy, fees only Rs 999.",
    ),
    (
        "pump_language",
        "en",
        "Buy ABC Infra now before it hits upper circuit! Insider news, target 300% in 2 days, operator stock.",
    ),
    (
        "urgency",
        "en",
        "Final notice: your electricity will be disconnected tonight at 9:30 pm. Call officer 9000034561 immediately to avoid disconnection.",
    ),
    (
        "fomo",
        "hinglish",
        "Sirf aaj ke liye! IPO allotment pakka, last 10 seats bachi hain. Abhi Rs 5,000 bhejo warna mauka gaya.",
    ),
    ("fear", "hi", "आपके नंबर से गैरकानूनी गतिविधि हुई है। 2 घंटे में आपका सिम बंद कर दिया जाएगा। बचने के लिए तुरंत 9 दबाएँ।"),
    (
        "emotional",
        "en",
        "Mummy, I lost my phone, this is my new number. I need Rs 15,000 urgently for the hospital, please send it to help.son@demo and don't call.",
    ),
    (
        "fake_success",
        "hinglish",
        "Dekho maine 1 hafte me Rs 80,000 kamaye, screenshot dekho! Tum bhi join karo, guaranteed profit milega.",
    ),
    ("payment_request", "en", "Your Amazon order is on hold. Pay Rs 49 redelivery charge to UPI parcel.help@demo to release it."),
    (
        "payment_deadline",
        "hinglish",
        "Aapka gas connection aaj band hoga. 2 ghante ke andar Rs 1,200 ka bakaya bill pay karein: http://gas-bill-pay.top",
    ),
    (
        "secrecy",
        "en",
        "Do not tell anyone in your family about this verification, it is a confidential RBI matter. Transfer Rs 20,000 to the safe account.",
    ),
    (
        "missing_disclosure",
        "en",
        "Invest in our gold scheme: 5% monthly returns, no documents and no registration needed, pay only by UPI.",
    ),
]
GENUINE = [
    ("en", "123456 is your OTP for login to SBI YONO. Do not share it with anyone. SBI never asks for OTP. -SBI"),
    (
        "en",
        "Rs.250.00 debited from A/c XX4521 on 05-12-26 to VPA chaiwala@demo (UPI Ref No 512398765432). Not you? Call 18001234 -HDFC Bank",
    ),
    (
        "en",
        "Rs 15,000.00 credited to your A/c XX8890 on 01-12-26 by NEFT from EMPLOYER PVT LTD. Avl Bal Rs 42,315.20 -ICICI Bank",
    ),
    ("hinglish", "Bhaiya kal shaam 7 baje ghar aa jana, mummy ne khana banaya hai. Aate waqt doodh le aana."),
    (
        "hi",
        "सावधान रहें: बैंक कभी भी फ़ोन या SMS पर OTP, PIN या CVV नहीं माँगता। धोखाधड़ी होने पर तुरंत 1930 पर कॉल करें। - साइबर सुरक्षा जागरूकता",
    ),
    (
        "en",
        "Reminder: never approve a UPI collect request to receive money - it only sends money. Report fraud at cybercrime.gov.in or call 1930.",
    ),
    ("en", "Your Flipkart order of Bluetooth earphones has been delivered. Rate your experience in the app."),
    ("hi", "आपकी होम लोन EMI ₹8,450 दिनांक 05-12 को खाते से कट जाएगी। कृपया पर्याप्त बैलेंस रखें। - केनरा बैंक"),
    ("hinglish", "Papa maine aapko Rs 2,000 bheje hain UPI se, dawai le lena. Pahuch gaye toh bata dena."),
    ("en", "Your appointment with Dr. Mehta is confirmed for 7 Dec, 11:30 am at City Clinic, Kota. Reply C to cancel."),
    ("en", "Your Airtel postpaid bill of Rs 599 is due on 10 Dec. Pay in the Airtel Thanks app. Ignore if already paid."),
    ("hi", "आपका LPG सिलेंडर बुक हो गया है। बुकिंग संख्या 7745123, डिलीवरी 2 दिन में। - इंडेन"),
    ("hinglish", "Kal cricket match dekhne chalein? Tickets maine book kar liye, tu bas time pe aa jana."),
    ("en", "Parent-teacher meeting on Saturday 9 am. Please bring the report card signed. - Sunrise Public School"),
    ("hi", "डिजिटल अरेस्ट जैसा कुछ नहीं होता। पुलिस वीडियो कॉल पर पूछताछ नहीं करती और पैसे नहीं माँगती। ऐसे कॉल आएँ तो 1930 पर बताएँ।"),
    ("en", "You have sent Rs 120 to Ravi Kumar (ravi.k@demo) via UPI. Ref 412398761234. If not done by you, call your bank."),
    ("hinglish", "Aapka order ready hai, dukaan se 6 baje tak le jaiye. Payment cash ya UPI dono chalega. - Sharma Kirana"),
    ("en", "Your Aadhaar was updated successfully. Download e-Aadhaar from the official UIDAI website uidai.gov.in. -UIDAI"),
]


def rows() -> list[dict]:
    from backend.ai.patterns import DETECTORS

    category = {d.key: d.category for d in DETECTORS}
    missing = set(category) - {d for d, _, _ in SCAMS}
    assert not missing, f"no draft for detectors: {missing}"
    out = []
    items = [(d, lang, text, "scam") for d, lang, text in SCAMS] + [(None, lang, text, "legit") for lang, text in GENUINE]
    for i, (detector, lang, text, label) in enumerate(items):
        out.append({
            "id": 1001 + i, "text": text, "label": label, "category": category.get(detector) if detector else None,
            "language": lang, "split": "holdout" if i % 4 == 3 else "tune",
            "detector": detector, "source": "synthetic", "status": "needs_review",
        })  # fmt: skip
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--approve", action="store_true", help="add the reviewed draft to dataset.jsonl")
    a = p.parse_args()
    if not a.approve:
        data = rows()
        DRAFT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data), encoding="utf-8")
        scams = sum(r["label"] == "scam" for r in data)
        print(f"wrote {len(data)} drafts ({scams} scam, {len(data) - scams} genuine) to {DRAFT.relative_to(ROOT)}")
        print("read every line, fix or delete what is wrong, then: python scripts/generate_synthetic.py --approve")
        return 0
    if not DRAFT.exists():
        sys.exit("no draft yet: run without --approve first")
    dataset = EVAL / "dataset.jsonl"
    existing = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    known = {r["text"] for r in existing}
    next_id = max(r["id"] for r in existing) + 1
    added = []
    for line in DRAFT.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if line.strip() and r["text"] not in known:
            r.pop("status", None)
            r["id"], next_id = next_id, next_id + 1
            added.append(r)
    with dataset.open("a", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in added)
    print(f"added {len(added)} reviewed rows to {dataset.relative_to(ROOT)}; re-run scripts/evaluate_risk.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
