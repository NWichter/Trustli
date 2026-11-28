
from __future__ import annotations

import re
from datetime import date, timedelta
from statistics import median

from . import analysis, categorize, payday, uispec
from . import demo, periodwords
from .ledger import INCOME_TYPES, Ledger
from .recipes import Run, ph


GERMAN = re.compile(
    r"\b(ich|mich|mir|mein\w*|dein\w*|ihr\w*|wie|wo|wann|wieviel|wie viel|was|welche\w*|kann|können|möchte|möchten|brauch\w*|"
    r"hab|habe|haben|ist|sind|nicht|und|oder|für|dass|wenn|geld|konto|monat\w*|miete|ausgab\w*|ausgegeben|gebe|zahl\w*|bezahl\w*|"
    r"dafür|reicht|pro|sparen|spar|steuer\w*|lohn|gehalt|nächste\w*|kleider|kleidung|darlehen|kredit|rechnung\w*|fällig|bitte|"
    r"danke|hallo|zeig\w*|vergleich\w*|diesen|dieses|letzten?|vorigen|aktuell\w*|eingang\w*|abo\w*|hypothek\w*|einnahmen|müssen|muss|noch|alle|warum|wieso|weshalb|teurer|günstiger|krankenkasse\w*|gestiegen|höher|vill|wievill|han|hani|hät|het|isch|gsi|chunnt|gschickt|usgä\w*|usgää\w*|usgeh\w*|abbuecht|zahlt|bim|letscht\w*|zletscht|mis|mini|nächscht\w*|dem|das|der|jahr|wänn|ausgegebn)\b",
    re.I,
)


def detect_language(text: str) -> str:
    t = text or ""
    hits = {m.group(0).lower() for m in GERMAN.finditer(t)}
    return "de" if len(hits) >= 2 or (hits and re.search(r"[äöüß]", t)) else "en"



GREETING = re.compile(
    r"^\W*(hi|hello|hallo|hey|hoi|hola|grüezi|gruezi|servus|moin|good (morning|afternoon|evening)|guten (morgen|tag|abend)|salut)\b(\W+(there|zusammen|trustroom|trustli))?\W*$",
    re.I,
)
THANKS = re.compile(
    r"^\W*((ok(ay)?|great|super|cool|perfect|prima|alles klar)\W+)?(thanks?( a lot| so much)?|thank you( so much| very much)?|thx|ty|cheers|merci|danke( schön| vielmals)?|vielen dank)\b(\W+(a lot|so much|you|dir|ihnen))?\W*$",
    re.I,
)
ACK = re.compile(
    r"^\W*(ok(ay)?|alright|cool|nice|great|super|prima|perfekt|gut|bye|goodbye|tschüss|ciao|see you|ok danke)\W*$",
    re.I,
)


WISH = re.compile(
    r"\b(make|let)\b.{0,30}\b(bills?|debts?|invoices?|reminders?|payments?)\b.{0,20}\b(disappear|go away|vanish)\b"
    r"|\b(get rid of|delete|erase|cancel|wipe( out)?)\b.{0,15}\b(all )?(my )?(bills|debts|invoices)\b"
    r"|\b(rechnungen|schulden|mahnungen)\b.{0,30}\b(verschwinden|weg ?machen|löschen|wegzaubern)\b",
    re.I,
)


def small_talk(text: str) -> str | None:
    t = (text or "").strip()
    if t and len(t) <= 120 and WISH.search(t):
        return "wish"
    if not t or len(t) > 40:
        return None
    if THANKS.match(t):
        return "thanks"
    if GREETING.match(t):
        return "greeting"
    if ACK.match(t):
        return "ack"
    return None


STARTERS = {
    "en": [
        ("Check my month", "Check my month"),
        ("Which bills are due?", "Which bills are due soon?"),
        ("Where does my money go?", "Where does my money go?"),
    ],
    "de": [
        ("Mein Monat im Check", "Check my month"),
        ("Welche Rechnungen sind fällig?", "Welche Rechnungen sind bald fällig?"),
        ("Wohin geht mein Geld?", "Wohin geht mein Geld?"),
    ],
}


def small_talk_reply(
    kind: str, lang: str, first_name: str = ""
) -> tuple[str, list[dict]]:
    name = f" {first_name}" if first_name else ""
    if kind == "greeting":
        text = (
            f"Hallo{name}, was möchten Sie ansehen?"
            if lang == "de"
            else f"Hi{name}, what would you like to look at?"
        )
        asks = [{"label": a, "ask": q} for a, q in STARTERS[lang]]
    elif kind == "thanks":
        text, asks = ("Gern geschehen." if lang == "de" else "You're welcome."), []
    elif kind == "wish":
        text = (
            "Rechnungen verschwinden lassen kann ich leider nicht. Aber ich kann Ihnen zeigen, was bald fällig ist und was Sie bis zum Zahltag decken können. Möchten Sie das?"
            if lang == "de"
            else "I can't make bills disappear, but I can show you what's due and what you can cover until payday. Want that?"
        )
        asks = (
            [
                {
                    "label": "Was ist bald fällig?",
                    "ask": "Welche Rechnungen sind bald fällig?",
                },
                {"label": "Reicht es bis zum Zahltag?", "ask": "Check my month"},
            ]
            if lang == "de"
            else [
                {"label": "What's due soon?", "ask": "Which bills are due soon?"},
                {"label": "Will I make it to payday?", "ask": "Check my month"},
            ]
        )
    else:
        text, asks = (
            (
                "Gut. Fragen Sie einfach, wenn Sie etwas wissen möchten."
                if lang == "de"
                else "Alright. Ask whenever you want to look at something."
            ),
            [],
        )
    return text, asks


def slow_reply(lang: str) -> tuple[str, list[dict]]:
    asks = [{"label": a, "ask": q} for a, q in STARTERS["de" if lang == "de" else "en"]]
    if lang == "de":
        return (
            "Das dauert gerade zu lange. Fragen Sie es bitte nochmals oder kürzer, oder wählen Sie eine dieser Analysen:",
            asks,
        )
    return (
        "That is taking too long right now. Please ask again or a bit shorter, or pick one of these:",
        asks,
    )


def lost_reply(lang: str) -> str:
    if lang == "de":
        return "Dabei kann ich leider nicht helfen. Ich kann Ihre Ausgaben, Rechnungen, Mieten, Eingänge und Dokumente ansehen. Was möchten Sie wissen?"
    return "I can't help with that one. I can look at your spending, bills, rent, incoming payments and documents. What would you like to know?"



MONTHS = {
    "january": 1,
    "jan": 1,
    "januar": 1,
    "february": 2,
    "feb": 2,
    "februar": 2,
    "march": 3,
    "märz": 3,
    "maerz": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "mai": 5,
    "june": 6,
    "juni": 6,
    "jun": 6,
    "july": 7,
    "juli": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oktober": 10,
    "oct": 10,
    "okt": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dezember": 12,
    "dec": 12,
    "dez": 12,
}
NUMWORDS = {
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "nine": 9,
    "twelve": 12,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
    "sechs": 6,
    "neun": 9,
    "zwölf": 12,
}
MONTH_NAME_RX = r"(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")"


def parse_period(text: str) -> dict:
    t = periodwords.normalize(text or "")[0].lower()
    m = re.search(
        r"\b(?:last|past|previous|letzten?|vergangenen?|vorigen?)\s+(\d+|[a-zäöü]+)\s+(?:full\s+)?(?:months?|monate\w*)",
        t,
    )
    if m:
        raw = m.group(1)
        n = int(raw) if raw.isdigit() else NUMWORDS.get(raw)
        if n:
            return {"months": max(2, min(24, n)), "rolling": True}
    if re.search(
        r"\b(last|previous|past|letzten?|vergangenen?|vorigen?|vormonat)\s*(month|monat)?\b",
        t,
    ) and re.search(
        r"\b(last|previous|letzten?|vergangenen?|vorigen?)\s+(month|monat\w*)|\bvormonat|\bletzte[nrm]?\s+monat",
        t,
    ):
        return {"period": "last_month"}
    if re.search(
        r"\b(this|current|diesen|aktuellen|laufenden|dieser)\s+(month|monat\w*)|\bso far\b|\bthis month\b|\bbisher\b",
        t,
    ):
        return {"period": "this_month"}
    if wk := week_of(t):
        return {"week": wk}
    if re.search(r"\b(this year|dieses jahr|year to date|seit januar|ytd)\b", t):
        return {"period": "this_year"}
    m = re.search(rf"\b(?:in|im|for|during|für|von)\s+({MONTH_NAME_RX})\b", t)
    if m:
        return {"month": MONTHS[m.group(1)]}
    return {}


LAST_WEEK_RX = re.compile(
    r"\b(last|previous|past)\s+week\b|\b(letzte|vergangene|vorige|letscht[ie]?)\s+(woche|wuche)\b",
    re.I,
)
THIS_WEEK_RX = re.compile(
    r"\b(this|current)\s+week\b|\b(diese|dieser|in dieser|dä|die)\s+(woche|wuche)\b",
    re.I,
)


def week_of(text: str) -> str | None:
    """'last week' is the calendar week before this one (Monday to Sunday); 'this week' runs from Monday to today."""
    text = periodwords.normalize(text or "")[0]
    if LAST_WEEK_RX.search(text or ""):
        return "last"
    if THIS_WEEK_RX.search(text or ""):
        return "this"
    return None


def week_window(today: date, which: str) -> tuple[str, str, str]:
    monday = today - timedelta(days=today.weekday())
    if which == "this":
        return monday.isoformat(), today.isoformat(), "since"
    return (
        (monday - timedelta(days=7)).isoformat(),
        (monday - timedelta(days=1)).isoformat(),
        "since",
    )


def resolve_window(
    params: dict, today: date, default_months: int = 6
) -> tuple[str, str, str]:
    if params.get("week") in ("last", "this"):
        return week_window(today, params["week"])
    if params.get("month"):
        mo = int(params["month"])
        y = today.year if mo <= today.month else today.year - 1
        first = date(y, mo, 1)
        end = date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)
        return first.isoformat(), min(end, today).isoformat(), "month"
    period = params.get("period")
    if period == "this_month":
        return today.replace(day=1).isoformat(), today.isoformat(), "this_month"
    if period == "this_year":
        return date(today.year, 1, 1).isoformat(), today.isoformat(), "this_year"
    if period == "last_month":
        a, b = analysis.last_month(today)
        return a, b, "month"
    n = int(params.get("months") or default_months)
    if params.get("rolling"):
        return rolling_window(today, max(1, min(24, n)))
    a, b = analysis.months_back(today, max(1, min(24, n)))
    return a, b, "months" if n > 1 else "month"


def rolling_window(today: date, n: int) -> tuple[str, str, str]:
    """'The last N months' as a customer means it: the same day N months ago up to today."""
    return analysis.same_day_back(today, n).isoformat(), today.isoformat(), "rolling"


def booking_list(rows: list[dict], lang: str) -> str:
    de = lang == "de"
    out = []
    for r in rows[:3]:
        d = payday.day_label(date.fromisoformat(r["date"]), lang)
        who = (r.get("counterparty") or "").strip()
        out.append(
            f"{'am' if de else 'on'} {d}"
            + (f" {'an' if de else 'to'} {who}" if who else "")
        )
    return ", ".join(out)


def full_months_note(
    led,
    label: str,
    rolling_total: float,
    full_rows: list[dict],
    start: str,
    end: str,
    lang: str,
) -> str:
    full_total = round(sum(abs(float(r["amount"])) for r in full_rows), 2)
    diff = abs(rolling_total - full_total)
    if diff < 20 or diff < 0.1 * max(abs(rolling_total), abs(full_total)):
        return ""
    fid = led.add_figure(
        f"{label} full months {start} to {end}", full_total, "CHF", _ids(full_rows)
    )
    when = window_phrase(start, end, "months", lang)
    return (
        f" In den vollen Monaten {when.removeprefix('von ')} waren es {ph(fid)}."
        if lang == "de"
        else f" Over the full months {when.removeprefix('from ')} it was {ph(fid)}."
    )


def window_phrase(start: str, end: str, kind: str, lang: str) -> str:
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    if kind == "rolling":
        n = (e.year - s.year) * 12 + e.month - s.month
        return (
            f"in den letzten {n} Monaten ({payday.day_label(s, 'de')} {s.year} bis {payday.day_label(e, 'de')} {e.year})"
            if lang == "de"
            else f"in the last {n} months ({payday.day_label(s)} {s.year} to {payday.day_label(e)} {e.year})"
        )
    if kind == "since":
        return (
            f"vom {payday.day_label(s, 'de')} bis {payday.day_label(e, 'de')} {e.year}"
            if lang == "de"
            else f"from {payday.day_label(s)} to {payday.day_label(e)} {e.year}"
        )
    if kind == "this_month":
        return (
            f"seit Monatsbeginn ({payday.day_label(s, 'de')} bis {payday.day_label(e, 'de')})"
            if lang == "de"
            else f"so far this month ({payday.day_label(s)} to {payday.day_label(e)})"
        )
    if kind == "this_year":
        return (
            f"seit Jahresbeginn ({payday.day_label(s, 'de')} bis {payday.day_label(e, 'de')} {e.year})"
            if lang == "de"
            else f"this year so far ({payday.day_label(s)} to {payday.day_label(e)} {e.year})"
        )
    if (s.year, s.month) == (e.year, e.month):
        mn = payday.month_name(s, lang)
        return f"im {mn} {s.year}" if lang == "de" else f"in {mn} {s.year}"
    a, b = (
        f"{payday.month_name(s, lang)} {s.year}",
        f"{payday.month_name(e, lang)} {e.year}",
    )
    return f"von {a} bis {b}" if lang == "de" else f"from {a} to {b}"



CATEGORY_DE = {
    "groceries": "Lebensmittel",
    "restaurants_going_out": "Restaurants und Ausgehen",
    "online_shopping": "Online-Shopping",
    "transport": "Verkehr",
    "housing_rent": "Miete",
    "utilities_telecom": "Nebenkosten und Telecom",
    "insurance_health": "Krankenkasse",
    "subscriptions_media": "Abos und Medien",
    "travel": "Reisen",
    "health_pharmacy": "Apotheke und Gesundheit",
    "childcare_education": "Kinderbetreuung und Bildung",
    "taxes": "Steuern",
    "cash": "Bargeld",
    "fees": "Gebühren",
}
FOOD_WORDS = re.compile(r"\b(food|essen|lebensmittel|verpflegung)\b", re.I)
MERCHANT_GROUPS = {
    "clothing": (
        re.compile(
            r"\b(clothes|clothing|clothings|apparel|fashion|kleider|kleidung|bekleidung|mode)\b",
            re.I,
        ),
        "H&M|Zalando|Zara|Globus|PKZ|C&A|Uniqlo|Manor|Mango|About You|Bershka|Ochsner|Dosenbach|Blacksocks|Schuh",
        ("clothing", "Kleider"),
    ),
}


def category_of(text: str) -> tuple[str | None, str | None]:
    """(category, merchant_group) the words point to; 'food' means groceries (restaurants are a category of their own)."""
    for key, (rx, _, _) in MERCHANT_GROUPS.items():
        if rx.search(text or ""):
            return None, key
    if FOOD_WORDS.search(text or ""):
        return "groceries", None
    return categorize.match_category(text), None


PER_STORE = re.compile(
    r"\b(which|what|welche[nm]?|in welchen|bei welchen)\b.{0,30}\b(stores?|shops?|supermarkets?|merchants?|läden|laden|geschäfte\w*|händler\w*|supermärkte\w*)\b"
    r"|\b(per|by|each|pro|je)\s+(store|shop|merchant|supermarket|laden|geschäft|händler)\b",
    re.I,
)
SPEND_VERB = re.compile(
    r"\b(spen[dt]|spending|ausgegeben|ausgeb\w*|ausgaben|kosten\w*|costs?|gebe|gab|wie ?viel|how much)\b"
    r"|\b(paid|pay|gezahlt|bezahlt|zahle)\b.{0,30}\b(at|bei|on|für|for)\b",
    re.I,
)
STOP_TERMS = {
    "money",
    "geld",
    "it",
    "that",
    "this",
    "all",
    "everything",
    "alles",
    "total",
    "spending",
    "things",
    "stuff",
    "me",
    "my",
    "mine",
    "month",
    "monat",
    "year",
    "jahr",
    "the",
    "a",
    "an",
    "lately",
    "so far",
    "bisher",
    "last",
    "this month",
    "the last",
    "chf",
}
PHRASE_END = r"(?:\s+(?:in|im|last|this|during|over|seit|since|between|for the|for|per|each|every|so far|until|bis|total|altogether|im letzten|letzten|diesen|dieses|vor|von|during|within|innerhalb)\b|[?.!,;:]|$)"
AT_PHRASE = re.compile(
    rf"\b(?:at|bei|on|auf|für|for|to|an|with|mit|from|von)\s+(?:the\s+|den\s+|der\s+|dem\s+)?(?P<names>[^?.!,;:]+?){PHRASE_END}",
    re.I,
)


def merchants_in(text: str) -> list[str]:
    t = text or ""
    for m in AT_PHRASE.finditer(t):
        raw = m.group("names").strip()
        if not raw or category_of(raw) != (None, None) or FOOD_WORDS.search(raw):
            continue
        parts = [
            p.strip(" '\"")
            for p in re.split(r"\s*(?:,|&|/|\+|\band\b|\bund\b)\s*", raw, flags=re.I)
            if p.strip()
        ]
        out = [
            re.sub(r"^(the|my|mein\w*|der|die|das)\s+", "", p, flags=re.I)
            for p in parts
            if 2 <= len(p) <= 30
            and len(p.split()) <= 3
            and not re.search(r"\d", p)
            and p.lower() not in STOP_TERMS
        ]
        out = [
            p
            for p in out
            if p and p.lower() not in STOP_TERMS and not MONTHS.get(p.lower())
        ]
        if out:
            return out[:5]
    return []


PLAN_WORDS = re.compile(
    r"\b(want to|wanna|will|would|plan|budget|möchte|werde|goal|ziel|can i|could i|kann ich|könnte ich|should i|afford|leisten|reminder|mahnung|already)\b",
    re.I,
)
AMOUNT_GIVEN = re.compile(
    r"(?<![0-9.'])(?!20[2-3][0-9]\b)[0-9][0-9'.,]{1,}[0-9](?![0-9])|(?<![0-9])[0-9]{2,}(?![0-9])(?!\s*(months|monate))"
)


NARROW = {
    "health": (
        "insurance_health",
        re.compile(r"\b(health|kranken\w*|grundversicherung)", re.I),
        re.compile(
            r"hausrat|haftpflicht|mobiliar|gebäude|kaution|motorfahrzeug|rechtsschutz",
            re.I,
        ),
        False,
        ("Health insurance", "Krankenkasse"),
    ),
    "telecom": (
        "utilities_telecom",
        re.compile(r"\b(mobile|phone|handy|natel|internet|telecom|mobilfunk)\b", re.I),
        re.compile(
            r"swisscom|sunrise|salt|wingo|lebara|yallo|upc|init7|quickline|abo mobile|internet",
            re.I,
        ),
        True,
        ("Mobile and internet", "Handy und Internet"),
    ),
    "power": (
        "utilities_telecom",
        re.compile(r"\b(electricity|power|strom\w*|elektrizität)\b", re.I),
        re.compile(r"ekz|ewz|stadtwerk|elektrizit|strom|bkw|ckw|iwb|energie", re.I),
        True,
        ("Electricity", "Strom"),
    ),
}


def narrow_of(category: str, text: str) -> str | None:
    """Household insurance is not health insurance; electricity is not mobile and internet."""
    for key, (cat, rx, _, _, _) in NARROW.items():
        if cat == category and rx.search(text or ""):
            return key
    return None


def narrow_rows(rows: list[dict], key: str | None) -> list[dict]:
    if key not in NARROW:
        return rows
    _, _, rx, keep, _ = NARROW[key]
    return [
        r
        for r in rows
        if bool(rx.search(f"{r.get('counterparty', '')} {r.get('text', '')}")) == keep
    ]


def spend_filter(text: str) -> dict | None:
    t = text or ""
    if not SPEND_VERB.search(t) or PLAN_WORDS.search(t) or AMOUNT_GIVEN.search(t):
        return None
    cat, group = category_of(t)
    if cat == "housing_rent":
        return None
    params: dict = {}
    if cat:
        params["category"] = cat
        if narrow := narrow_of(cat, t):
            params["narrow"] = narrow
    elif group:
        params["merchants"] = MERCHANT_GROUPS[group][1]
        params["group"] = group
    else:
        names = merchants_in(t)
        if not names:
            return None
        params["merchants"] = "|".join(names)
    params.update(parse_period(t))
    return params




def _ids(rows: list[dict]) -> list[str]:
    return list(dict.fromkeys(r["id"] for r in rows if r.get("id")))


def _matches(row: dict, terms: list[str]) -> bool:
    hay = f"{row.get('counterparty', '')} {row.get('text', '')}".lower()
    return any(
        re.search(r"(?<![a-z0-9])" + re.escape(t.lower()), hay) for t in terms if t
    )


def join_names(names: list[str], de: bool) -> str:
    if len(names) < 2:
        return "".join(names)
    return ", ".join(names[:-1]) + (" und " if de else " and ") + names[-1]


def _title(name: str) -> str:
    return (
        name
        if any(c.isupper() for c in name[1:]) or "&" in name
        else name[:1].upper() + name[1:]
    )


async def spending_filtered(run: Run, params: dict) -> Ledger:
    category = (
        params.get("category")
        if params.get("category") in categorize.CATEGORIES
        else None
    )
    terms = [
        t.strip() for t in str(params.get("merchants") or "").split("|") if t.strip()
    ][:6]
    group = params.get("group") if params.get("group") in MERCHANT_GROUPS else None
    if not category and not terms:
        raise ValueError("a category or a merchant is needed")
    start, end, kind = resolve_window(params, run.today, 6 if terms else 3)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    led = run.ledger
    de = run.lang == "de"
    own = next(
        (
            acc
            for acc in run.ctx.accounts
            if len(terms) == 1
            and _matches({"counterparty": acc.get("name") or "", "text": ""}, terms)
        ),
        None,
    )
    if own and not category:
        return await _moved_to_own_account(run, own, terms[0], start, end, kind, params)
    cid = run.ctx.customer_id
    if category:
        narrow = (
            params.get("narrow")
            if params.get("narrow") in NARROW
            and NARROW[params["narrow"]][0] == category
            else None
        )
        rows = narrow_rows(
            [
                r
                for r in purchases
                if (c := categorize.categorize(r, cid)) and c.category == category
            ],
            narrow,
        )
        label = (
            CATEGORY_DE.get(category, categorize.category_label(category))
            if de
            else categorize.category_label(category)
        )
        if narrow:
            label = NARROW[narrow][4][1 if de else 0]
        keep = {"category": category, **({"narrow": narrow} if narrow else {})}
    else:
        rows = [r for r in purchases if _matches(r, terms)]
        label = (
            (MERCHANT_GROUPS[group][2][1 if de else 0])
            if group
            else join_names([_title(t) for t in terms], de)
        )
        keep = {"merchants": "|".join(terms), **({"group": group} if group else {})}
    for key in ("month", "months", "period", "rolling", "week"):
        if params.get(key):
            keep[key] = params[key]
    when = window_phrase(start, end, kind, run.lang)
    total = led.add_figure(
        f"Spending {label} {start} to {end}", analysis.sum_abs(rows), "CHF", _ids(rows)
    )
    if params.get("by") == "merchant" and category and rows:
        keep["by"] = "merchant"
        groups: dict[str, list[dict]] = {}
        for r in rows:
            groups.setdefault((r["counterparty"] or r["text"][:30]).strip(), []).append(
                r
            )
        ranked = sorted(groups.items(), key=lambda kv: -analysis.sum_abs(kv[1]))
        if len(ranked) > 8:
            ranked = ranked[:7] + [
                ("Andere" if de else "Other", [r for _, rs in ranked[7:] for r in rs])
            ]
        points = []
        for name, rs in ranked:
            fid = led.add_figure(
                f"Spending {label} at {name} {start} to {end}",
                analysis.sum_abs(rs),
                "CHF",
                _ids(rs),
            )
            points.append({"label": name, "fig": fid, "booking_ids": _ids(rs)})
        top = points[0]
        summary = (
            f"Am meisten für {label} haben Sie {when} bei {top['label']} ausgegeben: {ph(top['fig'])} von {ph(total)}."
            if de
            else f"Most of your {label} spending {when} went to {top['label']}: {ph(top['fig'])} of {ph(total)}."
        )
        led.must_use = [total]
        led.fixed_text = True
        return run.finish(
            "spending_filtered",
            keep,
            summary,
            uispec.stack(
                uispec.chart(
                    "bar", f"{label}: " + ("pro Geschäft" if de else "by store"), points
                )
            ),
            rows,
            count=len(rows),
        )
    if not rows:
        summary = (
            f"Bei {label} habe ich {when} keine Ausgaben gefunden ({ph(total)})."
            if de
            else f"I found no spending on {label} {when} ({ph(total)})."
        )
    elif category or group:
        summary = (
            f"Für {label} haben Sie {when} {ph(total)} ausgegeben."
            if de
            else f"You spent {ph(total)} on {label} {when}."
        )
    else:
        summary = (
            f"Bei {label} haben Sie {when} {ph(total)} ausgegeben."
            if de
            else f"At {label} you spent {ph(total)} {when}."
        )
    if rows and len(rows) <= 3:
        summary = summary[:-1] + " (" + booking_list(rows, run.lang) + ")."
    if not any(params.get(k) for k in ("week", "month", "months", "period")):
        summary += (
            " Ihre Frage nennt keinen Zeitraum, den ich erkannt habe; deshalb zeige ich diesen Zeitraum."
            if de
            else " I did not recognise a period in your question, so I used this one."
        )
    if rows and kind == "rolling":
        fa, fb = analysis.months_back(run.today, int(params.get("months") or 3))
        fp, _ = await analysis.spending_rows(run.bank, run.ctx, fa, fb)
        if category:
            fr = narrow_rows(
                [
                    r
                    for r in fp
                    if (c := categorize.categorize(r, cid)) and c.category == category
                ],
                keep.get("narrow"),
            )
        else:
            fr = [r for r in fp if _matches(r, terms)]
        summary += full_months_note(
            led, label, analysis.sum_abs(rows), fr, fa, fb, run.lang
        )
    children: list[dict] = []
    if len(analysis.by_month(rows, start, end)) > 1:
        points = []
        for g in analysis.by_month(rows, start, end):
            fid = led.add_figure(
                f"Spending {label} {g['key']}", g["value"], "CHF", g["booking_ids"]
            )
            points.append(
                {"label": g["key"], "fig": fid, "booking_ids": g["booking_ids"]}
            )
        children.append(
            uispec.chart(
                "bar",
                f"{label}: " + ("Ausgaben pro Monat" if de else "spending per month"),
                points,
            )
        )
    if terms and not category:
        trows = []
        for t in (
            terms
            if not group
            else sorted({r["counterparty"] for r in rows if r["counterparty"]})[:8]
        ):
            rs = [r for r in rows if _matches(r, [t])]
            if group and not rs:
                continue
            fid = led.add_figure(
                f"Spending {t} {start} to {end}", analysis.sum_abs(rs), "CHF", _ids(rs)
            )
            trows.append({"cells": [_title(t), {"fig": fid}], "booking_ids": _ids(rs)})
        if len(trows) > 1:
            children.append(
                uispec.table([("Händler" if de else "Merchant"), "CHF"], trows)
            )
    if category:
        filed = categorize.file_rows(purchases, cid)
        src = categorize.source_note(filed["reasons"].get(category, set()), run.lang)
        if src:
            children.append(uispec.quiet(f"{label}: {src}.", []))
        if category == "groceries":
            rest = [
                r
                for r in purchases
                if (c := categorize.categorize(r, cid))
                and c.category == "restaurants_going_out"
            ]
            rf = led.add_figure(
                f"Spending Restaurants and going out {start} to {end}",
                analysis.sum_abs(rest),
                "CHF",
                _ids(rest),
            )
            children.append(
                uispec.quiet(
                    "Restaurants und Ausgehen sind eine eigene Kategorie:"
                    if de
                    else "Restaurants and going out are a separate category:",
                    [{"label": "", "fig": rf, "booking_ids": _ids(rest)}],
                )
            )
    if not children:
        children.append(uispec.kpi(label, total))
    led.must_use = [total]
    led.fixed_text = True
    return run.finish(
        "spending_filtered",
        keep,
        summary,
        uispec.stack(*children),
        rows,
        count=len(rows),
    )


async def _moved_to_own_account(
    run: Run, acc: dict, term: str, start: str, end: str, kind: str, params: dict
) -> Ledger:
    """A named account of the customer is not a merchant: transfers to it are moved money, not spending."""
    de = run.lang == "de"
    led = run.ledger
    rows = await analysis.fetch_bookings(run.bank, start, end, direction="debit")
    iban = (acc.get("iban") or "").replace(" ", "")
    name = acc.get("name") or term
    moved = [
        r
        for r in rows
        if r["amount"] < 0
        and run.ctx.is_own_transfer(r)
        and (r["cp_iban"] == iban or _matches(r, [name]) or _matches(r, [term]))
        and r["account"] != acc.get("account_id")
    ]
    when = window_phrase(start, end, kind, run.lang)
    total = led.add_figure(
        f"Moved to {name} {start} to {end}", analysis.sum_abs(moved), "CHF", _ids(moved)
    )
    summary = (
        f"{when[:1].upper()}{when[1:]} haben Sie {ph(total)} auf {name} übertragen; Überträge zwischen Ihren eigenen Konten sind keine Ausgaben."
        if de
        else f"{when[:1].upper()}{when[1:]} you moved {ph(total)} to {name}; transfers between your own accounts are not spending."
    )
    led.must_use = [total]
    led.fixed_text = True
    keep = {
        "merchants": term,
        **{k: params[k] for k in ("month", "months", "period") if params.get(k)},
    }
    return run.finish(
        "spending_filtered",
        keep,
        summary,
        uispec.stack(uispec.kpi(("Übertragen" if de else "Moved"), total)),
        moved,
        count=len(moved),
    )



FIXED_SKIP = {
    "housing_rent",
    "insurance_health",
    "taxes",
    "savings_transfers",
    "loan_interest_amortisation",
    "childcare_education",
    "cash",
}


async def recurring_payments(run: Run, params: dict) -> Ledger:
    """Payees that were paid in at least four of the last six full months with a stable amount; scope=subscriptions leaves out rent, insurance, taxes, childcare, loans."""
    scope = "subscriptions" if params.get("scope") == "subscriptions" else "all"
    start, end = analysis.months_back(run.today, 6)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    de = run.lang == "de"
    cid = run.ctx.customer_id
    groups: dict[str, list[dict]] = {}
    for r in purchases:
        key = (r["counterparty"] or r["text"][:30]).strip()
        if key:
            groups.setdefault(key, []).append(r)
    found = []
    for name, rs in groups.items():
        rs.sort(key=lambda r: r["date"])
        months = {r["date"][:7] for r in rs}
        amounts = [abs(r["amount"]) for r in rs]
        if (
            len(months) < 4
            or len(rs) > len(months) * 1.5
            or max(amounts) > 1.6 * min(amounts)
        ):
            continue
        res = categorize.categorize(rs[-1], cid)
        cat = res.category if res else "other"
        if scope == "subscriptions" and cat in FIXED_SKIP:
            continue
        found.append((abs(rs[-1]["amount"]), name, cat, rs))
    found.sort(key=lambda t: -t[0])
    led = run.ledger
    what = (
        (
            "Abos und wiederkehrende Zahlungen"
            if de
            else "subscriptions and recurring payments"
        )
        if scope == "subscriptions"
        else ("wiederkehrende Zahlungen" if de else "recurring payments")
    )
    if not found:
        zero = led.add_figure("Recurring payments per month", 0.0, "CHF")
        summary = (
            f"Ich habe in den letzten sechs Monaten keine {what} gefunden ({ph(zero)})."
            if de
            else f"I found no {what} in the last six months ({ph(zero)})."
        )
        return run.finish(
            "recurring_payments",
            {"scope": scope},
            summary,
            uispec.stack(uispec.kpi(what.capitalize(), zero)),
            [],
            count=0,
        )
    shown = found[:10]
    trows, ids_all = [], []
    figs = []
    for amount, name, cat, rs in shown:
        last3 = rs[-3:]
        fid = led.add_figure(f"{name}: per month", round(amount, 2), "CHF", _ids(last3))
        figs.append(fid)
        ids_all += _ids(last3)
        label = (
            CATEGORY_DE.get(cat, categorize.category_label(cat))
            if de
            else categorize.category_label(cat)
        )
        trows.append(
            {"cells": [name[:40], label, {"fig": fid}], "booking_ids": _ids(last3)}
        )
    total_value = round(sum(a for a, *_ in found), 2)
    total = led.add_figure(
        f"{what.capitalize()} per month in total", total_value, "CHF", ids_all
    )
    n = led.add_figure("Number of recurring payments", float(len(found)), "count")
    top = shown[:3]
    tops = "\n" + "\n".join(
        f"- {name[:30]}: {ph(f)}" for (_, name, _, _), f in zip(top, figs)
    )
    if scope == "subscriptions":
        summary = (
            f"Ihre {ph(n)} Abos und wiederkehrenden Zahlungen kosten rund {ph(total)} pro Monat, am meisten:{tops}"
            if de
            else f"Your {ph(n)} subscriptions and recurring payments cost about {ph(total)} a month, the largest:{tops}"
        )
    else:
        summary = (
            f"Sie haben {ph(n)} wiederkehrende Zahlungen von zusammen rund {ph(total)} pro Monat, am grössten:{tops}"
            if de
            else f"You have {ph(n)} recurring payments of about {ph(total)} a month in total, the largest:{tops}"
        )
    spec = uispec.stack(
        uispec.kpi("Pro Monat" if de else "Per month", total),
        uispec.table(
            ["Empfänger" if de else "Payee", "Kategorie" if de else "Category", "CHF"],
            trows,
        ),
        uispec.quiet(
            "Als wiederkehrend zählt, was in mindestens vier der letzten sechs Monate in ähnlicher Höhe bezahlt wurde."
            if de
            else "Recurring means paid in at least four of the last six months for a similar amount.",
            [],
        ),
    )
    led.must_use = [n, total]
    led.fixed_text = True
    return run.finish(
        "recurring_payments",
        {"scope": scope},
        summary,
        spec,
        [r for *_, rs in found for r in rs[-3:]],
    )




def _clip(d: date, year: int, month: int) -> date:
    day = d.day
    while True:
        try:
            return date(year, month, day)
        except ValueError:
            day -= 1


async def compare_months(run: Run, params: dict) -> Ledger:
    today = run.today
    cur_lo = today.replace(day=1)
    prev_end_month = cur_lo - timedelta(days=1)
    prev_lo = prev_end_month.replace(day=1)
    prev_hi = _clip(today, prev_lo.year, prev_lo.month)
    cur, _ = await analysis.spending_rows(
        run.bank, run.ctx, cur_lo.isoformat(), today.isoformat()
    )
    prev, _ = await analysis.spending_rows(
        run.bank, run.ctx, prev_lo.isoformat(), prev_hi.isoformat()
    )
    de = run.lang == "de"
    cid = run.ctx.customer_id
    fc, fp = categorize.file_rows(cur, cid), categorize.file_rows(prev, cid)
    led = run.ledger
    m1, m0 = payday.month_name(cur_lo, run.lang), payday.month_name(prev_lo, run.lang)
    tag1, tag0 = (
        f"{m1} {cur_lo.year}, 1-{today.day}",
        f"{m0} {prev_lo.year}, 1-{prev_hi.day}",
    )

    def fig(label: str, rows: list[dict]) -> str:
        return led.add_figure(label, analysis.sum_abs(rows), "CHF", _ids(rows))

    cats = sorted(
        (c for c in set(fc["groups"]) | set(fp["groups"]) if c != "other"),
        key=lambda c: -(
            analysis.sum_abs(fc["groups"].get(c, []))
            + analysis.sum_abs(fp["groups"].get(c, []))
        ),
    )[:7]
    t1, t0 = fig(f"Spending, {tag1}", cur), fig(f"Spending, {tag0}", prev)
    diff = round(analysis.sum_abs(cur) - analysis.sum_abs(prev), 2)
    f_d = led.add_figure(
        "Spending: difference between the two months",
        abs(diff),
        "CHF",
        _ids(cur) + _ids(prev),
    )
    groups, rows = [], []
    for c in cats:
        r1, r0 = fc["groups"].get(c, []), fp["groups"].get(c, [])
        label = (
            CATEGORY_DE.get(c, categorize.category_label(c))
            if de
            else categorize.category_label(c)
        )
        a1, a0 = fig(f"{label}, {tag1}", r1), fig(f"{label}, {tag0}", r0)
        groups.append(
            {
                "label": label,
                "bars": [
                    {
                        "label": m0,
                        "flat": f"{label} {m0}",
                        "fig": a0,
                        "booking_ids": _ids(r0),
                    },
                    {
                        "label": m1,
                        "flat": f"{label} {m1}",
                        "fig": a1,
                        "booking_ids": _ids(r1),
                    },
                ],
            }
        )
        rows.append(
            {
                "cells": [label, {"fig": a0}, {"fig": a1}],
                "booking_ids": _ids(r1) + _ids(r0),
            }
        )
    rows.append(
        {
            "cells": [
                "Alle Ausgaben" if de else "All spending",
                {"fig": t0},
                {"fig": t1},
            ],
            "booking_ids": _ids(cur) + _ids(prev),
        }
    )
    same = abs(diff) <= 0.005
    more = diff > 0
    span = f"{payday.day_label(cur_lo, run.lang)} {'bis' if de else 'to'} {payday.day_label(today, run.lang)}"
    span0 = f"{payday.day_label(prev_lo, run.lang)} {'bis' if de else 'to'} {payday.day_label(prev_hi, run.lang)}"
    summary = (
        f"Im {m1} haben Sie bisher ({span}) {ph(t1)} ausgegeben, im {m0} waren es in den gleichen Tagen ({span0}) {ph(t0)}, "
        + (
            "also gleich viel."
            if same
            else f"also {ph(f_d)} {'mehr' if more else 'weniger'}."
        )
        if de
        else f"So far in {m1} ({span}) you spent {ph(t1)}, against {ph(t0)} in the same days of {m0} ({span0}), "
        + ("the same." if same else f"{ph(f_d)} {'more' if more else 'less'}.")
    )
    led.must_use = [t1, t0]
    led.fixed_text = True
    chart = uispec.grouped_bar(
        f"Ausgaben pro Kategorie: {m1} gegenüber {m0}"
        if de
        else f"Spending per category: {m1} against {m0}",
        groups,
        [m0, m1],
    )
    spec = uispec.stack(
        chart, uispec.table([("Kategorie" if de else "Category"), m0, m1], rows)
    )
    return run.finish("compare_months", {}, summary, spec, cur + prev)




async def income_vs_spending(run: Run, params: dict) -> Ledger:
    from . import lifeplan

    try:
        months = max(2, min(12, int(params.get("months") or 6)))
    except (TypeError, ValueError):
        months = 6
    flow = await lifeplan.money_flow(run, months)
    de = run.lang == "de"
    led = run.ledger
    ins = analysis.by_month(flow["money_in"], flow["start"], flow["end"])
    outs = analysis.by_month(flow["purchases"], flow["start"], flow["end"])
    groups = []
    for a, b in zip(ins, outs):
        fi = led.add_figure(f"Money in {a['key']}", a["value"], "CHF", a["booking_ids"])
        fo = led.add_figure(f"Spending {b['key']}", b["value"], "CHF", b["booking_ids"])
        groups.append(
            {
                "label": a["key"],
                "bars": [
                    {
                        "label": "Einnahmen" if de else "Income",
                        "flat": f"{a['key']} " + ("Einnahmen" if de else "income"),
                        "fig": fi,
                        "booking_ids": a["booking_ids"],
                    },
                    {
                        "label": "Ausgaben" if de else "Spending",
                        "flat": f"{a['key']} " + ("Ausgaben" if de else "spending"),
                        "fig": fo,
                        "booking_ids": b["booking_ids"],
                    },
                ],
            }
        )
    tot_in = analysis.sum_abs(flow["money_in"])
    tot_out = analysis.sum_abs(flow["purchases"])
    f_in = led.add_figure(
        f"Money in {flow['start'][:7]} to {flow['end'][:7]}",
        tot_in,
        "CHF",
        _ids(flow["money_in"]),
    )
    f_out = led.add_figure(
        f"Spending {flow['start'][:7]} to {flow['end'][:7]}",
        tot_out,
        "CHF",
        _ids(flow["purchases"]),
    )
    diff = round(tot_out - tot_in, 2)
    f_d = led.add_figure(
        "Spending minus money in",
        abs(diff),
        "CHF",
        _ids(flow["money_in"]) + _ids(flow["purchases"]),
    )
    span = f"{flow['start'][:7]} {'bis' if de else 'to'} {flow['end'][:7]}"
    if abs(diff) <= 0.005:
        verdict = "gleich viel wie" if de else "exactly as much as"
        tail = ""
    elif diff > 0:
        tail = (
            f" Das sind {ph(f_d)} mehr Ausgaben als Einnahmen."
            if de
            else f" That is {ph(f_d)} more going out than coming in."
        )
        verdict = "mehr als" if de else "more than"
    else:
        tail = (
            f" Das sind {ph(f_d)} weniger Ausgaben als Einnahmen."
            if de
            else f" That is {ph(f_d)} less going out than coming in."
        )
        verdict = "weniger als" if de else "less than"
    summary = (
        f"{span}: Einnahmen {ph(f_in)}, Ausgaben {ph(f_out)}.{tail}"
        if de
        else f"{span}: money in {ph(f_in)}, spending {ph(f_out)}.{tail}"
    )
    chart = uispec.grouped_bar(
        f"Einnahmen und Ausgaben pro Monat" if de else "Income and spending per month",
        groups,
        ["Einnahmen", "Ausgaben"] if de else ["Income", "Spending"],
    )
    note = uispec.quiet(
        "Überträge zwischen eigenen Konten und Kreditkartenabrechnungen zählen weder als Einnahmen noch als Ausgaben."
        if de
        else "Transfers between your own accounts and credit card settlements count as neither income nor spending.",
        [],
    )
    led.must_use = [f_in, f_out]
    led.fixed_text = True
    return run.finish(
        "income_vs_spending",
        {"months": months},
        summary,
        uispec.stack(chart, note),
        flow["money_in"] + flow["purchases"],
    )



NEXT_SALARY = re.compile(
    r"\b(when|wann)\b.{0,40}\b(next |nächste[rn]? |kommt |is |ist |do i get |bekomme ich |erhalte ich )?(salary|payday|pay day|paycheck|pay check|lohn|gehalt|paid|bezahlt)\b"
    r"|\b(next|nächste[rn]?)\s+(salary|payday|pay ?check|lohn|gehalt|lohnzahlung)\b",
    re.I,
)


async def next_salary(run: Run, params: dict) -> Ledger:
    start = analysis.same_day_back(run.today, 13).isoformat()
    main = payday.main_account(run.ctx)
    rows = await analysis.fetch_bookings(
        run.bank,
        start,
        run.today.isoformat(),
        account=(main or {}).get("account_id"),
        direction="credit",
    )
    salaries = sorted(
        [
            r
            for r in rows
            if r["type"] == "salary" and not payday.THIRTEENTH.search(r["text"])
        ],
        key=lambda r: r["date"],
        reverse=True,
    )
    led = run.ledger
    de = run.lang == "de"
    due = payday.next_salary_date(salaries, run.today)
    if not salaries or due is None:
        zero = led.add_figure("Salary credits in the last 13 months", 0.0, "count")
        summary = (
            f"Ich finde keine Lohneingänge in den letzten Monaten ({ph(zero)}), darum kann ich den nächsten nicht abschätzen."
            if de
            else f"I find no salary credits in the last months ({ph(zero)}), so I cannot estimate the next one."
        )
        return run.finish(
            "next_salary",
            {},
            summary,
            uispec.stack(uispec.kpi("Lohneingänge" if de else "Salary credits", zero)),
            [],
            count=0,
        )
    last3 = salaries[:3]
    amount = round(float(median(r["amount"] for r in last3)), 2)
    fa = led.add_figure("Expected salary", amount, "CHF", _ids(last3))
    summary = (
        f"Ihr nächster Lohn wird am {payday.day_label(due, 'de')} erwartet, rund {ph(fa)}."
        if de
        else f"Your next salary is expected on {payday.day_label(due)}, about {ph(fa)}."
    )
    spec = uispec.stack(uispec.kpi("Erwarteter Lohn" if de else "Expected salary", fa))
    led.must_use = [fa]
    led.fixed_text = True
    return run.finish("next_salary", {}, summary, spec, last3)



MORTGAGE_MONTHLY = re.compile(
    r"\b(mortgage|hypothek\w*)\b.{0,40}\b(payment|cost|costs|per month|a month|each month|monthly|monatlich|pro monat|im monat|rate|zahlung|kosten|raten?)\b"
    r"|\b(monthly|monatlich\w*|per month|pro monat)\b.{0,30}\b(mortgage|hypothek\w*)\b"
    r"|\b(mortgage|hypothek\w*)\b.{0,40}\bwhen\b.{0,40}\b(fixed|rate)\b.{0,20}\bend\b",
    re.I,
)


async def mortgage_monthly(run: Run, params: dict) -> Ledger:
    loans = (await run.bank.get("/loans")).get("items", [])
    start = analysis.same_day_back(run.today, 12).isoformat()
    tx = (
        await run.bank.get(
            "/loan-transactions",
            {"from": start, "to": run.today.isoformat(), "limit": 1000},
        )
    ).get("items", [])
    tx = [
        t for t in tx if start <= (t.get("value_date") or "") <= run.today.isoformat()
    ]
    led = run.ledger
    de = run.lang == "de"
    if not loans:
        zero = led.add_figure("Mortgage per month", 0.0, "CHF", source_api="loans")
        summary = (
            f"Ich finde keine Hypothek ({ph(zero)})."
            if de
            else f"I find no mortgage ({ph(zero)})."
        )
        return run.finish(
            "mortgage_monthly",
            {},
            summary,
            uispec.stack(uispec.kpi("Hypothek" if de else "Mortgage", zero)),
            [],
            count=0,
        )
    interest = [t for t in tx if t.get("type") == "interest"]
    amort = [t for t in tx if t.get("type") == "amortisation"]
    ids_i = [t["booking_id"] for t in interest if t.get("booking_id")]
    ids_a = [t["booking_id"] for t in amort if t.get("booking_id")]
    f_i = led.add_figure(
        "Mortgage interest per month, average of the last 12 months",
        round(sum(float(t["amount"]) for t in interest) / 12, 2),
        "CHF",
        ids_i,
        source_api="loan-transactions",
    )
    f_a = led.add_figure(
        "Mortgage repayment per month, average of the last 12 months",
        round(sum(float(t["amount"]) for t in amort) / 12, 2),
        "CHF",
        ids_a,
        source_api="loan-transactions",
    )
    f_t = led.add_figure(
        "Mortgage per month, interest and repayment",
        round(
            (
                sum(float(t["amount"]) for t in interest)
                + sum(float(t["amount"]) for t in amort)
            )
            / 12,
            2,
        ),
        "CHF",
        ids_i + ids_a,
        source_api="loan-transactions",
    )
    due = sorted(
        (
            ln
            for ln in loans
            if (ln.get("maturity_date") or "") >= run.today.isoformat()
            and ln.get("rate_type") == "fixed"
        ),
        key=lambda ln: ln["maturity_date"],
    )
    nxt = due[0] if due else None
    rows = []
    for ln in sorted(loans, key=lambda ln: ln.get("maturity_date") or "9999"):
        bal = led.add_figure(
            f"{ln['loan_id']} balance", float(ln["balance"]), "CHF", source_api="loans"
        )
        rows.append(
            {
                "cells": [
                    ln.get("product") or ln.get("facility_name", ln["loan_id"])[:40],
                    ln.get("maturity_date") or "",
                    {"fig": bal},
                ],
                "booking_ids": [],
            }
        )
    tot_bal = led.add_figure(
        "Total mortgage balance",
        round(sum(float(ln["balance"]) for ln in loans), 2),
        "CHF",
        source_api="loans",
    )
    rows.append({"cells": ["Total", "", {"fig": tot_bal}], "booking_ids": []})
    summary = (
        f"Ihre Hypothek kostet rund {ph(f_t)} pro Monat ({ph(f_i)} Zins und {ph(f_a)} Amortisation, Durchschnitt des letzten Jahres; die Zahlungen werden quartalsweise gebucht)."
        if de
        else f"Your mortgage costs about {ph(f_t)} a month ({ph(f_i)} interest and {ph(f_a)} repayment, average over the last year; the payments are booked quarterly)."
    )
    if nxt:
        nb = next(
            f["id"] for f in led.figures if f["label"] == f"{nxt['loan_id']} balance"
        )
        summary += (
            f" Der nächste feste Zins läuft am {nxt['maturity_date']} aus (Saldo {ph(nb)})."
            if de
            else f" The next fixed rate ends on {nxt['maturity_date']} (balance {ph(nb)})."
        )
    spec = uispec.stack(
        uispec.kpi("Pro Monat" if de else "Per month", f_t),
        uispec.table(
            ["Tranche", "Ende" if de else "Ends", "Saldo" if de else "Balance"], rows
        ),
    )
    led.must_use = [f_t]
    led.fixed_text = True
    return run.finish("mortgage_monthly", {}, summary, spec, [], count=len(loans))



SUBSCRIPTIONS = re.compile(
    r"\b(subscriptions?|abos?|abonnements?|recurring|wiederkehrend\w*|standing orders?|dauerauftr\w*|regelmässig\w*|regelmaessig\w*|fixed costs?|fixkosten)\b",
    re.I,
)
RECURRING_Q = re.compile(
    r"\b(subscriptions?|abos?|abonnements?)\b|\brecurring\b|\bwiederkehrend\w*|\b(monthly|regular|regelmässig\w*) (payments?|costs?|zahlungen|kosten)\b|\bfixkosten\b|\bwhat (do|am) i (pay|paying) (every|each) month\b",
    re.I,
)
COMPARE_MONTHS = re.compile(
    r"\b(compar\w*|vs\.?|versus|against|gegen\w*|vergleich\w*)\b.{0,50}\b(last|previous|prior|vorig\w*|letzt\w*|vergangen\w*|vormonat)\b.{0,15}\b(month|monat)?"
    r"|\b(this|diesen|dieser) (month|monat)\b.{0,30}\b(vs\.?|versus|against|than|compared|gegen\w*)\b"
    r"|\b(more|less|mehr|weniger)\b.{0,30}\b(than|als)\b.{0,15}\b(last|previous|letzten|vorigen)\s+(month|monat)\b",
    re.I,
)
INCOME_VS = re.compile(
    r"\b(income|earn\w*|einnahmen|einkommen|verdien\w*|money in|lohn)\b.{0,40}\b(vs\.?|versus|against|and|und|than|gegen\w*|compared|oder)\b.{0,40}\b(expens\w*|spend\w*|ausgaben|spent|ausgeb\w*|costs?|kosten)\b"
    r"|\b(expens\w*|spend\w*|ausgaben|spent)\b.{0,40}\b(vs\.?|versus|against|and|und|than|gegen\w*|compared)\b.{0,40}\b(income|earn\w*|einnahmen|einkommen|verdien\w*)\b"
    r"|\b(spend\w*|ausgeb\w*|gebe ich)\b.{0,25}\b(more|mehr)\b.{0,25}\b(than|als)\b.{0,15}\b(i |ich )?(earn|make|verdien\w*|einnehme\w*|income|einkommen)\b",
    re.I,
)


CUT_PERCENT = re.compile(
    r"(cut|reduce|lower|decrease|trim|save|spare|senk\w*|reduzier\w*|kürz\w*|einsparen|sparen)"
    + ".{0,40}"
    + r"(spending|expenses|costs?|ausgaben|kosten|budget)"
    + ".{0,15}?"
    + r"(?:by|um)?\s*(\d{1,2})\s?(?:%|percent|prozent)",
    re.I,
)


def route(text: str) -> tuple[str, dict] | None:
    q = text or ""
    if len(q) > 220:
        return None
    if (m := CUT_PERCENT.search(q)) and 0 < int(m.group(3)) < 90:
        return "savings_ideas", {"percent": int(m.group(3))}
    if BALANCE_LOWER.search(q):
        return "balance_change", {}
    if BIGGEST.search(q) and not re.search(
        r"year|jahr|bill|rechnung|upcoming|due|fällig", q, re.I
    ):
        return "largest_payments", parse_period(q)
    if INCOME_VS.search(q):
        n = parse_period(q).get("months")
        return "income_vs_spending", ({"months": n} if n else {})
    if COMPARE_MONTHS.search(q) and not re.search(r"\b(year|jahr|vorjahr)\b", q, re.I):
        return "compare_months", {}
    if MORTGAGE_MONTHLY.search(q) and not re.search(
        r"interest (paid|in \d{4})|zinsen? (in|\d{4})|\b20\d\d\b", q, re.I
    ):
        return "mortgage_monthly", {}
    if NEXT_SALARY.search(q) and not re.search(
        r"\b(until|till|bis|left|übrig|reicht|enough)\b", q, re.I
    ):
        return "next_salary", {}
    if (
        RECURRING_Q.search(q)
        and re.search(
            r"\b(what|which|how much|list|show|costing|cost|my|welche|wie viel|wieviel|zeig\w*|kosten|habe ich|are)\b",
            q,
            re.I,
        )
        and not re.search(
            r"more expensive|increase|teurer|erhöh|gestiegen|price", q, re.I
        )
    ):
        scope = (
            "subscriptions"
            if re.search(r"\b(subscriptions?|abos?|abonnements?)\b", q, re.I)
            else "all"
        )
        return "recurring_payments", {"scope": scope}
    flt = spend_filter(q)
    if flt:
        return "spending_filtered", flt
    if PER_STORE.search(q) and len(q) < 60 and demo.on():
        # a bare "which stores?" follow-up assumes groceries (the savings option the demo picks); routing does not see the history.
        return "merchants_in_category", {
            "category": "groceries",
            "period": "last_3_months",
        }
    return None



RECIPES = {
    "spending_filtered": spending_filtered,
    "recurring_payments": recurring_payments,
    "compare_months": compare_months,
    "income_vs_spending": income_vs_spending,
    "next_salary": next_salary,
    "mortgage_monthly": mortgage_monthly,
}
TITLES = {
    "spending_filtered": "Spending filtered",
    "recurring_payments": "Recurring payments",
    "compare_months": "This month vs last month",
    "income_vs_spending": "Income vs spending",
    "next_salary": "Next salary",
    "mortgage_monthly": "Mortgage per month",
}
CATALOG = {
    "spending_filtered": (
        "how much was spent in ONE category (food or groceries, restaurants, transport, clothing, ...) or at NAMED merchants (Migros, Amazon and Zalando) in a named period such as last month, in October, the last 3 months. The answer is the total of exactly that filter, never the total of all spending",
        "category (optional) or merchants (names separated by |), and the period as month=1..12, months=N or period=last_month|this_month",
    ),
    "recurring_payments": (
        "what recurring payments or subscriptions the customer has and what they cost per month in total (Netflix, gym, phone, insurance, rent)",
        "scope=subscriptions when only subscriptions are asked for, else all",
    ),
    "compare_months": (
        "this month so far against last month (same days), per category, as bars side by side. Not for this year against last year",
        "",
    ),
    "income_vs_spending": (
        "income against spending per month over the last months: do I spend more than I earn, income vs expenses, money in against money out",
        "months=2..12 (default 6)",
    ),
    "next_salary": (
        "WHEN the next salary arrives and about how much: one sentence with the date and the usual amount. Not for did my salary arrive (that is credit_check) and not for how much is left until payday (that is cash_until_salary)",
        "",
    ),
    "mortgage_monthly": (
        "what the mortgage costs per month (interest plus repayment) and when the fixed rate ends; Marco's monthly mortgage payment",
        "",
    ),
}
RECIPE_PARAMS: dict[str, set] = {
    "spending_filtered": {"category", "merchants", "month", "months", "period"},
    "recurring_payments": {"scope"},
    "income_vs_spending": {"months"},
}



ARRIVAL = re.compile(
    r"\b(remind|tell|let|notify|alert|inform|ping|erinner\w*|sag\w*|melde\w*|benachrichtig\w*)\b.{0,14}\b(me|us|mich|mir|uns)\b.{0,14}"
    r"\b(when|once|as soon as|if|sobald|wenn|falls)\b(?P<what>.{3,90}?)\b(arriv\w*|comes? in|came in|is in|lands?|received?|eingeh\w*|eingegangen|ankomm\w*|eintreff\w*|kommt|ist da|gutgeschrieben)",
    re.I,
)
ARRIVAL_KINDS = (
    (
        re.compile(
            r"child support|unterhalt|alimente|alimony|maintenance|kinderzulage", re.I
        ),
        "child_support",
    ),
    (re.compile(r"\b(salary|lohn|gehalt|pay ?check)\b", re.I), "salary"),
)


def arrival_request(text: str) -> str | None:
    m = ARRIVAL.search(text or "")
    if not m:
        return None
    for rx, kind in ARRIVAL_KINDS:
        if rx.search(m.group("what")):
            return kind
    return None


PAYSLIP = re.compile(
    r"\b(pay ?slips?|pay ?stubs?|lohnabrechnung\w*|lohnausweis\w*|gehaltsabrechnung\w*|lohnzettel\w*|salary statement)\b",
    re.I,
)
PAYSLIP_FILE = re.compile(
    r"payslip|lohnabrechnung|gehaltsabrechnung|lohnausweis|lohnzettel", re.I
)


def stored_payslip(items: list[dict]) -> str | None:
    hits = [
        d
        for d in items
        if PAYSLIP_FILE.search(f"{d.get('filename', '')} {d.get('description', '')}")
    ]
    hits.sort(
        key=lambda d: str(
            d.get("uploaded_at") or d.get("created_at") or d.get("filename") or ""
        ),
        reverse=True,
    )
    return hits[0].get("id") if hits else None


NO_PAYSLIP = {
    "en": "I don't see a payslip among your stored documents yet. Add yours with the upload button (there is a sample payslip too) and I'll explain it.",
    "de": "Ich finde noch keine Lohnabrechnung unter Ihren Dokumenten. Laden Sie Ihre hoch (es gibt auch eine Beispiel-Lohnabrechnung), dann erkläre ich sie Ihnen.",
}

PLAN_HINTS = (
    " Examples: what did I spend on food last month = recipe_spending_filtered(category=groceries, period=last_month); how much did I spend at Migros = recipe_spending_filtered(merchants=Migros); "
    "Amazon and Zalando in the last 3 months = recipe_spending_filtered(merchants=Amazon|Zalando, months=3); what are my subscriptions or recurring payments = recipe_recurring_payments; "
    "when is my next salary = recipe_next_salary; compare this month with last month = recipe_compare_months; income vs expenses or do I spend more than I earn = recipe_income_vs_spending; "
    "what does my mortgage cost per month = recipe_mortgage_monthly. Greetings, thanks and chit-chat are no_recipe. A category or merchant question is NEVER recipe_spending_by_month or recipe_spending_by_category (those show all spending)."
)



BIGGEST = re.compile(
    r"\b(biggest|largest|highest|greatest|top|grösste\w*|groesste\w*|höchste\w*|hoechste\w*)\b.{0,25}\b(payments?|expenses?|expenditures?|spending|purchases?|bills?|debits?|ausgaben?|zahlung\w*|posten|kosten)\b",
    re.I,
)
BALANCE_LOWER = re.compile(
    r"\b(why|warum|wieso|weshalb)\b.{0,50}\b(balance|kontostand|saldo|konto)\b.{0,40}\b(lower|less|down|dropped|smaller|tiefer|niedriger|weniger|gesunken|kleiner)\b"
    r"|\b(balance|kontostand|saldo)\b.{0,30}\b(lower|less|down|dropped|tiefer|niedriger|weniger|gesunken)\b.{0,30}\b(than|compared|vs|als|gegenüber|verglichen)\b",
    re.I,
)


async def largest_payments(run: Run, params: dict) -> Ledger:
    start, end, kind = resolve_window(params, run.today, 1)
    if (
        not params.get("month")
        and not params.get("months")
        and not params.get("period")
    ):
        start, end, kind = (
            run.today.replace(day=1).isoformat(),
            run.today.isoformat(),
            "this_month",
        )
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    de = run.lang == "de"
    led = run.ledger
    when = window_phrase(start, end, kind, run.lang)
    if not purchases:
        zero = led.add_figure(f"Spending {start} to {end}", 0.0, "CHF")
        summary = (
            f"Ich finde {when} keine Zahlungen ({ph(zero)})."
            if de
            else f"I find no payments {when} ({ph(zero)})."
        )
        return run.finish(
            "largest_payments",
            {},
            summary,
            uispec.stack(uispec.kpi("Ausgaben" if de else "Spending", zero)),
            [],
            count=0,
        )
    top = sorted(purchases, key=lambda r: -abs(r["amount"]))[:5]
    figs, rows = [], []
    for r in top:
        name = (r["counterparty"] or r["text"][:30]).strip()
        f = led.add_figure(f"{name}, {r['date']}", abs(r["amount"]), "CHF", [r["id"]])
        figs.append((f, name, r))
        rows.append(
            {"cells": [name[:40], r["date"], {"fig": f}], "booking_ids": [r["id"]]}
        )
    f1, n1, r1 = figs[0]
    summary = (
        f"Ihre grösste Zahlung {when} war {ph(f1)} an {n1} am {payday.day_label(date.fromisoformat(r1['date']), 'de')}."
        if de
        else f"Your biggest payment {when} was {ph(f1)} to {n1} on {payday.day_label(date.fromisoformat(r1['date']))}."
    )
    if len(figs) > 1:
        f2, n2, _ = figs[1]
        summary += f" Danach: {n2} ({ph(f2)})." if de else f" Next: {n2} ({ph(f2)})."
    spec = uispec.stack(
        uispec.table(
            ["Empfänger" if de else "Payee", "Datum" if de else "Date", "CHF"], rows
        )
    )
    led.must_use = [f1]
    led.fixed_text = True
    return run.finish(
        "largest_payments",
        {k: v for k, v in params.items() if k in ("month", "months", "period")},
        summary,
        spec,
        top,
    )


async def balance_change(run: Run, params: dict) -> Ledger:
    main = payday.main_account(run.ctx)
    de = run.lang == "de"
    led = run.ledger
    if not main:
        raise ValueError("no account")
    d0 = analysis.same_day_back(run.today, 1)
    rows = await analysis.fetch_bookings(
        run.bank,
        (d0 + timedelta(days=1)).isoformat(),
        run.today.isoformat(),
        account=main["account_id"],
    )
    now = payday.balance_of(main)
    moved = round(sum(r["amount"] for r in rows), 2)
    then = round(now - moved, 2)
    name = main.get("name") or "account"
    f_now = led.add_figure(
        f"{name} balance today", round(now, 2), "CHF", source_api="accounts"
    )
    f_then = led.add_figure(
        f"{name} balance on {d0.isoformat()}",
        then,
        "CHF",
        _ids(rows),
        source_api="accounts",
    )
    diff = round(now - then, 2)
    f_d = led.add_figure(
        f"{name}: change since {d0.isoformat()}", abs(diff), "CHF", _ids(rows)
    )
    groups: dict[tuple[str, bool], list[dict]] = {}
    for r in rows:
        key = ((r["counterparty"] or r["text"][:30]).strip(), r["amount"] > 0)
        groups.setdefault(key, []).append(r)
    ranked = sorted(
        groups.items(), key=lambda kv: -abs(sum(x["amount"] for x in kv[1]))
    )[:5]
    trows, parts = [], []
    for (who, incoming), rs in ranked:
        total = round(abs(sum(x["amount"] for x in rs)), 2)
        f = led.add_figure(
            f"{who}: {'in' if incoming else 'out'} since {d0.isoformat()}",
            total,
            "CHF",
            _ids(rs),
        )
        trows.append(
            {
                "cells": [
                    who[:40],
                    ("Eingang" if de else "In")
                    if incoming
                    else ("Ausgang" if de else "Out"),
                    {"fig": f},
                ],
                "booking_ids": _ids(rs),
            }
        )
        if len(parts) < 3 and (incoming == (diff > 0)):
            parts.append(f"{who} ({ph(f)})")
    day = payday.day_label(d0, run.lang)
    if abs(diff) <= 0.005:
        summary = (
            f"Ihr {name} steht mit {ph(f_now)} gleich wie am {day} ({ph(f_then)})."
            if de
            else f"Your {name} holds {ph(f_now)}, the same as on {day} ({ph(f_then)})."
        )
    else:
        lower = diff < 0
        summary = (
            f"Ihr {name} steht heute bei {ph(f_now)}, am {day} waren es {ph(f_then)}: {ph(f_d)} {'weniger' if lower else 'mehr'}, vor allem wegen "
            + ", ".join(parts)
            + "."
            if de
            else f"Your {name} holds {ph(f_now)} today against {ph(f_then)} on {day}: {ph(f_d)} {'lower' if lower else 'higher'}, mainly because of "
            + ", ".join(parts)
            + "."
        )
    spec = uispec.stack(
        uispec.table(["Gegenpartei" if de else "Counterparty", "", "CHF"], trows)
    )
    led.must_use = [f_now, f_then]
    led.fixed_text = True
    return run.finish("balance_change", {}, summary, spec, rows)


RECIPES.update({"largest_payments": largest_payments, "balance_change": balance_change})
TITLES.update(
    {"largest_payments": "Largest payments", "balance_change": "Balance change"}
)
CATALOG.update(
    {
        "largest_payments": (
            "the biggest single payments in a period and to whom (biggest payment in November, largest expenses this month); each with payee and date",
            "period=this_month|last_month or month=1..12 or months=N",
        ),
        "balance_change": (
            "why is my balance lower (or higher) than a month ago: balance today against the same day last month and the biggest movements in between",
            "",
        ),
    }
)
RECIPE_PARAMS.update({"largest_payments": {"month", "months", "period"}})
