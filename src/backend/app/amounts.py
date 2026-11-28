
from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date


_THOUSANDS = r"\d{1,3}(?:['’,. ]\d{3})+"
AMOUNT = re.compile(
    r"(?<![\w.,'’/-])(?P<cur1>CHF|SFr\.?|Fr\.?)?\s?"
    r"(?P<num>" + _THOUSANDS + r"(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
    r"(?P<k>\s?(?:k|tsd\.?|tausend)\b)?"
    r"(?P<suffix>\s?(?:\.-|\.–|\.—|,-|\.=|\.--))?"
    r"(?P<cur2>\s?(?:CHF|Fr\.|Franken|francs)\b)?"
    r"(?![\w'’])",
    re.I,
)
UNIT_AFTER = re.compile(
    r"^\s?(?:months?|monate?n?|monats?|weeks?|wochen?|days?|tage?n?|years?|jahre?n?|jahres?|%|percent|prozent|x\b|times|mal\b|st\b|nd\b|rd\b|th\b|hours?|stunden|std\b|pm\b|am\b|uhr)",
    re.I,
)
DATE_NUMBERS = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\.\d{1,2}\.(?:\d{4}|\d{2})\b|\b\d{1,2}\.\s?(?:jan|feb|mär|mar|apr|mai|may|jun|jul|aug|sep|okt|oct|nov|dez|dec)[a-zä]*\b",
    re.I,
)
YEAR_AFTER_WORD = re.compile(
    r"\b(?:in|by|until|till|before|bis|im|ab|von|of|end|ende|anfang|since|seit|jan|feb|mar|mär|apr|may|mai|jun|jul|aug|sep|oct|okt|nov|dec|dez)[a-zä]{0,8}\.?\s+((?:19|20)\d\d)\b",
    re.I,
)


@dataclass
class Amount:
    value: float
    start: int
    end: int


def mask(text: str) -> str:
    t = DATE_NUMBERS.sub(lambda m: " " * len(m.group(0)), text)
    return YEAR_AFTER_WORD.sub(lambda m: m.group(0)[: m.start(1) - m.start(0)] + " " * len(m.group(1)), t)


def _to_float(raw: str) -> float | None:
    s = raw.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:['’,.]\d{3})+(?:[.,]\d{1,2})?", s):
        m = re.match(r"(.*?)([.,]\d{1,2})?$", s)
        # the last separator is a decimal separator only when two digits or fewer follow it
        body, dec = s, ""
        tail = re.search(r"[.,](\d{1,2})$", s)
        if tail and not re.search(r"[.,]\d{3}$", s):
            body, dec = s[: tail.start()], "." + tail.group(1)
        return float(re.sub(r"['’,.]", "", body) + dec) if body else None
    try:
        return float(s.replace(",", ".").replace("'", "").replace("’", ""))
    except ValueError:
        return None


def find_amounts(text: str) -> list[Amount]:
    """Money amounts in the text, in order. A bare number below 20 needs a currency mark; units (months, %) are skipped."""
    t = mask(text or "")
    out: list[Amount] = []
    for m in AMOUNT.finditer(t):
        raw = m.group("num")
        if re.match(r"\d+a\b", t[m.start("num") : m.end("num") + 1], re.I):
            continue
        val = _to_float(raw)
        if val is None:
            continue
        marked = bool(
            m.group("cur1") or m.group("cur2") or m.group("suffix") or m.group("k")
        )
        if m.group("k"):
            val *= 1000
        if UNIT_AFTER.match(t[m.end() :]) and not marked:
            continue
        if not marked and val < 20:
            continue
        if val <= 0 or val > 100_000_000:
            continue
        out.append(Amount(round(val, 2), m.start(), m.end()))
    return out



# key -> (English label, German label, spending categories it covers, words that name it)
TOPICS: dict[str, tuple[str, str, list[str], str]] = {
    "food": (
        "Food",
        "Essen",
        ["groceries"],
        r"food|groceries|grocery|essen|lebensmittel|einkauf\w*|verpflegung|supermarkt|supermarket|food shopping",
    ),
    "eating_out": (
        "Eating out",
        "Auswärts essen",
        ["restaurants_going_out"],
        r"eating out|restaurants?|dining|auswärts|going out|ausgehen|cafés?|cafes?",
    ),
    "rent": ("Rent", "Miete", ["housing_rent"], r"rent|miete|wohnen|housing|wohnung"),
    "fun": (
        "Fun and leisure",
        "Freizeit",
        ["restaurants_going_out", "subscriptions_media"],
        r"fun|leisure|entertainment|freizeit|spass|spaß|hobbys?|hobbies|unterhaltung",
    ),
    "transport": (
        "Transport",
        "Verkehr",
        ["transport"],
        r"transport\w*|commut\w*|car|auto|fuel|petrol|benzin|öv|verkehr|ov",
    ),
    "shopping": (
        "Shopping and clothes",
        "Einkaufen und Kleider",
        ["online_shopping"],
        r"shopping|clothes|clothing|kleider|kleidung|fashion|online shopping",
    ),
    "childcare": (
        "Childcare",
        "Kinderbetreuung",
        ["childcare_education"],
        r"childcare|child care|daycare|day care|kita|hort|kinderbetreuung|betreuung|krippe|school|schule",
    ),
    "insurance": (
        "Insurance",
        "Versicherung",
        ["insurance_health"],
        r"insurance|versicherung\w*|krankenkasse|premiums?|prämien?",
    ),
    "phone": (
        "Phone and internet",
        "Telefon und Internet",
        ["utilities_telecom"],
        r"phone|mobile|internet|telecom|handy|telefon|utilities|nebenkosten|strom|electricity",
    ),
    "health": (
        "Health",
        "Gesundheit",
        ["health_pharmacy"],
        r"health|pharmacy|doctor|dentist|arzt|zahnarzt|apotheke|gesundheit",
    ),
    "travel": (
        "Travel",
        "Reisen",
        ["travel"],
        r"travel|holidays?|vacation|trip|reisen?|ferien|urlaub",
    ),
    "cash": ("Cash", "Bargeld", ["cash"], r"cash|bargeld"),
    "taxes": ("Taxes", "Steuern", ["taxes"], r"taxes|tax|steuern|steuer"),
    "subscriptions": (
        "Subscriptions",
        "Abos",
        ["subscriptions_media"],
        r"subscriptions?|abos?|streaming",
    ),
    "savings": ("Savings", "Sparen", [], r"savings?|sparen|ersparnisse|spar\w*"),
}
TOPIC_RX = {k: re.compile(rf"\b(?:{v[3]})\b", re.I) for k, v in TOPICS.items()}
# order matters where words overlap ("eating out" before "food")
TOPIC_ORDER = [
    "eating_out",
    "childcare",
    "rent",
    "taxes",
    "insurance",
    "subscriptions",
    "phone",
    "health",
    "travel",
    "cash",
    "transport",
    "shopping",
    "fun",
    "food",
    "savings",
]


def topic_key(label: str) -> str | None:
    for k in TOPIC_ORDER:
        if TOPIC_RX[k].search(label or ""):
            return k
    return None


def topic_label(key: str, lang: str = "en") -> str:
    t = TOPICS.get(key)
    return (t[1] if lang == "de" else t[0]) if t else key.replace("_", " ").capitalize()


def topic_categories(key: str) -> list[str]:
    if key in TOPICS:
        return list(TOPICS[key][2])
    return [key]


STOP = set(
    "next this last in per a an the of every each for show tell how what then and und so monthly month pro im to on at my me i it is are by until bis from with please plan budget left remaining übrig bleibt "
    "spend spent pay budgeted want wanna save have need use put set give get cost costs about around approx approximately ca ungefähr ausgeben zahle zahlen plane möchte will brauche habe gebe "
    "can could would should help make create show chart diagram graph rest remainder balance salary income lohn gehalt then dann also und oder or".split()
)
LEAD_IN = set(
    "on for to auf für fürs an bei in im into toward towards pro per my the a an die den das der meine mein meinen ein eine einen of".split()
)
TOKEN = re.compile(r"[A-Za-zÄÖÜäöüß][\wÄÖÜäöüß-]*")
BREAK = re.compile(
    r"[,;:.!?()\n]|\b(?:and|und|plus|then|dann|but|aber|so)\b|\bshow\b|\bzeig\w*|\btell\b",
    re.I,
)


def _label_after(seg: str) -> str:
    seg = BREAK.split(seg, maxsplit=1)[0]
    toks = TOKEN.findall(seg)
    while toks and toks[0].lower() in LEAD_IN | {
        "month",
        "monat",
        "chf",
        "fr",
        "francs",
    }:
        toks = toks[1:]
    words: list[str] = []
    for tok in toks:
        if tok.lower() in STOP:
            break
        words.append(tok)
        if len(words) == 2:
            break
    return " ".join(words)


def _label_before(seg: str) -> str:
    seg = re.split(r"[,;:.!?()\n]", seg)[-1]
    toks = TOKEN.findall(seg)
    words: list[str] = []
    for tok in reversed(toks):
        if tok.lower() in STOP or tok.lower() in LEAD_IN:
            break
        words.insert(0, tok)
        if len(words) == 2:
            break
    return " ".join(words)


@dataclass
class Item:
    amount: float
    label: str
    key: str | None


REST_SAVINGS = re.compile(
    r"\b(?:the )?(?:rest|remaining|remainder|restliche\w*|den rest|der rest)\b.{0,20}\b(?:savings?|sparen|spar\w*|save|put aside)\b",
    re.I,
)


def parse_items(text: str) -> tuple[list[Item], bool]:
    t = mask(text or "")
    amts = find_amounts(text or "")
    items: list[Item] = []
    for i, a in enumerate(amts):
        nxt = amts[i + 1].start if i + 1 < len(amts) else len(t)
        prev_end = amts[i - 1].end if i else 0
        label = _label_after(t[a.end : nxt])
        if (
            not label
            or topic_key(label) is None
            and _label_before(t[prev_end : a.start])
            and topic_key(_label_before(t[prev_end : a.start]))
        ):
            before = _label_before(t[prev_end : a.start])
            if before and (not label or topic_key(before)):
                label = before
        if not label:
            continue
        items.append(Item(a.value, label, topic_key(label)))
    return items, bool(REST_SAVINGS.search(text or ""))



MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "mär": 3,
    "apr": 4,
    "may": 5,
    "mai": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "okt": 10,
    "nov": 11,
    "dec": 12,
    "dez": 12,
}
MONTH_WORD = (
    r"(?:jan(?:uary|uar)?|jänner|feb(?:ruary|ruar)?|mar(?:ch)?|märz|apr(?:il)?|may|mai|jun[ei]?|jul[iy]?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
    r"oct(?:ober)?|okt(?:ober)?|nov(?:ember)?|dec(?:ember)?|dez(?:ember)?)"
)


def month_num(word: str) -> int:
    w = word.lower().replace("ä", "ä")
    if w.startswith("jän"):
        return 1
    return MONTHS[w[:3]]


def end_of_month(y: int, m: int) -> date:
    return date(y, m, monthrange(y, m)[1])


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, 1)


NEXT_MONTH = re.compile(
    r"\bnext month\b|\bnächsten?\s+monat\b|\bkommenden?\s+monat\b|\bfolgemonat\b|\bnächster\s+monat\b",
    re.I,
)
THIS_MONTH = re.compile(
    r"\bthis month\b|\bdiesen\s+monat\b|\baktuellen?\s+monat\b|\blaufenden?\s+monat\b|\bdieser\s+monat\b",
    re.I,
)
MONTH_NAMED = re.compile(
    rf"\b(?:in|for|im|für|fürs|of|von|during|bis|by|until|till|to|zum|end of|ende)?\s*\b({MONTH_WORD})\b(?:\s+(20\d\d))?",
    re.I,
)


def parse_month(text: str, today: date) -> str:
    if NEXT_MONTH.search(text or ""):
        return "next"
    if THIS_MONTH.search(text or ""):
        return "this"
    for m in re.finditer(
        rf"\b(?:in|for|im|für|fürs|during|plan(?:\s+my)?|budget(?:\s+for)?)\s+({MONTH_WORD})\b(?:\s+(20\d\d))?",
        text or "",
        re.I,
    ):
        mo = month_num(m.group(1))
        if m.group(2):
            y = int(m.group(2))
        else:
            y = today.year if mo >= today.month else today.year + 1
        return f"{y:04d}-{mo:02d}"
    named = re.search(
        rf"\b({MONTH_WORD})\b(?:\s+(20\d\d))?",
        re.sub(r"\bmay i\b|\bmay\s+(?:i|we)\b", "", text or "", flags=re.I),
        re.I,
    )
    if named and re.search(r"\b(?:plan|budget|december|dezember)\b", text or "", re.I):
        mo = month_num(named.group(1))
        y = (
            int(named.group(2))
            if named.group(2)
            else (today.year if mo >= today.month else today.year + 1)
        )
        return f"{y:04d}-{mo:02d}"
    return "next"


def month_start(spec: str, today: date) -> date:
    first = today.replace(day=1)
    if spec == "this":
        return first
    if spec == "next" or not re.fullmatch(r"\d{4}-\d{2}", spec or ""):
        return add_months(first, 1)
    return date(int(spec[:4]), int(spec[5:7]), 1)


SEASONS = {
    "spring": (3, 31),
    "frühling": (3, 31),
    "frühjahr": (3, 31),
    "summer": (6, 30),
    "sommer": (6, 30),
    "autumn": (9, 30),
    "fall": (9, 30),
    "herbst": (9, 30),
    "winter": (12, 31),
}
PREFIX = r"(?:by|until|till|before|bis|zum|spätestens|for|für|in|im|to|end of|ende|anfang|per|um)"
WORD_NUMS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twelve": 12,
    "ein": 1,
    "einem": 1,
    "einen": 1,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
    "sechs": 6,
    "sieben": 7,
    "acht": 8,
    "neun": 9,
    "zehn": 10,
    "zwölf": 12,
}


def parse_deadline(text: str, today: date) -> date | None:
    t = text or ""
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b", t)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    m = re.search(r"\b(20\d\d)-(\d{2})-(\d{2})\b", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    m = re.search(
        rf"\b{PREFIX}\s+(?:(?:next|nächsten?|kommenden?|this|diesen?)\s+)?(?:(?:the )?(?:end|ende)\s+(?:of |von )?)?({MONTH_WORD})\b(?:\s+(20\d\d))?",
        t,
        re.I,
    )
    if m:
        mo = month_num(m.group(1))
        if m.group(2):
            y = int(m.group(2))
        else:
            y = today.year if mo > today.month else today.year + 1
        return end_of_month(y, mo)
    m = re.search(
        rf"\b{PREFIX}\s+(?:(?:the )?(?:end|ende)\s+(?:of |von )?)?({'|'.join(SEASONS)})\b(?:\s+(20\d\d))?",
        t,
        re.I,
    )
    if m:
        mo, day = SEASONS[m.group(1).lower()]
        if m.group(2):
            y = int(m.group(2))
        else:
            y = today.year if (mo, day) > (today.month, today.day) else today.year + 1
        return date(y, mo, day)
    m = re.search(
        r"\b(?:in|within|innerhalb(?: von)?)\s+(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|twelve|ein\w*|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|zwölf|einem halben)\s+(months?|monat\w*|years?|jahr\w*)",
        t,
        re.I,
    )
    if m:
        n_raw = m.group(1).lower()
        n = (
            int(n_raw)
            if n_raw.isdigit()
            else (
                1
                if n_raw in ("a", "an")
                else WORD_NUMS.get(n_raw, 6 if "halb" in n_raw else 1)
            )
        )
        if "halb" in n_raw:
            n = 6
        if m.group(2).lower().startswith(("year", "jahr")) and "halb" not in n_raw:
            n *= 12
        d = add_months(today.replace(day=1), n)
        return end_of_month(d.year, d.month)
    if re.search(
        r"\b(?:next year|nächstes jahr|nächsten jahr|im nächsten jahr)\b", t, re.I
    ):
        return date(today.year + 1, 12, 31)
    if re.search(
        r"\b(?:end of (?:the )?year|year[- ]end|ende (?:des )?jahr\w*|jahresende|by christmas|weihnachten)\b",
        t,
        re.I,
    ):
        return date(today.year, 12, 31)
    m = re.search(rf"\b{PREFIX}\s+(?:ende\s+|end of\s+)?(20\d\d)\b", t, re.I)
    if m and int(m.group(1)) >= today.year:
        return date(int(m.group(1)), 12, 31)
    return None


def months_until(d: date, today: date) -> int:
    return max(1, (d.year - today.year) * 12 + d.month - today.month)



GERMAN = re.compile(
    r"\b(ich|mein\w*|möchte|will|kann|mir|mich|wie|was|wann|wo|wieviel|wie viel|viel|brauche|sparen|spare|für|bis|pro|monat\w*|übrig|bleibt|reicht|leisten|kaufen|miete|essen|"
    r"nächsten|ausgeben|geld|dafür|ziel|konto|bank|wenn|oder|und|nicht|noch|auch|dass|das|der|die|den|dem|ein|eine|einen|zahlen|bezahlen|sommer|herbst|frühling|jahr|jahren|bitte|zeig\w*|erstell\w*)\b",
    re.I,
)
ENGLISH = re.compile(
    r"\b(i|my|the|and|to|for|how|what|when|can|want|much|month|save|spend|left|afford|please|show|me|is|are|do|does|buy|by|until|next)\b",
    re.I,
)


def is_german(text: str) -> bool:
    de, en = len(GERMAN.findall(text or "")), len(ENGLISH.findall(text or ""))
    return de >= 2 and de > en
