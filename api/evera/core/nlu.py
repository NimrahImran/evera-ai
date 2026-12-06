"""Understand a user message: intent + details (service, area, date, time, booking id).

Hybrid design:
  1. The LLM (Groq -> Gemini) reads the message and returns JSON.
  2. A rule-based parser (English + Roman Urdu keywords) always runs too. It is the
     safety net when every model is down, and it validates/fills the LLM output.
Only values that exist in the Data Pack are accepted, so the LLM cannot invent a
service, an area or a date outside the slot calendar.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from ..config import now_pkt
from . import llm
from .catalog import AREAS, BILL_CATEGORIES, HEALTH_CATEGORIES, services
from .tracing import Tracer

INTENTS = {
    "greeting", "thanks", "book_home", "book_health", "book_unknown", "policy",
    "booking_status", "cancel_booking", "my_bookings", "wallet", "pay_bill", "complaint",
    "provide_info", "select_option", "confirm", "decline", "out_of_scope",
}
SLOTS = ["09:00", "11:00", "13:00", "15:00", "17:00", "19:00"]
DAY_PARTS = {"morning": ["09:00", "11:00"], "afternoon": ["13:00", "15:00"],
             "evening": ["17:00", "19:00"], "night": ["19:00"]}


@dataclass
class Parsed:
    intent: str = "out_of_scope"
    service_id: str | None = None
    area: str | None = None
    date: str | None = None          # ISO yyyy-mm-dd
    time: str | None = None          # "HH:MM" (one of SLOTS)
    day_part: str | None = None      # morning | afternoon | evening | night
    booking_id: str | None = None
    amount: int | None = None
    choice: int | None = None        # 1, 2, 3 = which listed provider
    language: str = "en"             # en | roman_ur | ur
    female_request: bool = False
    source: str = "rules"            # rules | llm+rules
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- keywords --
SERVICE_KEYWORDS: dict[str, list[str]] = {
    "S001": [r"اے ?سی", r"\ba\.?/?c\b", r"air ?condition\w*", r"\bac repair", r"cooling"],
    "S002": [r"الیکٹریشن|بجلی والا", r"electrician", r"bijli wala", r"wiring", r"\bswitch\w*", r"\bfan\b", r"short circuit",
             r"\blights?\b"],
    "S003": [r"پلمبر|نلکا|پائپ", r"plumb\w*", r"\bpipes?\b", r"\bleak\w*", r"\bnal(?:ka|ki|ke)?\b", r"\btap\b", r"geyser",
             r"\bnali\b", r"\bdrain\b"],
    "S004": [r"صفائی", r"deep ?clean\w*", r"\bclean\w*", r"safai", r"saaf ?safai"],
    "S005": [r"کارپینٹر|بڑھئی", r"carpenter", r"tarkhan", r"furniture", r"darwaz\w*", r"\bdoors?\b", r"almari", r"cupboard"],
    "S006": [r"کیڑے|دیمک", r"pest", r"keeray|keere|keeda", r"cockroach\w*", r"termite\w*", r"deemak", r"khatmal",
             r"bed ?bugs?", r"machar|mosquito\w*"],
    "S007": [r"ڈاکٹر|بخار", r"\bgp\b", r"doctor", r"daktar|dactor", r"physician", r"consultation", r"bukhar|fever",
             r"\bflu\b", r"checkup|check-up"],
    "S008": [r"لیب|ٹیسٹ", r"\blab\b", r"blood test", r"lab test", r"khoon (?:ka )?test", r"\bsample\b", r"\btest at home"],
    "S009": [r"فزیو", r"physio\w*", r"kamar (?:me |mein )?dard", r"back ?pain", r"joint pain", r"therap(?:y|ist)"],
    "S010": [r"دانت", r"dent\w*", r"daant|dant\b", r"teeth|tooth"],
    "S011": [r"bijli ka bill", r"electricity bill", r"k-?electric", r"\bke bill", r"light (?:ka )?bill"],
    "S012": [r"top-?up", r"mobile load", r"\bload\b", r"balance (?:dalwa|daal|dal)\w*"],
    "S013": [r"internet bill", r"wifi bill", r"wi-fi bill", r"internet ka bill", r"\bptcl\b"],
    "S014": [r"gas bill", r"gas ka bill", r"sui gas", r"\bssgc\b"],
    "S015": [r"ٹیوٹر|ٹیوشن", r"math\w* tutor", r"tutor", r"tuition|tution", r"home tutor", r"maths?\b"],
    "S016": [r"قرآن|قاری", r"quran", r"qari", r"nazra|hifz"],
    "S017": [r"coding", r"programming", r"python class", r"computer class"],
}
# check more specific services before generic ones (e.g. "lab test" before "test")
SERVICE_ORDER = ["S011", "S012", "S013", "S014", "S016", "S017", "S015", "S008", "S009", "S010",
                 "S007", "S001", "S006", "S004", "S005", "S003", "S002"]

AREA_ALIASES: list[tuple[str, str]] = [
    (r"north nazimabad|north naz\b|n\.? ?nazimabad", "North Nazimabad"),
    (r"nazimabad", "Nazimabad"),
    (r"gulshan[- ]?e[- ]?iqbal|gulshan|gulshan-e-iqbal", "Gulshan-e-Iqbal"),
    (r"gulistan[- ]?e[- ]?jo[ua]?har|jo[ua]har|gulistan", "Gulistan-e-Johar"),
    (r"\bdha\b|defen[cs]e", "DHA"),
    (r"clifton", "Clifton"),
    (r"saddar|sadar", "Saddar"),
    (r"pechs|p\.e\.c\.h\.s|shah?ra[h]?[- ]?e[- ]?faisal|sharah[- ]?e[- ]?faisal|tariq road|bahadurabad|karsaz|nursery", "PECHS"),
    (r"lyari|liyari", "Lyari"),
    (r"malir", "Malir"),
    (r"korangi", "Korangi"),
    (r"\bf\.? ?b\.? ?area\b|federal b area|\bfb\b", "FB Area"),
]

ROMAN_URDU_MARKERS = {
    "hai", "hain", "mujhe", "muje", "chahiye", "chahie", "kya", "kal", "aaj", "karo", "kardo",
    "kar", "mein", "main", "ka", "ki", "ke", "nahi", "nahin", "haan", "han", "acha", "achha",
    "theek", "thik", "kaise", "kitna", "kitne", "bhai", "ji", "mera", "meri", "mere", "hoon",
    "hun", "wala", "wali", "se", "ko", "bohat", "bahut", "jaldi", "subah", "shaam", "sham",
    "baje", "bje", "dopahar", "raat", "parson", "aur", "bhi", "agar", "toh", "to", "milega",
    "chahta", "chahti", "bata", "batao", "dena", "do", "abhi", "kab", "kahan", "kyun", "shukriya",
    "aap", "ap", "hum", "yahan", "wahan", "paise", "paisay", "assalam", "alaikum", "walaikum",
    "salam", "aoa", "shukria", "meherbani", "karna", "karni", "karwana", "chahiye?",
}
# Words that are (almost) never English, so one of them is enough.
STRONG_URDU_MARKERS = {
    "ka", "ki", "ke", "hai", "hain", "mujhe", "muje", "chahiye", "chahie", "kya", "karo", "kardo",
    "nahi", "nahin", "mein", "hoon", "batao", "dikhao", "bina", "kiye", "kiya", "karein", "kijiye",
    "sakti", "sakta", "sakte", "raha", "rahi", "gaya", "gayi", "hua", "hui", "kro", "krdo", "krna",
    "karna", "karni", "wala", "wali", "wale", "assalam", "alaikum", "shukriya", "shukria", "aaya",
}
POLICY_WORDS = r"ریفنڈ|واپس|پالیسی|refund|wapis|wapas|policy|polic(?:ies|y)|cancell?ation fee|late fee|reschedul\w*|payment methods?|" \
               r"kaun se payment|accept\w*|verified|safety|support hours|human support|deducted|kat gay?e|" \
               r"auto-?revers\w*|charges? (?:more|zyada)|overcharg\w*|quote|price range|no-?show|" \
               r"jazzcash|easypaisa|raast|wallet se pay|cash on service|card se"
BOOK_VERBS = r"چاہیے|بک|\bbook\w*|chahiye|chahie|chahta|chahti|need|want|bhej\w*|bula\w*|appointment|" \
             r"schedule|arrange|send|mangwa\w*|karwa\w*|krwa\w*|lena hai|le lo|dikhao|show me|find"
COMPLAINT_WORDS = r"complain\w*|shikayat|rude|badtameez|bad service|bura kaam|poor (?:quality|service)|" \
                  r"charged more|overcharg\w*|zyada paise|extra paise|left without|adhoora|incomplete|" \
                  r"harass\w*|threat\w*|unsafe|misbehav\w*|chor|stole|fraud|scam|dhoka"
CANCEL_WORDS = r"\bcancel\w*|radd|khatam kar|mansookh"
WALLET_WORDS = r"wallet|balance|kitne paise|paise kitne|kitna balance|mera balance"
HISTORY_WORDS = r"my bookings|meri bookings|booking history|bookings dikhao|show bookings|" \
                r"previous bookings|past bookings|purani bookings|meri booking(?:s)? kya"
PAY_WORDS = r"\bpay\w*|bhar\w*|jama\b|ada kar|ada karo|dena hai|de do|recharge"
GREETING_WORDS = r"^(hi|hello|hey|salam|assalam\w*|aoa|asalam\w*|salaam|good (?:morning|evening|afternoon))\b"
THANKS_WORDS = r"thank|shukriya|shukria|jazak|meherbani|mehrbani"
CONFIRM_WORDS = r"^(?:yes|yeah|yep|haan|han|ha|ji|jee|g|confirm\w*|ok(?:ay)?|theek hai|thik hai|" \
                r"kar do|kardo|done|sure|bilkul|zaroor|proceed|go ahead|book it|book karo)\b"
DECLINE_WORDS = r"^(?:no|nope|nahi|nahin|na|mat|don'?t|cancel|rehne do|stop|abort|not now)\b"
FEMALE_WORDS = r"female|lady|ladies|khatoon|aurat|women|woman"

ORDINALS = [(r"\b(?:1st|first|pehla|pehli|pehle|number 1|#1|option 1)\b|^1$", 1),
            (r"\b(?:2nd|second|doosra|dusra|doosri|dusri|number 2|#2|option 2)\b|^2$", 2),
            (r"\b(?:3rd|third|teesra|tisra|teesri|number 3|#3|option 3)\b|^3$", 3)]

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
WEEKDAYS = {
    0: r"monday|\bmon\b|peer|somwar|pir\b", 1: r"tuesday|\btue\b|mangal", 2: r"wednesday|\bwed\b|budh",
    3: r"thursday|\bthu\b|jumeraat|jumerat|jumairat", 4: r"friday|\bfri\b|juma\b|jumma\b",
    5: r"saturday|\bsat\b|hafta|sanichar", 6: r"sunday|\bsun\b|itwar|itwaar",
}


def _search(pattern: str, text: str) -> bool:
    return re.search(pattern, text, flags=re.I) is not None


# ---------------------------------------------------------------- parsers --
def detect_language(text: str) -> str:
    if re.search(r"[؀-ۿ]", text):
        return "ur"
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return "en"
    if any(w in STRONG_URDU_MARKERS for w in words):
        return "roman_ur"
    hits = sum(1 for w in words if w in ROMAN_URDU_MARKERS)
    return "roman_ur" if hits >= 2 or (hits >= 1 and len(words) <= 3) else "en"


def find_service(text: str) -> str | None:
    t = text.lower()
    for sid in SERVICE_ORDER:
        if any(re.search(p, t) for p in SERVICE_KEYWORDS[sid]):
            return sid
    return None


def find_area(text: str) -> str | None:
    t = text.lower()
    for pattern, area in AREA_ALIASES:
        if re.search(pattern, t):
            return area
    return None


def find_booking_id(text: str) -> str | None:
    m = re.search(r"\b(B\d{6}|EV[A-Z0-9]{6})\b", text.upper())
    return m.group(1) if m else None


def find_date(text: str, today: date | None = None) -> str | None:
    today = today or now_pkt().date()
    t = text.lower()
    m = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+)?([a-z]{3})[a-z]*\b", t)
    if m and m.group(2) in MONTHS:
        return _with_year(int(m.group(1)), MONTHS[m.group(2)], today)
    m = re.search(r"\b([a-z]{3})[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
    if m and m.group(1) in MONTHS:
        return _with_year(int(m.group(2)), MONTHS[m.group(1)], today)
    m = re.search(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b", t)
    if m:
        year = int(m.group(3)) if m.group(3) else None
        if year and year < 100:
            year += 2000
        return _safe_date(year, int(m.group(2)), int(m.group(1))) if year else \
            _with_year(int(m.group(1)), int(m.group(2)), today)
    if re.search(r"day after tomorrow|parson|parso\b", t):
        return (today + timedelta(days=2)).isoformat()
    if re.search(r"tomorrow|\bkal\b|\bkl\b|کل", t):
        return (today + timedelta(days=1)).isoformat()
    if re.search(r"\btoday\b|\baaj\b|\babhi\b|\btonight\b|\baj\b|آج", t):
        return today.isoformat()
    for wd, pattern in WEEKDAYS.items():
        if re.search(pattern, t):
            delta = (wd - today.weekday()) % 7
            return (today + timedelta(days=delta)).isoformat()
    return None


def _safe_date(y: int | None, mth: int, d: int) -> str | None:
    try:
        return date(y, mth, d).isoformat() if y else None
    except ValueError:
        return None


def _with_year(d: int, mth: int, today: date) -> str | None:
    for y in (today.year, today.year + 1):
        iso = _safe_date(y, mth, d)
        if iso and iso >= (today - timedelta(days=1)).isoformat():
            return iso
    return _safe_date(today.year, mth, d)


def find_time(text: str) -> tuple[str | None, str | None]:
    """Return (exact slot "HH:MM" or None, day part or None)."""
    t = text.lower()
    hour = None
    m = re.search(r"\b(\d{1,2})[:.](\d{2})\s*(am|pm)?\b", t)
    if m and int(m.group(1)) <= 23 and int(m.group(2)) < 60:
        hour = int(m.group(1))
        if m.group(3) == "pm" and hour < 12:
            hour += 12
        elif m.group(3) == "am" and hour == 12:
            hour = 0
        elif not m.group(3) and 1 <= hour <= 7:
            hour += 12
    else:
        m = re.search(r"\b(\d{1,2})\s*(am|pm|baje|bje|bjay|bajay|o'?clock)\b", t)
        if not m:
            m = re.search(r"\b(?:at|@)\s*(\d{1,2})\b()", t)
        if m and 1 <= int(m.group(1)) <= 12:
            hour = int(m.group(1))
            suffix = m.group(2)
            if suffix == "pm" and hour < 12:
                hour += 12
            elif suffix == "am" and hour == 12:
                hour = 0
            elif suffix not in ("am", "pm"):
                if re.search(r"shaam|sham|evening|raat|night|dopahar|afternoon", t) and hour < 12:
                    hour += 12
                elif 1 <= hour <= 7:
                    hour += 12
    part = None
    if re.search(r"subah|morning|savere|\bsubha\b", t):
        part = "morning"
    elif re.search(r"dopahar|dopehar|afternoon|noon", t):
        part = "afternoon"
    elif re.search(r"shaam|sham\b|evening", t):
        part = "evening"
    elif re.search(r"raat|night|tonight", t):
        part = "night"
    slot = f"{hour:02d}:00" if hour is not None else None
    return slot, part


def find_amount(text: str) -> int | None:
    t = text.lower().replace(",", "")
    m = re.search(r"(?:rs\.?|pkr|rupees?|rupay)\s*(\d{2,7})", t) or \
        re.search(r"(\d{2,7})\s*(?:rs\.?|pkr|rupees?|rupay|ka bill|ka)\b", t)
    if m:
        return int(m.group(1))
    nums = [int(n) for n in re.findall(r"(?<![\d:.-])(\d{3,7})(?![\d:]|\s*(?:baje|bje|am|pm))", t)]
    return max(nums) if nums else None


def find_choice(text: str) -> int | None:
    t = text.lower().strip()
    for pattern, n in ORDINALS:
        if re.search(pattern, t):
            return n
    return None


# ---------------------------------------------------------- rule pipeline --
def parse_rules(text: str, today: date | None = None, *, allow_yes_no: bool = True) -> Parsed:
    t = text.strip()
    low = t.lower()
    p = Parsed(language=detect_language(t))
    p.service_id = find_service(low)
    p.area = find_area(low)
    p.date = find_date(low, today)
    p.time, p.day_part = find_time(low)
    p.booking_id = find_booking_id(t)
    p.choice = find_choice(low)
    p.female_request = _search(FEMALE_WORDS, low)
    svc = services().get(p.service_id) if p.service_id else None
    is_bill = bool(svc and svc.category in BILL_CATEGORIES) or _search(r"\bbill\b", low)

    if allow_yes_no and _search(CONFIRM_WORDS, low) and len(low.split()) <= 6:
        p.intent = "confirm"
    elif allow_yes_no and _search(DECLINE_WORDS, low) and len(low.split()) <= 6 and not p.booking_id:
        p.intent = "decline"
    elif p.booking_id and _search(CANCEL_WORDS, low):
        p.intent = "cancel_booking"
    elif p.booking_id:
        p.intent = "complaint" if _search(COMPLAINT_WORDS, low) else "booking_status"
    elif _search(COMPLAINT_WORDS, low):
        p.intent = "complaint"
    elif is_bill and (_search(PAY_WORDS, low) or find_amount(low)) and not _search(r"failed|fail ho", low):
        p.intent = "pay_bill"
        p.amount = find_amount(low)
        if not p.service_id:
            p.service_id = "S011"
    elif is_bill:
        p.amount = find_amount(low)
    elif _search(HISTORY_WORDS, low):
        p.intent = "my_bookings"
    elif _search(WALLET_WORDS, low) and not _search(BOOK_VERBS, low):
        p.intent = "wallet"
    elif _search(POLICY_WORDS, low) and not (svc and _search(BOOK_VERBS, low) and "?" not in low):
        p.intent = "policy"
    elif svc and svc.category in HEALTH_CATEGORIES:
        p.intent = "book_health"
    elif svc and svc.category not in BILL_CATEGORIES:
        p.intent = "book_home"
    elif _search(r"\?|kya|kaise|how|what|when|can i|kitne din|kab tak", low) and \
            _search(r"cancel|payment|pay|charge|price|fee|provider|support|verify|book", low):
        p.intent = "policy"
    elif _search(BOOK_VERBS, low) and not p.area:
        p.intent = "book_unknown"
    elif _search(GREETING_WORDS, low):
        p.intent = "greeting"
    elif _search(THANKS_WORDS, low):
        p.intent = "thanks"
    elif p.choice and (p.time or p.date or len(low.split()) <= 4):
        p.intent = "select_option"
    elif p.area or p.date or p.time or p.day_part:
        p.intent = "provide_info"
    else:
        p.intent = "out_of_scope"
    return p


# ------------------------------------------------------------ LLM pipeline --
def _system_prompt(today: date, context: dict) -> str:
    svc_lines = "; ".join(f"{s.service_id}={s.name} ({s.category})" for s in services().values())
    return (
        "You are the intent parser of Evera, a Karachi home-services and health-booking concierge. "
        "Read the user's message (English, Roman Urdu or Urdu) and return ONLY one JSON object with keys: "
        "intent, service_id, area, date, time, day_part, booking_id, amount, choice, language, female_request.\n"
        f"intent must be one of: {sorted(INTENTS)}. book_home = home services or tutors (Home Services, "
        "Education); book_health = doctor, lab, physio, dental; pay_bill = pay a utility bill or top-up; "
        "policy = questions about refunds, cancellation, payments, pricing, safety or support; booking_status = "
        "status/refund of a booking id; complaint = report a problem or bad experience; provide_info = only "
        "gives area/date/time for an ongoing request; select_option = picks one of the listed providers; "
        "out_of_scope = anything unrelated to Sahulat services.\n"
        f"service_id must be one of: {svc_lines}, or null.\n"
        f"area must be exactly one of {AREAS} or null.\n"
        f"Today is {today.isoformat()} ({today.strftime('%A')}). date = ISO yyyy-mm-dd or null. 'kal' means tomorrow.\n"
        f"time must be one of {SLOTS} or null. day_part one of morning/afternoon/evening/night or null.\n"
        "booking_id like B000042 or EVXXXXXX or null. amount = integer PKR or null. choice = 1, 2 or 3 or null. "
        "language = en, roman_ur or ur. female_request = true only if a female provider is requested.\n"
        f"Conversation context (may be empty): {context}. Never add explanations."
    )


def parse(text: str, tracer: Tracer, context: dict | None = None, *, allow_yes_no: bool = True) -> Parsed:
    """LLM first, rules as the safety net. The final answer is always validated."""
    context = context or {}
    today = now_pkt().date()
    rules = parse_rules(text, today, allow_yes_no=allow_yes_no)
    with tracer.step("agent", "intent_parser.rules") as s:
        s["result"] = {"intent": rules.intent, "service": rules.service_id, "area": rules.area,
                       "date": rules.date, "time": rules.time}
    if not llm.is_available():
        tracer.add("llm", "intent_parser", "No LLM key configured: rule-based parser used", status="skipped")
        return rules
    try:
        data = llm.complete_json([
            {"role": "system", "content": _system_prompt(today, context)},
            {"role": "user", "content": text[:1200]},
        ], tracer, purpose="intent_parser")
    except llm.LLMUnavailable:
        return rules
    return merge(rules, data, text)


def merge(rules: Parsed, data: dict, text: str) -> Parsed:
    """Accept only valid LLM values; keep rule values where the LLM is unsure."""
    p = Parsed(**{**rules.to_dict(), "notes": list(rules.notes)})
    p.source = "llm+rules"
    intent = str(data.get("intent") or "").strip()
    # Rules win for the money-related yes/no words and for explicit booking ids.
    # A "yes" that moves money must be explicit, so only the rules may say "confirm".
    if intent in INTENTS and intent != "confirm" and \
            rules.intent not in ("confirm", "decline", "cancel_booking", "complaint"):
        p.intent = intent
    sid = data.get("service_id")
    if isinstance(sid, str) and sid in services():
        p.service_id = sid
    area = data.get("area")
    if isinstance(area, str) and area in AREAS:
        p.area = area
    d = data.get("date")
    if isinstance(d, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and _safe_date(*map(int, d.split("-"))):
        p.date = d
    tm = data.get("time")
    if isinstance(tm, str) and tm in SLOTS:
        p.time = tm
    elif isinstance(tm, str) and re.fullmatch(r"\d{1,2}:\d{2}", tm):
        p.time = f"{int(tm.split(':')[0]):02d}:00"
    dp = data.get("day_part")
    if dp in DAY_PARTS:
        p.day_part = dp
    bid = data.get("booking_id")
    if isinstance(bid, str) and re.fullmatch(r"B\d{6}|EV[A-Z0-9]{6}", bid.upper()):
        p.booking_id = bid.upper()
    amt = data.get("amount")
    if isinstance(amt, (int, float)) and 0 < amt < 10_000_000:
        p.amount = int(amt)
    ch = data.get("choice")
    if isinstance(ch, int) and ch in (1, 2, 3):
        p.choice = ch
    if data.get("language") in ("en", "roman_ur", "ur"):
        p.language = data["language"]
    if isinstance(data.get("female_request"), bool):
        p.female_request = data["female_request"] or rules.female_request
    # Consistency: a booking intent needs a matching category.
    svc = services().get(p.service_id) if p.service_id else None
    if p.intent in ("book_home", "book_health") and svc:
        p.intent = "book_health" if svc.category in HEALTH_CATEGORIES else (
            "pay_bill" if svc.category in BILL_CATEGORIES else "book_home")
    if p.intent == "pay_bill" and not p.amount:
        p.amount = rules.amount or find_amount(text)
    return p
