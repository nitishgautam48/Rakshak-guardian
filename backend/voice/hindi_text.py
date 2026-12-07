"""Text for the Hindi voice: no English letters left for it to guess at.

XTTS-v2 speaking Hindi reads Latin letters badly: "OTP या PIN", a UPI ID or an English sentence inside a
Hindi line came out as a garbled mix of Hindi and English that callers could not follow. So, before a
Hindi line is spoken:
- a whole English sentence ("For English, please speak in English.") is split off and spoken by the same
  voice in English (split_languages);
- inside Hindi sentences, known words are written in Devanagari (OTP -> ओटीपी, link -> लिंक), other
  capitals are read letter by letter (SBI -> एस बी आई), symbols by name (@ -> एट), and any other Latin word
  (a name in a UPI ID) is written out phonetically (ramesh -> रमेश) (for_voice).

looks_hinglish() also tells romanised Hindi ("mere paise kat gaye") apart from English, so a caller speaking
Hinglish is not switched to English replies.
"""

from __future__ import annotations

import re

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN_WORD = re.compile(r"[A-Za-z]+")

LETTERS = dict(zip(
    "abcdefghijklmnopqrstuvwxyz",
    "ए बी सी डी ई एफ़ जी एच आई जे के एल एम एन ओ पी क्यू आर एस टी यू वी डब्ल्यू एक्स वाई ज़ेड".split(),
    strict=True,
))  # fmt: skip

# Words a caller or a line is likely to contain, as Hindi speakers say them.
WORDS = {
    "otp": "ओटीपी", "pin": "पिन", "upi": "यूपीआई", "utr": "यूटीआर", "sms": "एसएमएस", "id": "आईडी",
    "atm": "एटीएम", "kyc": "केवाईसी", "cvv": "सीवीवी", "qr": "क्यूआर", "apk": "एपीके", "sim": "सिम",
    "ok": "ओके", "app": "ऐप", "apps": "ऐप्स", "link": "लिंक", "bank": "बैंक", "online": "ऑनलाइन",
    "account": "अकाउंट", "card": "कार्ड", "call": "कॉल", "email": "ईमेल", "mail": "मेल", "code": "कोड",
    "paytm": "पेटीएम", "phonepe": "फ़ोनपे", "gpay": "जीपे", "google": "गूगल", "pay": "पे",
    "bhim": "भीम", "whatsapp": "व्हाट्सऐप", "telegram": "टेलीग्राम", "instagram": "इंस्टाग्राम",
    "facebook": "फ़ेसबुक", "youtube": "यूट्यूब", "amazon": "अमेज़न", "flipkart": "फ़्लिपकार्ट",
    "anydesk": "एनीडेस्क", "teamviewer": "टीमव्यूअर", "customer": "कस्टमर", "care": "केयर",
    "police": "पुलिस", "cbi": "सीबीआई", "courier": "कूरियर", "fedex": "फ़ेडेक्स", "loan": "लोन",
    "job": "जॉब", "task": "टास्क", "refund": "रिफ़ंड", "bill": "बिल", "case": "केस", "net": "नेट",
    "banking": "बैंकिंग", "credit": "क्रेडिट", "debit": "डेबिट", "wallet": "वॉलेट", "number": "नंबर",
    "rakshak": "रक्षक", "guardian": "गार्डियन", "ybl": "वाई बी एल", "ibl": "आई बी एल", "axl": "ए एक्स एल",
    "okaxis": "ओके ऐक्सिस", "oksbi": "ओके एस बी आई", "okhdfcbank": "ओके एच डी एफ़ सी बैंक",
    "okicici": "ओके आई सी आई सी आई", "upi.": "यूपीआई", "www": "डब्ल्यू डब्ल्यू डब्ल्यू", "com": "कॉम",
    "http": "एच टी टी पी", "https": "एच टी टी पी एस", "in": "इन", "at": "एट", "dot": "डॉट",
}  # fmt: skip

SYMBOLS = {
    "@": " एट ", "/": " स्लैश ", "_": " अंडरस्कोर ", "#": " हैश ", "*": " स्टार ", "%": " प्रतिशत ",
    "&": " और ", "+": " प्लस ", "→": ", ", "=": " ",
}  # fmt: skip

# Romanised Hindi words that are not English words: two of them mean the sentence is Hinglish.
HINGLISH = set(
    "hai hain haan han nahi nahin nhi mera meri mere mujhe maine humne hamara aap aapka aapki aapko apna "
    "apne kya kyun kyon kaise kahan kaha kab kitna kitne kitni paisa paise paisey rupaye rupay rupiya gaya "
    "gaye gayi gya gye kat kata kate kati katt liya liye diya diye bheja bheje bheji bhej wala wale wali "
    "ke ka ki ko se aur lekin abhi bhi kuch koi hua hui hue raha rahe rahi tha thi bola boli bataya "
    "batao bataiye chahiye karo kiya kijiye karna karke ji accha acha achha theek thik bhai beta "
    "hazaar hazar lakh mein mai yeh ye woh wo unhone usne jab tab phir fir sab".split()
)  # fmt: skip


def _hinglish_hits(text: str) -> tuple[int, int]:
    words = re.findall(r"[a-z]+", (text or "").lower())
    return sum(w in HINGLISH for w in words), len(words)


def looks_hinglish(text: str) -> bool:
    """Hindi written in Latin letters ("mere account se 5000 kat gaye"), not English."""
    hits, total = _hinglish_hits(text)
    return hits >= 2 or (total and hits / total >= 0.3)


# Everyday English words: a caller switching to English uses some of them, a dictated UPI ID or link does not.
ENGLISH = set(
    "i i'm my me we our you your he she they it is was were am are be been have has had do did does not "
    "the a an to from of for in on at with and but or this that what how why when where who please "
    "money someone somebody someone's lost sent paid got called told asked said yes no yeah okay want need "
    "help can could would will should".split()
)  # fmt: skip


def looks_english(text: str) -> bool:
    """English sentences, not Hinglish and not just a dictated ID ("ramesh at ybl dot com")."""
    words = re.findall(r"[a-z']+", (text or "").lower())
    return not looks_hinglish(text) and sum(w in ENGLISH for w in words) >= 2


def is_english(sentence: str) -> bool:
    """A sentence to say in English: no Devanagari, at least three English words, not Hinglish."""
    if DEVANAGARI.search(sentence):
        return False
    return len(LATIN_WORD.findall(sentence)) >= 3 and not looks_hinglish(sentence)


def split_languages(text: str) -> list[tuple[str, str]]:
    """[(language, text)]: English sentences apart from the Hindi around them, neighbours joined."""
    runs: list[tuple[str, str]] = []
    for sentence in re.split(r"(?<=[।.!?])\s+", (text or "").strip()):
        if not sentence:
            continue
        lang = "en" if is_english(sentence) else "hi"
        if runs and runs[-1][0] == lang:
            runs[-1] = (lang, f"{runs[-1][1]} {sentence}")
        else:
            runs.append((lang, sentence))
    return runs


# ------------------------------------------------------------------ romanised word -> Devanagari
_CONSONANTS = {
    "chh": "छ", "kh": "ख", "gh": "घ", "ch": "च", "jh": "झ", "th": "थ", "dh": "ध", "ph": "फ", "bh": "भ",
    "sh": "श", "k": "क", "g": "ग", "c": "क", "j": "ज", "t": "त", "d": "द", "n": "न", "p": "प", "b": "ब",
    "m": "म", "y": "य", "r": "र", "l": "ल", "v": "व", "w": "व", "s": "स", "h": "ह", "f": "फ़", "z": "ज़",
    "q": "क", "x": "क्स",
}  # fmt: skip
_VOWELS = {  # (on its own, after a consonant)
    "aa": ("आ", "ा"), "ai": ("ऐ", "ै"), "au": ("औ", "ौ"), "ee": ("ई", "ी"), "ii": ("ई", "ी"),
    "oo": ("ऊ", "ू"), "uu": ("ऊ", "ू"), "a": ("अ", ""), "i": ("इ", "ि"), "u": ("उ", "ु"), "e": ("ए", "े"),
    "o": ("ओ", "ो"),
}  # fmt: skip


def _take(word: str, i: int, table: dict) -> str | None:
    for size in (3, 2, 1):
        if word[i : i + size] in table:
            return word[i : i + size]
    return None


def phonetic(word: str) -> str:
    """A romanised (mostly Indian) word in Devanagari: ramesh -> रमेश, priya -> प्रिया, dutta -> दुत्ता."""
    w, out, i = word.lower(), [], 0
    while i < len(w):
        cons = _take(w, i, _CONSONANTS)
        if cons:
            out.append(_CONSONANTS[cons])
            i += len(cons)
            vowel = _take(w, i, _VOWELS)
            if vowel:
                last = i + len(vowel) == len(w)
                out.append("ा" if vowel == "a" and last and len(w) > 2 else _VOWELS[vowel][1])
                i += len(vowel)
            elif i < len(w) and _take(w, i, _CONSONANTS):
                out.append("्")  # two consonants together: प्र, त्त
            continue
        vowel = _take(w, i, _VOWELS)
        if vowel:
            out.append(_VOWELS[vowel][0])
            i += len(vowel)
        else:
            i += 1
    return "".join(out)


def _word(m: re.Match) -> str:
    token = m.group(0)
    low = token.lower()
    if low in WORDS:
        return WORDS[low]
    if len(token) == 1 or (token.isupper() and len(token) <= 6) or not re.search(r"[aeiou]", low):
        return " ".join(LETTERS[c] for c in low)  # SBI, HDFC, a single letter, "ybl"
    if token[0].isupper() and token[1:].isupper():
        return " ".join(LETTERS[c] for c in low)
    return phonetic(token)


def for_voice(text: str) -> str:
    """A Hindi line ready for the Hindi voice: numbers as words, then no Latin letters or symbols left."""
    from backend.voice.tts import speakable

    text = speakable(text, "hi")
    text = re.sub(r"(?<=[A-Za-z0-9ऀ-ॿ])\.(?=[A-Za-z0-9])", " डॉट ", text)  # rbi.org.in
    text = re.sub(r"(?<=[A-Za-z0-9ऀ-ॿ])-(?=[A-Za-z0-9ऀ-ॿ])", " ", text)  # RG-2026
    for symbol, said in SYMBOLS.items():
        text = text.replace(symbol, said)
    text = LATIN_WORD.sub(_word, text)
    text = re.sub(r"\s+([,\u0964?])", r"\1", text)
    text = re.sub(r",(\s*,)+", ",", text)
    return re.sub(r"\s{2,}", " ", text).strip(" ,")
