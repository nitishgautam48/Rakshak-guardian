"""Pull case facts out of a short free-text answer (SMS now, voice transcripts later).

Rules first (docs/PROJECT_PLAN.md §9: the LLM may extract, code always validates): amounts with
digits, "20k", "1.5 lakh" or Hindi / Hinglish number words ("बीस हज़ार", "dedh lakh"); times
("10 min pehle", "आधा घंटा पहले", "2:30 baje", "yesterday"); the 12-digit UTR; UPI IDs; Indian
mobile numbers; common banks and payment apps; yes / no / skip in all 12 languages; and "danger"
phrases (the scammer is still on the line). Works on the raw text in memory: callers store only the
masked text (masking would hide a UTR, which looks like an Aadhaar number).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

IST = timedelta(hours=5, minutes=30)
INDIC = "\u0900-\u0dff"  # Devanagari ... Malayalam, including vowel signs (which are not \\w)

HI_NUMBERS = (
    "एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस "
    "इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस "
    "छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस "
    "अड़तालीस उनचास पचास इक्यावन बावन तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ "
    "तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर "
    "सतहत्तर अठहत्तर उनासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे "
    "इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()
HI_NUMBERS = [unicodedata.normalize("NFC", w) for w in HI_NUMBERS]
WORD_VALUES: dict[str, float] = {w: i + 1 for i, w in enumerate(HI_NUMBERS)}
WORD_VALUES |= {"पांच": 5, "छः": 6, "छे": 6, "डेढ़": 1.5, "ढाई": 2.5, "सवा": 1.25}
WORD_VALUES |= {  # Hinglish (Latin script)
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6, "saat": 7,
    "aath": 8, "nau": 9, "das": 10, "dus": 10, "gyarah": 11, "barah": 12, "pandrah": 15, "bees": 20, "pachees": 25,
    "pachis": 25, "tees": 30, "chalis": 40, "chalees": 40, "pachas": 50, "pachaas": 50, "saath": 60, "sattar": 70,
    "assi": 80, "nabbe": 90, "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "fifteen": 15, "twenty": 20, "twenty-five": 25, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip
MULTIPLIERS = {
    "k": 1_000, "hazar": 1_000, "hazaar": 1_000, "hajar": 1_000, "thousand": 1_000, "हज़ार": 1_000, "हजार": 1_000,
    "lakh": 100_000, "lac": 100_000, "lakhs": 100_000, "लाख": 100_000, "crore": 10_000_000, "करोड़": 10_000_000,
    "sau": 100, "hundred": 100, "सौ": 100,
}  # fmt: skip
WORD_VALUES = {unicodedata.normalize("NFC", k): v for k, v in WORD_VALUES.items()}
MULTIPLIERS = {unicodedata.normalize("NFC", k): v for k, v in MULTIPLIERS.items()}
CURRENCY = r"(?:rs\.?|inr|₹|rupees?|rupay[ea]?|रु\.?|रुपये|रुपए|रूपये)"

UTR = re.compile(r"(?<!\d)(\d{4}\s?\d{4}\s?\d{4})(?!\d)")
UPI = re.compile(r"(?<![\w.])([\w.\-]{2,64}@[a-zA-Z]{2,20})(?!\w|\.\w)")  # "…@ybl." at a sentence end is fine
MOBILE = re.compile(r"(?<![\d+])(?:\+?91[\s-]?|0)?([6-9]\d{4}[\s-]?\d{5})(?!\d)")
BANKS = {
    "sbi": "SBI", "state bank": "SBI", "hdfc": "HDFC Bank", "icici": "ICICI Bank", "axis": "Axis Bank",
    "kotak": "Kotak Mahindra Bank", "pnb": "Punjab National Bank", "punjab national": "Punjab National Bank",
    "bank of baroda": "Bank of Baroda", "bob": "Bank of Baroda", "canara": "Canara Bank", "union bank": "Union Bank",
    "idfc": "IDFC First Bank", "yes bank": "Yes Bank", "indusind": "IndusInd Bank", "indian bank": "Indian Bank",
    "bank of india": "Bank of India", "central bank": "Central Bank of India", "uco": "UCO Bank",
    "paytm": "Paytm", "phonepe": "PhonePe", "phone pe": "PhonePe", "google pay": "Google Pay", "gpay": "Google Pay",
    "bhim": "BHIM", "amazon pay": "Amazon Pay", "airtel": "Airtel Payments Bank", "post office": "India Post",
    "एसबीआई": "SBI", "स्टेट बैंक": "SBI", "फोनपे": "PhonePe", "पेटीएम": "Paytm", "गूगल पे": "Google Pay",
}  # fmt: skip

YES = {"yes", "y", "yeah", "yep", "ok", "okay", "haan", "han", "haa", "ha", "ji", "sahi", "correct", "theek", "1",
       "हाँ", "हां", "हा", "जी", "सही", "होय", "हो", "હા", "ஆம்", "ஆமாம்", "হ্যাঁ", "হয়", "అవును", "ಹೌದು", "അതെ",
       "ശരി", "ਹਾਂ", "ହଁ"}  # fmt: skip
NO = {"no", "n", "nope", "nahi", "nahin", "nai", "na", "galat", "wrong", "2", "नहीं", "नही", "ना", "गलत", "नाही",
      "ના", "இல்லை", "না", "নহয়", "కాదు", "ಇಲ್ಲ", "അല്ല", "ਨਹੀਂ", "ନା"}  # fmt: skip
SKIP = ("skip", "pata nahi", "pta nahi", "nahi pata", "don't know", "dont know", "do not know", "no idea", "nahi hai",
        "nahin hai", "nahi mila", "don't have", "dont have", "do not have", "not with me", "yaad nahi", "नहीं है",
        "नहीं मिला", "याद नहीं",
        "पता नहीं", "मालूम नहीं", "माहीत नाही", "ખબર નથી", "தெரியாது", "জানি না", "తెలియదు", "ಗೊತ್ತಿಲ್ಲ",
        "അറിയില്ല", "ਪਤਾ ਨਹੀਂ", "ଜାଣି ନାହିଁ", "নাজানো")  # fmt: skip
DANGER = re.compile(
    r"still on (the )?(line|call|phone)|on (the )?call now|abhi bhi (call|phone)|call (pe|par) hai|phone (pe|par) hai|"
    r"screen ?shar|anydesk|any desk|teamviewer|quick ?support|money (is )?still (going|being)|still (debiting|deducting)|"
    r"paise? (kat|ja) rahe|paisa (kat|ja) raha|otp ma+n?g|"
    r"अभी भी (कॉल|फ़ोन|फोन)|(कॉल|फ़ोन|फोन) पर है|पैसे (कट|जा) रहे|ओटीपी माँग|OTP माँग|OTP मांग|स्क्रीन शेयर",
    re.IGNORECASE,
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text or "").strip().lower())


# Natural phrases ("haan ji, likh lijiye", "nahi chahiye", "galat hai"). NO is checked first, so "sahi nahi
# hai" is a no. Matched on words, after the nukta is dropped (ज़रूर -> जरूर).
NO_PHRASE = re.compile(
    r"\b(?:nahi|nahin|nai|na|no|mat|not)\b.{0,12}\b(?:chahiye|karo|kijiye|karna|now|thanks|sahi|theek|right|correct)\b|"
    r"\b(?:sahi|theek|thik|right|correct)\b.{0,6}\b(?:nahi|nahin|nai|not)\b|\b(?:galat|wrong|incorrect)\b|\brehne do\b|"
    r"\bno,? thanks?\b|\bnot now\b|\bdon'?t\b|"
    r"नहीं चाहिए|मत (?:करो|कीजिए)|रहने दो|गलत|सही नहीं|ठीक नहीं|नहीं,? धन्यवाद",
    re.IGNORECASE,
)
YES_PHRASE = re.compile(
    r"\b(?:haan|han|haa|ha|ji|yes|yeah|yep|ok|okay|sure)\b.{0,8}\b(?:ji|haan|sahi|please|kar|likh|bilkul|correct|right)\w*|"
    r"\b(?:bilkul|zaroor|jaroor|jarur|zarur|of course|go ahead|please do|yes please|sure|theek hai|thik hai|sahi hai|"
    r"kar do|kar dijiye|kar dijie|likh lo|likh lijiye|likh dijiye|correct|that'?s right|right)\b|"
    r"हाँ जी|हां जी|जी हाँ|जी हां|बिल्कुल|बिलकुल|जरूर|ठीक है|सही है|कर दो|कर दीजिए|लिख लो|लिख लीजिए|लिख दीजिए",
    re.IGNORECASE,
)


# A word, including the vowel signs of Indian scripts (Python's \w leaves them out, so a Hindi "haan" came out
# as one letter), but not the danda that ends a Hindi sentence (speech-to-text writes one after "haan").
WORD = re.compile(r"(?:[\w']|[\u0900-\u0963\u0966-\u0d7f])+")
END_MARKS = " .,!?\u0964\u0965"  # danda, double danda


def answer_yes_no(text: str) -> bool | None:
    t = _norm(text).replace("\u093c", "").strip(END_MARKS)
    words = WORD.findall(t)
    if not words or len(words) > 8:
        return None
    if NO_PHRASE.search(t):
        return False
    if YES_PHRASE.search(t):
        return True
    if len(words) > 4:
        return None
    first = words[0]
    if first in YES or t in YES:
        return True
    if first in NO or t in NO:
        return False
    return None


def wants_skip(text: str) -> bool:
    t = _norm(text)
    return any(s in t for s in SKIP)


def danger(text: str) -> bool:
    return bool(DANGER.search(text or ""))


# ------------------------------------------------------------------ individual facts
def _num(s: str) -> float | None:
    s = s.replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return WORD_VALUES.get(s)


def amount(text: str, bare_ok: bool = False) -> int | None:
    """Rupees. `bare_ok` accepts a plain number (when the question was "how much?")."""
    t = _norm(text)
    t_wo = UTR.sub(" ", MOBILE.sub(" ", t))  # never read a UTR or a phone number as an amount
    t_wo = re.sub(r"\b\d{1,2}[:.]\d{2}\b|\b\d{1,2}\s*(am|pm|baje|बजे)\b", " ", t_wo)  # nor a clock time
    t_wo = re.sub(r"\b\d+\s*(min\w*|मिनट|ghant\w*|घंट\w*|hour\w*|hr\w*|din|दिन|days?)\b", " ", t_wo)  # nor a duration
    word = rf"([\d,]+(?:\.\d+)?|[^\W\d_][\w{INDIC}\-]*)"
    mult = "|".join(sorted(map(re.escape, MULTIPLIERS), key=len, reverse=True))
    for pattern in (
        rf"{CURRENCY}\s*{word}\s*({mult})?",  # Rs 20,000 / ₹ 2 lakh / rs bees hazar
        rf"{word}\s*({mult})\b\s*(?:{CURRENCY})?",  # 20 hazar / बीस हज़ार / 1.5 lakh / 20k
        rf"([\d,]+(?:\.\d+)?)\s*(?:{CURRENCY}|/-)",  # 20000 rupees / 20000/-
        r"(\d{1,3}(?:,\d{2,3})+|\d{3,9})\s*(?:kat|kaat|cut|debit|deduct|chale|chala|gaye|gaya|gye|nikal|ud gaye|"
        r"le liye|le liya|le gaye|le gaya|le lie|thag liye|loot liye|doob gaye|dub gaye|ganwa diye|bhej diye|de diye|"
        r"कट|चले|चला|गए|गया|निकल|ले लिए|ले लिया|ठग लिए|डूब)",  # "20000 kat gaye", "7000 le liye": a number, then "taken"
        r"(?:lost|paid|sent|transferred|gave|debited|deducted|took|stole|cheated (?:me )?(?:of|out of)|"
        r"bheje|bhej diye|bhare|bhar diye|chuka diye)\s+(?:(?:rs\.?|inr|₹)\s*)?(\d{1,3}(?:,\d{2,3})+|\d{3,9})\b",
        # "I paid 50000", "lost 20000 on PhonePe", "sent 15,000 to them": "taken" words, then a number
    ):
        for m in re.finditer(pattern, t_wo):
            base = _num(m.group(1))
            if base is None:
                continue
            factor = MULTIPLIERS.get(m.group(2), 1) if m.lastindex and m.lastindex >= 2 and m.group(2) else 1
            value = int(round(base * factor))
            if 0 < value <= 10_000_000_000:
                return value
    if bare_ok:
        m = re.search(r"(?<![\d.])(\d{1,3}(?:,\d{2,3})+|\d{2,9})(?![\d.:])", t_wo)
        if m:
            return int(m.group(1).replace(",", ""))
    return None


def fraud_time(text: str, now: datetime | None = None) -> datetime | None:
    now = now or datetime.now(UTC)
    t = _norm(text)
    m = re.search(rf"(\d+|[^\W\d_][\w{INDIC}]*)\s*(min|mins|minute|minutes|minat|मिनट)", t)
    if m and _num(m.group(1)) is not None:
        return now - timedelta(minutes=_num(m.group(1)))
    m = re.search(rf"(\d+(?:\.\d+)?|[^\W\d_][\w{INDIC}]*)\s*(hour|hours|hr|hrs|ghante|ghanta|ghanton|घंटे|घंटा)", t)
    if m and _num(m.group(1)) is not None:
        return now - timedelta(hours=_num(m.group(1)))
    if re.search(r"half an hour|aadha ghant|adha ghant|आधा घंट|आधे घंट", t):
        return now - timedelta(minutes=30)
    if re.search(r"just now|abhi abhi|अभी अभी|अभी-अभी|right now", t):
        return now - timedelta(minutes=2)
    m = re.search(r"\b(\d{1,2})[:.](\d{2})\s*(am|pm|baje|बजे)?", t) or re.search(r"\b(\d{1,2})\s*(am|pm|baje|बजे)\b", t)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2)) if m.lastindex and m.lastindex >= 2 and (m.group(2) or "").isdigit() else 0
        suffix = m.group(m.lastindex) if m.lastindex else None
        if suffix == "pm" and hour < 12:
            hour += 12
        if suffix == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            return None
        local = (now + IST).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if local > now + IST + timedelta(minutes=5):
            if suffix in (None, "baje", "बजे") and hour < 12 and local - timedelta(hours=12) <= now + IST:
                local -= timedelta(hours=12)  # "2:30 baje" in the evening means 14:30
            else:
                local -= timedelta(days=1)
        return local - IST
    if re.search(r"\byesterday\b|\bkal\b|\bकल\b", t):
        return now - timedelta(days=1)
    return None


def utr(text: str) -> str | None:
    m = UTR.search(text or "")
    return re.sub(r"\s", "", m.group(1)) if m else None


def upi(text: str) -> str | None:
    m = UPI.search(text or "")
    return m.group(1).lower() if m else None


def phones(text: str, exclude: str | None = None) -> list[str]:
    own = (exclude or "")[-10:]
    out = []
    for m in MOBILE.finditer(text or ""):
        digits = re.sub(r"\D", "", m.group(1))
        if digits != own:
            out.append("+91" + digits)
    return out


def bank(text: str) -> str | None:
    t = _norm(text)
    for key in sorted(BANKS, key=len, reverse=True):
        if re.search(rf"(?<![\w]){re.escape(key)}(?![\w])", t):
            return BANKS[key]
    return None


def facts(text: str, *, asking: str | None = None, caller: str | None = None, now: datetime | None = None) -> dict:
    """Every fact found in one message. `asking` = the field the last question was about."""
    out: dict[str, Any] = {}
    raw = text or ""
    if (u := utr(raw)) is not None:
        out["utr"] = u
    if (a := amount(raw, bare_ok=asking == "amount")) is not None:
        out["amount"] = a
    if (when := fraud_time(raw, now)) is not None:
        out["fraud_time"] = when
    if (v := upi(raw)) is not None:
        out["scammer_upi"] = v
    if found := phones(raw, exclude=caller):
        out["scammer_phone"] = found[0]
    if (b := bank(raw)) is not None:
        out["bank"] = b
    if danger(raw):
        out["ongoing_danger"] = True
    return out


# ------------------------------------------------------------------ reading numbers back
EN_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
EN_TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()


def _en_99(n: int) -> str:
    return EN_ONES[n] if n < 20 else EN_TENS[n // 10] + ("-" + EN_ONES[n % 10] if n % 10 else "")


def _hi_99(n: int) -> str:
    return HI_NUMBERS[n - 1] if n else ""


def words(amount: int, language: str) -> str | None:
    """Indian-system words for an amount (lakh / crore): English and Hindi; None for other languages."""
    if language not in ("en", "hi") or not 0 < amount < 1_000_000_000:
        return None
    small = _hi_99 if language == "hi" else _en_99
    names = (
        [(10_000_000, "करोड़"), (100_000, "लाख"), (1_000, "हज़ार"), (100, "सौ")]
        if language == "hi"
        else [(10_000_000, "crore"), (100_000, "lakh"), (1_000, "thousand"), (100, "hundred")]
    )
    parts, rest = [], amount
    for unit, name in names:
        if rest >= unit:
            parts.append(f"{small(rest // unit)} {name}")
            rest %= unit
    if rest:
        parts.append(small(rest))
    return " ".join(parts)
