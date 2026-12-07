"""Spoken-link fallback (docs/PROJECT_PLAN.md §10.2): turn a link read out on a call into a URL.

"एसबीआई डैश केवाईसी डॉट एक्सवाईज़ेड" or "s b i dash kyc dot xyz slash login" -> sbi-kyc.xyz/login.
- separators: dot / डॉट / point / पॉइंट, dash / hyphen / डैश / हाइफ़न, slash / स्लैश, colon, underscore;
- spelled letters ("s b i", "एस बी आई", "एसबीआई") and digits ("one two", "एक दो") are joined;
- a few common URL words written in Devanagari (अपडेट, लॉगिन, केवाईसी ...) are transliterated;
- filler at the start or end ("the link is", "लिंक है", "please check") is dropped.
The result is always read back for confirmation (press 1), and a shortened link (bit.ly ...) is never
guessed: the caller is asked to forward the message instead, because the real target is hidden.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from backend.ai.url_analysis import SHORTENERS

SEPARATORS = {
    ".": ("dot", "dott", "point", "डॉट", "डोट", "डाट", "डौट", "पॉइंट", "पॉइन्ट", "प्वाइंट", "बिंदु"),
    "-": ("dash", "hyphen", "minus", "डैश", "डेश", "हाइफ़न", "हाइफन", "हायफन", "माइनस"),
    "/": ("slash", "स्लैश", "स्लेश"),
    ":": ("colon", "कोलन"),
    "_": ("underscore", "अंडरस्कोर"),
}
SEP_WORD = {w: sym for sym, words in SEPARATORS.items() for w in words}
MULTI = (  # longest first
    ("forward slash", "/"), ("फॉरवर्ड स्लैश", "/"), ("under score", "_"), ("dot com", ".com"), ("डॉट कॉम", ".com"),
    ("dot in", ".in"), ("डॉट इन", ".in"), ("triple w", "www"), ("डब्ल्यू डब्ल्यू डब्ल्यू", "www"),
    ("w w w", "www"), ("h t t p s", "https"), ("h t t p", "http"),
)  # fmt: skip
LETTERS = {  # Devanagari names of the Latin letters, as a speech-to-text model writes them
    "ए": "a", "बी": "b", "सी": "c", "डी": "d", "ई": "e", "एफ": "f", "एफ़": "f", "जी": "g", "एच": "h", "आई": "i",
    "जे": "j", "के": "k", "एल": "l", "एम": "m", "एन": "n", "ओ": "o", "पी": "p", "क्यू": "q", "आर": "r", "एस": "s",
    "टी": "t", "यू": "u", "वी": "v", "डब्ल्यू": "w", "डबल्यू": "w", "एक्स": "x", "वाई": "y", "ज़ेड": "z", "जेड": "z",
    "जैड": "z",
}  # fmt: skip
WORDS = {  # common words inside scam links, as they come out in Devanagari
    "कॉम": "com", "काम": "com", "इन": "in", "नेट": "net", "ऑर्ग": "org", "ओआरजी": "org", "अपडेट": "update",
    "लॉगिन": "login", "लोगिन": "login", "बैंक": "bank", "वेरिफाई": "verify", "रिवॉर्ड": "reward", "रिवार्ड": "reward",
    "ऑफर": "offer", "पे": "pay", "ऑनलाइन": "online", "साइट": "site", "टॉप": "top", "लिंक": "link", "इन्फो": "info",
    "शॉप": "shop", "गिफ्ट": "gift", "फ्री": "free", "कैशबैक": "cashback", "क्लेम": "claim", "सपोर्ट": "support",
    "हेल्प": "help", "सिक्योर": "secure", "ऐप": "app", "डाउनलोड": "download", "केवाईसी": "kyc", "एसबीआई": "sbi",
    "पेटीएम": "paytm", "यूपीआई": "upi", "आधार": "aadhaar", "पैन": "pan", "रिफंड": "refund", "बोनस": "bonus",
}  # fmt: skip
DIGITS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "शून्य": "0", "ज़ीरो": "0", "जीरो": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4",
    "पांच": "5", "पाँच": "5", "छह": "6", "छः": "6", "सात": "7", "आठ": "8", "नौ": "9",
}  # fmt: skip
FILLER = {
    "the", "link", "is", "it", "url", "website", "address", "please", "check", "this", "my", "a", "its", "it's",
    "लिंक", "है", "हैं", "यह", "ये", "वेबसाइट", "प्लीज", "प्लीज़", "चेक", "करो", "करें", "कीजिए", "जी", "मेरा", "वाला",
}  # fmt: skip
VALID = re.compile(r"^(?:https?://)?(?:www\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?:[/:][\w./:%?=&#-]*)?$")
SAY = {"en": {".": "dot", "-": "dash", "/": "slash", ":": "colon", "_": "underscore"},
       "hi": {".": "डॉट", "-": "डैश", "/": "स्लैश", ":": "कोलन", "_": "अंडरस्कोर"}}  # fmt: skip


@dataclass
class SpokenLink:
    url: str
    host: str
    shortened: bool


def _devanagari_word(token: str) -> str | None:
    """A Devanagari token -> Latin, if it is a known word or entirely made of letter names (एसबीआई -> sbi)."""
    if token in WORDS:
        return WORDS[token]
    if token in LETTERS:
        return LETTERS[token]
    if token in DIGITS:
        return DIGITS[token]
    out, i = [], 0
    names = sorted(LETTERS, key=len, reverse=True)
    while i < len(token):
        for name in names:
            if token.startswith(name, i):
                out.append(LETTERS[name])
                i += len(name)
                break
        else:
            return None
    return "".join(out)


def _tokens(text: str) -> list[str]:
    t = unicodedata.normalize("NFC", text or "").lower()
    t = re.sub(r"[,!?।'\"“”]+", " ", t)
    t = re.sub(r"(?<=\w)\.(?=\s|$)", " ", t)  # a full stop at the end of a spoken sentence
    for phrase, sym in MULTI:
        t = re.sub(rf"(?<!\S){re.escape(phrase)}(?!\S)", f" {sym} ", t)
    return t.split()


def convert(text: str) -> SpokenLink | None:
    """The URL a caller read out, or None if it does not come out as a valid link."""
    tokens = _tokens(text)
    while tokens and tokens[0] in FILLER:
        tokens.pop(0)
    while tokens and tokens[-1] in FILLER and (len(tokens) < 2 or tokens[-2] not in SEP_WORD):
        tokens.pop()
    pieces: list[str] = []
    for tok in tokens:
        if tok in SEP_WORD:
            pieces.append(SEP_WORD[tok])
        elif tok in DIGITS:
            pieces.append(DIGITS[tok])
        elif re.fullmatch(r"[a-z0-9./:_-]+", tok):
            pieces.append(tok)
        elif re.search("[ऀ-ॿ]", tok):
            latin = _devanagari_word(tok)
            if latin is None:
                return None  # a Hindi word we cannot spell: ask them to forward the message instead
            pieces.append(latin)
        else:
            return None
    url = "".join(pieces).strip("./-")
    url = re.sub(r"^(https?):/*", r"\1://", url)
    if not url or not VALID.match(url):
        return None
    host = re.sub(r"^(?:https?://)?(?:www\.)?", "", url).split("/")[0].split(":")[0]
    return SpokenLink(url=url, host=host, shortened=host in SHORTENERS)


def spell(url: str, language: str = "en") -> str:
    """How the link is read back: short parts letter by letter, longer words as words, symbols by name."""
    say = SAY["hi" if language == "hi" else "en"]
    out = []
    for part in re.split(r"([./:_-])", re.sub(r"^https?://", "", url)):
        if not part:
            continue
        if part in say:
            out.append(say[part])
        elif len(part) <= 6 or not part.isalpha():
            out.append(" ".join(part))
        else:
            out.append(part)
    return " ".join(out)
