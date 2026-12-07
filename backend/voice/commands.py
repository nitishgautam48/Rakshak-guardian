"""Voice navigation: map a spoken phrase (any of the 12 languages) to an app command.

Used by the web app's Voice Navigation mode. The browser's speech recognition (or Whisper, as a
fallback) produces text; this module decides what the user asked for. The first intent in
PRIORITY that matches wins, so "help me check this message" opens the scanner, "check this link" opens
the Link Checker, and "मदद करो" alone triggers Get Help.
"""

from __future__ import annotations

from backend.ai.guardrails import matches_any, prepare_text

INTENTS: dict[str, tuple[str, ...]] = {
    "stop": (
        "stop", "quiet", "silence", "pause", "ruko", "band karo", "chup",
        "रुको", "बंद करो", "चुप", "थांबा", "રોકો", "બંધ કરો", "நிறுத்து", "থামো", "বন্ধ করো",
        "ఆపు", "ನಿಲ್ಲಿಸು", "നിർത്ത", "ਰੁਕੋ", "ਬੰਦ ਕਰੋ", "ବନ୍ଦ କର", "ৰখক", "বন্ধ কৰক",
    ),
    "read": (
        "read", "read aloud", "speak", "padho", "padh ke sunao", "sunao",
        "पढ़ो", "पढ़कर", "सुनाओ", "वाचा", "ऐकवा", "વાંચો", "સંભળાવો", "வாசி", "படித்துக் காட்டு",
        "পড়ো", "শোনাও", "చదువు", "చదివి", "ಓದು", "ಓದಿ", "വായിക്ക", "ਪੜ੍ਹੋ", "ਸੁਣਾਓ", "ପଢ଼", "ଶୁଣାଅ",
        "পঢ়ক", "শুনাওক",
    ),
    "report": (
        "report", "complaint", "complain", "police", "shikayat",
        "शिकायत", "रिपोर्ट", "तक्रार", "ફરિયાદ", "புகார்", "অভিযোগ", "রিপোর্ট", "ఫిర్యాదు", "ದೂರು",
        "പരാതി", "ਸ਼ਿਕਾਇਤ", "ଅଭିଯୋଗ",
    ),
    "link": (
        "link", "url", "website", "reel", "youtube", "telegram", "instagram",
        "लिंक", "वेबसाइट", "रील", "લિંક", "லிங்க்", "লিংক", "లింక్", "ಲಿಂಕ್", "ലിങ്ക്", "ਲਿੰਕ", "ଲିଙ୍କ",
    ),
    "scan": (
        "check", "scan", "message", "verify", "is this a scam", "jaanch", "janch",
        "जांच", "जाँच", "चेक", "संदेश", "मैसेज", "तपास", "मेसेज", "તપાસ", "ચેક", "સંદેશ", "મેસેજ",
        "சரிபார்", "சோதி", "செய்தி", "மெசேஜ்", "যাচাই", "চেক", "বার্তা", "মেসেজ", "తనిఖీ", "చెక్",
        "సందేశం", "మెసేజ్", "ಪರಿಶೀಲ", "ಚೆಕ್", "ಸಂದೇಶ", "ಮೆಸೇಜ್", "പരിശോധ", "ചെക്ക്", "സന്ദേശ",
        "മെസേജ്", "ਜਾਂਚ", "ਚੈੱਕ", "ਸੁਨੇਹਾ", "ਮੈਸੇਜ", "ଯାଞ୍ଚ", "ଚେକ", "ବାର୍ତ୍ତା", "ମେସେଜ", "পৰীক্ষা",
        "বাৰ্তা", "মেছেজ",
    ),
    "help": (
        "help", "emergency", "sos", "madad", "bachao",
        "मदद", "बचाओ", "आपातकाल", "सहायता", "मदत", "वाचवा", "મદદ", "બચાવો", "உதவி", "காப்பாற்று",
        "সাহায্য", "বাঁচাও", "సహాయం", "కాపాడండి", "ಸಹಾಯ", "ಕಾಪಾಡಿ", "സഹായം", "രക്ഷിക്ക", "ਮਦਦ",
        "ਬਚਾਓ", "ସାହାଯ୍ୟ", "ବଞ୍ଚାଅ", "সহায়", "বচাওক",
    ),
    "family": (
        "family", "contact", "contacts", "nominee", "parivar", "pariwar",
        "परिवार", "संपर्क", "नॉमिनी", "कुटुंब", "પરિવાર", "નોમિની", "குடும்ப", "நாமினி", "পরিবার",
        "নমিনি", "కుటుంబ", "నామినీ", "ಕುಟುಂಬ", "ನಾಮಿನಿ", "കുടുംബ", "നോമിനി", "ਪਰਿਵਾਰ", "ਨੌਮਿਨੀ",
        "ପରିବାର", "ନମିନି", "পৰিয়াল", "নমিনী",
    ),
    "alerts": (
        "alert", "alerts", "notification", "notifications", "suchna",
        "अलर्ट", "सूचना", "चेतावनी", "इशारा", "ચેતવણી", "સૂચના", "எச்சரிக்கை", "அறிவிப்பு", "সতর্ক",
        "বিজ্ঞপ্তি", "హెచ్చరిక", "ಎಚ್ಚರಿಕೆ", "ಅಧಿಸೂಚನೆ", "മുന്നറിയിപ്പ്", "അറിയിപ്പ്", "ਚੇਤਾਵਨੀ",
        "ਸੂਚਨਾ", "ସତର୍କ", "ସୂଚନା", "সতৰ্ক", "জাননী",
    ),
    "settings": (
        "settings", "setting", "language", "bigger text", "bhasha",
        "सेटिंग", "भाषा", "સેટિંગ", "ભાષા", "அமைப்பு", "மொழி", "সেটিং", "ভাষা", "సెట్టింగ్", "భాష",
        "ಸೆಟ್ಟಿಂಗ್", "ಭಾಷೆ", "ക്രമീകരണ", "ഭാഷ", "ਸੈਟਿੰਗ", "ਭਾਸ਼ਾ", "ସେଟିଂ", "ଭାଷା", "ছেটিং",
    ),
    "chat": (
        "ask", "question", "assistant", "chat", "sawal", "poochna", "pucho",
        "सवाल", "पूछ", "सहायक", "प्रश्न", "विचार", "પ્રશ્ન", "પૂછ", "கேள்வி", "প্রশ্ন", "জিজ্ঞাস",
        "ప్రశ్న", "అడుగ", "ಪ್ರಶ್ನೆ", "ಕೇಳ", "ചോദ്യ", "ചോദിക്ക", "ਸਵਾਲ", "ਪੁੱਛ", "ପ୍ରଶ୍ନ", "ପଚାର",
        "প্ৰশ্ন", "সোধ",
    ),
    "home": (
        "home", "dashboard", "main screen", "ghar",
        "होम", "मुख्य", "डैशबोर्ड", "હોમ", "મુખ્ય", "முகப்பு", "হোম", "মূল পাতা", "హోమ్", "ముఖ్య",
        "ಮುಖಪುಟ", "ಹೋಮ್", "ഹോം", "പ്രധാന", "ਹੋਮ", "ਮੁੱਖ", "ହୋମ", "ମୁଖ୍ୟ", "মূল",
    ),
    "back": (
        "back", "go back", "peeche", "wapas",
        "वापस", "पीछे", "मागे", "પાછળ", "પાછા", "பின்", "পিছনে", "ফিরে", "వెనక్కి", "ಹಿಂದೆ",
        "തിരികെ", "ਵਾਪਸ", "ਪਿੱਛੇ", "ପଛକୁ", "ଫେରି", "পিছলৈ", "উভতি",
    ),
}  # fmt: skip
PRIORITY = ("stop", "read", "report", "link", "scan", "help", "family", "alerts", "settings", "chat", "home", "back")


def parse_command(text: str) -> str | None:
    norm, tokens = prepare_text(text or "")
    if not norm:
        return None
    for intent in PRIORITY:
        if matches_any(norm, tokens, INTENTS[intent]):
            return intent
    return None
