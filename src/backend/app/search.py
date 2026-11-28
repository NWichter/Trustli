
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import analysis, payday, periodwords, uispec
from .freeform import (
    MONTHS,
    booking_list,
    full_months_note,
    rolling_window,
    week_of,
    week_window,
    window_phrase,
)
from .recipes import Run, ph


@dataclass
class Synonym:
    rx: re.Pattern
    label: tuple[str, str]
    terms: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    exclude: re.Pattern | None = None
    direction: str | None = None
    statement: bool = False
    family: bool = False


def _rx(p: str) -> re.Pattern:
    return re.compile(p, re.I)


HEALTH_TERMS = (
    "krankenversicherung",
    "krankenkasse",
    "kpt",
    "helsana",
    "assura",
    "css",
    "sanitas",
    "swica",
    "visana",
    "concordia",
    "groupe mutuel",
    "ökk",
    "atupri",
    "sympany",
    "egk",
    "kolping",
    "agrisano",
)
NOT_HEALTH = _rx(
    r"hausrat|haftpflicht|mobiliar|gebäude|kaution|motorfahrzeug|auto ?versicherung|reiseversicherung|rechtsschutz"
)

SYNONYMS: tuple[Synonym, ...] = (
    Synonym(
        _rx(
            r"\b(visa|master ?card|credit ?card|kredit ?karte\w*|card (bill|statement)|karten ?abrechnung\w*)\b.{0,25}\b(bill|statement|invoice|rechnung|abrechnung|debit\w*|belastung)|\b(kreditkartenrechnung\w*|kreditkartenabrechnung\w*|visa ?(bill|rechnung|abrechnung))\b"
        ),
        ("credit card bill", "Kreditkartenrechnung"),
        types=("card_settlement",),
        statement=True,
    ),
    Synonym(
        _rx(
            r"\b(health insurance|krankenkas+e\w*|krankenversicherung\w*|kk[- ]?prämie\w*|grundversicherung)\b"
        ),
        ("health insurance", "Krankenkasse"),
        terms=HEALTH_TERMS,
        exclude=NOT_HEALTH,
    ),
    Synonym(
        _rx(r"\b(gym|fitness\w*|fitnessstudio\w*|fitnesscenter\w*)\b"),
        ("gym", "Fitness"),
        terms=("fitness",),
    ),
    Synonym(
        _rx(
            r"\b(household insurance|contents insurance|liability insurance|hausrat\w*|privathaftpflicht)\b"
        ),
        ("household insurance", "Hausratversicherung"),
        terms=("hausrat", "mobiliar", "haftpflicht"),
    ),
    Synonym(
        _rx(r"\b(electricity|power bill|strom\w*|elektrizität)\b"),
        ("electricity", "Strom"),
        terms=(
            "ekz",
            "ewz",
            "stadtwerk",
            "elektrizit",
            "strom",
            "bkw",
            "ckw",
            "iwb",
            "energie wasser",
            "romande energie",
        ),
    ),
    Synonym(
        _rx(r"\b(mobile|phone|handy|natel|internet|telecom|mobilfunk)\b"),
        ("mobile and internet", "Handy und Internet"),
        terms=(
            "swisscom",
            "sunrise",
            "salt",
            "wingo",
            "lebara",
            "yallo",
            "upc",
            "init7",
            "quickline",
            "abo mobile",
            "m-budget mobile",
        ),
    ),
    Synonym(
        _rx(r"\b(cash|atm|bancomat|bargeld|withdraw\w*|abheb\w*|abgehoben)\b"),
        ("cash withdrawals", "Bargeldbezüge"),
        types=("atm",),
    ),
    Synonym(
        _rx(r"\b(salary|wages?|pay ?check|lohn|löhne|gehalt|salär)\b"),
        ("salary", "Lohn"),
        types=("salary",),
        direction="credit",
    ),
    Synonym(
        _rx(r"\bdividend\w*\b"),
        ("dividends", "Dividenden"),
        types=("dividend",),
        direction="credit",
    ),
    Synonym(
        _rx(r"\b(amorti[sz]\w*|repaid on the mortgage|abbezahlt)\b"),
        ("amortisation", "Amortisation"),
        types=("loan_amortisation",),
    ),
    Synonym(
        _rx(
            r"\b(mortgage interest|hypothekarzins\w*|hypozins\w*|interest on (my|the) mortgage)\b"
        ),
        ("mortgage interest", "Hypothekarzins"),
        types=("loan_interest",),
    ),
    Synonym(
        _rx(r"\b(child support|unterhalt\w*|alimente\w*)\b"),
        ("child support", "Unterhalt"),
        terms=("unterhalt", "alimente", "kinderunterhalt"),
    ),
    Synonym(
        _rx(r"\b(tax|taxes|steuer\w*)\b"),
        ("taxes", "Steuern"),
        terms=("steueramt", "steuerverwaltung", "steuern", "bundessteuer"),
    ),
    Synonym(
        _rx(r"\b(instal+ments?|raten?|ratenzahlung\w*|abzahlung\w*)\b"),
        ("instalments", "Raten"),
        terms=("rate ",),
    ),
    Synonym(
        _rx(
            r"\b(mum|mom|mother|mama|mami|mutter|mueti|müeti|dad|father|papa|papi|vater|parents|eltern)\b"
        ),
        ("your family", "Ihre Familie"),
        family=True,
    ),
)

CREDIT_WORDS = _rx(
    r"\b(earn\w*|sold|sell\w*|selling|receiv\w*|got|get|income|came in|come in|paid (me|to me)|refund\w*|bekommen|erhalten|"
    r"verdient|eingenommen|einnahmen|eingegangen|überwiesen (mir|bekommen)|gutschrift\w*|zurückbekommen|rückerstatt\w*)\b"
    r"|\b(mir|me)\b.{0,30}\b(überwiesen|transferred|sent|paid|gezahlt|bezahlt)\b"
)
NET_WORDS = _rx(
    r"\b(net|netto|after (the )?refunds?|nach (den )?rückerstattung\w*|abzüglich)\b"
)
PER_MONTH = _rx(
    r"\b(per month|a month|each month|every month|monthly|pro monat|im monat|monatlich\w*|jeden monat)\b"
)
BALANCE_WORDS = _rx(
    r"\b(left|balance|how much (money )?is (in|on|left)|worth|stand\w*|saldo|kontostand|übrig|drauf|noch auf|is in|liegt)\b"
)
FLOW_WORDS = _rx(
    r"\b(moved|move|took|take|taken|transfer\w*|withdr\w*|out of|from|into|paid in|put in|genommen|entnommen|übertr\w*|überwies\w*|eingezahlt|abgehoben|einbezahlt|raus)\b"
)
OUT_OF = _rx(
    r"\b(out of|from|took|take|taken|withdr\w*|genommen|entnommen|abgehoben|raus|aus dem|vom)\b"
)

STOP = set(
    """
    a about after again all also am an and any are as at be been before being between both but by can could did do does
    done for from get got had has have how i if in into is it its just last least less me more most much my need no not
    now of off on once only or other our out over own paid pay paying payment payments same should since so some spend
    spent spending still such than that the their them then there these they this those through to too total under until
    up very was we were what when where which while who why will with would year years month months week today you your
    money account accounts bill bills booking bookings fee fees chf franken francs left far amount exactly altogether whole
    ich mich mir mein meine meinem meinen meiner wie viel vill viele was wann wo wer welche welcher welches habe hab han
    hat haben bin ist sind war und oder aber für fürs bei beim im in am an auf aus von vom zu zum zur mit nach seit bis
    der die das den dem des ein eine einen einem einer es er sie wir ihr noch schon nur auch alle alles jahr jahre monat
    monate monaten dieses diesen dieser diesem letzten letztes letzte vergangenen bezahlt gezahlt zahle zahlen ausgegeben
    usgäh usgää usgeh ausgeben ausgaben insgesamt total geld konto franken mal pro jeden heute dis däm dem däm im i
    and thanks please tell show give much many often times whats what's did i'm much hoch wieviel wiviel bisher so far
    euro usd eur since january januar overall sum sums received receive earned earn sold selling stuff things
    seit sit summer sommer sumer spring frühling herbst autumn fall winter quarter quartal weeks wochen days tage
    past previous recent vergangenen letschte letscht mönet monet three drei drü zwei two six sechs including inkl
    em bim bi beim usgäh usgä einschliesslich prämie praemie premium premiums beitrag beiträge
    """.split()
)
GENERIC_NAME_WORDS = set(
    "ag sa gmbh ltd inc co bank banking kartenservice demo service services schweiz suisse swiss switzerland zürich "
    "zurich bern basel winterthur luzern genf versicherungen versicherung group gruppe the und and der die das de la "
    "le des von mit für filiale online store shop markt center ch com www twint ebill lsv lastschrift gutschrift "
    "dauerauftrag zahlung konto sparkonto privatkonto jugendsparkonto vorsorgekonto depot säule".split()
)


INCLUDE_RX = re.compile(
    r"\b(includ\w*|inkl\w*|einschliesslich|samt|mitsamt|alle filialen|every|all outlets|all shops)\b",
    re.I,
)

DEPOT = re.compile(
    r"\b(depot|portfolio|securities|investments?|wertschriften\w*|etfs?)\b.{0,40}\b(worth|value|wert|stand|total|now|jetzt|today|heute)\b"
    r"|\b(worth|value|wert)\b.{0,30}\b(depot|portfolio|investments?|wertschriften\w*)\b",
    re.I,
)


@dataclass
class Subject:
    terms: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    exclude: re.Pattern | None = None
    label: tuple[str, str] = ("", "")
    direction: str | None = None
    statement: bool = False
    account: dict | None = None
    depot: bool = False
    groups: list[tuple[str, list[str]]] = field(default_factory=list)
    exclude_names: set[str] = field(default_factory=set)
    left_out: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.terms or self.types or self.account or self.depot)

    def keys(self) -> list[str]:
        out = [t.strip() for t in self.terms + self.names if t.strip()]
        out += [self.label[0], self.label[1]] + list(self.types)
        if self.account:
            out.append(self.account.get("name") or "")
        return [k.lower() for k in out if k]


def _tokens(text: str) -> list[str]:
    return [
        t.strip("'")
        for t in re.findall(r"[a-zà-ÿ0-9&']+", (text or "").lower())
        if len(t.strip("'")) >= 3
    ]


def _norm(t: str) -> str:
    return t.strip("'-").replace("ä", "a").replace("ö", "o").replace("ü", "u")


STOP |= {_norm(w) for w in list(STOP)}
GENERIC_NAME_WORDS |= {_norm(w) for w in list(GENERIC_NAME_WORDS)}


COMPOUND_TAIL = re.compile(
    r"^s?(pramie\w*|praemie\w*|rechnung\w*|beitr\w*|abo\w*|kosten|zahlung\w*|gebuhr\w*|einkauf\w*|konto|rate\w*|"
    r"premium\w*|bill\w*|fee\w*|payment\w*|subscription\w*|purchase\w*|shopping|card|karte)$"
)


def _name_match(word: str, name_words: set[str]) -> bool:
    w = _norm(word)
    if w in STOP or w.isdigit() or len(w) < 3:
        return False
    for n in name_words:
        if len(n) >= 4 and w.startswith(n) and COMPOUND_TAIL.match(w[len(n) :]):
            return True
        if (
            w == n
            or (len(w) >= 4 and n.startswith(w))
            or (len(n) >= 4 and w.startswith(n) and len(w) - len(n) <= 2)
        ):
            return True
        if (
            len(w) >= 5
            and len(n) >= 5
            and difflib.SequenceMatcher(None, w, n).ratio() >= 0.84
        ):
            return True
    return False


def vocabulary(names: list[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for name in names:
        words = {_norm(w) for w in _tokens(name)} - GENERIC_NAME_WORDS - STOP
        words = {w for w in words if not w.isdigit() and w not in MONTHS}
        if words:
            out.setdefault(name, set()).update(words)
    return out


ACCOUNT_HINT = _rx(
    r"\b(accounts?|konto|kontos|chonto|savings?|sparkonto|spar\w*|fund|reserve|notgroschen|pot|kasse|keep|kept|"
    r"put aside|set aside|goal|ziel|sparziel|rücklage\w*|reserved?)\b"
)
ACCOUNT_SYNONYMS = {
    "savings": "spar",
    "saving": "spar",
    "emergency": "notgroschen",
    "emergancy": "notgroschen",
    "rainy": "reserve",
    "buffer": "reserve",
    "holiday": "ferien",
    "holidays": "ferien",
    "vacation": "ferien",
    "travel": "ferien",
    "trip": "reise",
    "tax": "steuern",
    "taxes": "steuern",
    "steuer": "steuern",
    "house": "haus",
    "home": "haus",
    "family": "familie",
    "kids": "kinder",
    "children": "kinder",
    "pension": "vorsorge",
    "retirement": "vorsorge",
    "long": "langfristig",
    "everyday": "alltag",
    "private": "privatkonto",
}
GOAL_WORDS = _rx(
    r"\b(goal|target|ziel|sparziel|mindest\w*|minimum|how far|wie weit|fehlt|fehlen|missing|short of|to go)\b"
)


def account_by_description(text: str, accounts: list[dict]) -> dict | None:
    if not accounts or not ACCOUNT_HINT.search(text or ""):
        return None
    words = [
        _norm(w)
        for w in _tokens(text)
        if _norm(w) not in STOP
        and w not in ("account", "accounts", "konto", "keep", "kept", "goal", "ziel")
    ]
    words += [ACCOUNT_SYNONYMS[w] for w in list(words) if w in ACCOUNT_SYNONYMS]
    scored = []
    for a in accounts:
        name_w = {_norm(w) for w in _tokens(a.get("name") or "")} - STOP
        desc_w = {
            _norm(w)
            for w in _tokens(f"{a.get('purpose') or ''} {a.get('savings_goal') or ''}")
        } - STOP
        score = 0.0
        for w in words:
            if any(
                n == w
                or (len(w) >= 4 and n.startswith(w))
                or (len(n) >= 4 and w.startswith(n))
                for n in name_w
            ):
                score += 0.5 if w in ("spar", "sparkonto") else 2
            elif any(n == w or (len(w) >= 4 and n.startswith(w)) for n in desc_w):
                score += 1
        scored.append((score, a))
    scored.sort(key=lambda x: -x[0])
    if not scored or scored[0][0] < 1:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None
    return scored[0][1]


def goal_amount(acc: dict) -> float | None:
    m = re.search(r"CHF\s*([\d'’]+(?:\.\d+)?)", acc.get("savings_goal") or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace("'", "").replace("’", ""))
    except ValueError:
        return None


EMERGENCY_RX = _rx(r"\b(emerg\w*|emergancy|notgroschen|notfall\w*|rainy day)\b")


def account_for(text: str, accounts: list[dict]) -> dict | None:
    t = (text or "").lower()
    if re.search(
        r"\b(emerg\w*|emergancy|notgroschen|notfall\w*|reserve|rainy day|buffer)\b", t
    ):
        for a in accounts:
            if re.search(
                r"notgroschen|notfall|reserve|unvorhergesehen",
                f"{a.get('name')} {a.get('purpose')} {a.get('savings_goal')}",
                re.I,
            ):
                return a
    for a in accounts:
        words = (
            {_norm(w) for w in _tokens(a.get("name") or "")} - GENERIC_NAME_WORDS - STOP
        )
        if words and any(_name_match(w, words) for w in _tokens(t)):
            return a
    m = re.search(r"\b(?:for|für)\s+([A-ZÄÖÜ][a-zäöü]+)", text or "")
    if m and re.search(r"\baccount|konto\b", t):
        for a in accounts:
            if m.group(1).lower() in f"{a.get('name')} {a.get('purpose')}".lower():
                return a
    return None


def subject_of(
    text: str,
    names: list[str],
    accounts: list[dict] | None = None,
    customer: dict | None = None,
) -> Subject:
    s = Subject()
    q = text or ""
    if DEPOT.search(q) and not FLOW_WORDS.search(q):
        s.depot = True
        s.label = ("depot", "Depot")
        return s
    if accounts and (BALANCE_WORDS.search(q) or GOAL_WORDS.search(q)):
        acc = account_by_description(q, accounts)
        if acc:
            s.account = acc
            nm = acc.get("name") or ""
            s.label = (nm, nm)
            if CREDIT_WORDS.search(q):
                s.direction = "credit"
            return s
    if accounts and EMERGENCY_RX.search(q):
        acc = account_for(q, accounts)
        if acc:
            s.account = acc
            nm = acc.get("name") or ""
            s.label = (nm, nm)
            return s
    for syn in SYNONYMS:
        if not syn.rx.search(q):
            continue
        if syn.family:
            last = ((customer or {}).get("last_name") or "").strip()
            first = ((customer or {}).get("first_name") or "").strip()
            fam = [
                n
                for n in names
                if last
                and last.lower() in n.lower()
                and not (first and first.lower() in n.lower())
            ]
            if not fam:
                continue
            s.names += fam
            s.terms += fam
        else:
            s.terms += list(syn.terms)
            s.types += list(syn.types)
            if syn.exclude:
                s.exclude = syn.exclude
            if syn.direction:
                s.direction = syn.direction
            s.statement = s.statement or syn.statement
        s.label = (
            (" / ".join(s.names[:2]), " / ".join(s.names[:2]))
            if syn.family
            else syn.label
        )
        s.groups.append((syn.label[0], list(syn.terms) + list(syn.types)))
        if (
            syn.label[0] == "health insurance"
            and customer
            and customer.get("health_insurance")
        ):
            ins = re.split(r"[\s(,]", customer["health_insurance"].strip())[0]
            if ins:
                s.terms.append(ins.lower())
        break
    if not s.terms and not s.types:
        vocab = vocabulary(names)
        words_all: set[str] = set().union(*vocab.values()) if vocab else set()
        per_word: dict[str, list[str]] = {}
        for word in _tokens(q):
            if word.lower() in LONG_MONTHS:
                continue
            ms = sorted(n for n in words_all if _name_match(word, {n}))
            if ms:
                per_word.setdefault(word, ms[:6])
        whole = [
            n
            for n, ws in vocab.items()
            if len(per_word) >= 2
            and len(ws) >= 2
            and all(any(_name_match(w, {x}) for x in ws) for w in per_word)
        ]
        if whole:
            whole = sorted(set(whole), key=len)[:4]
            if INCLUDE_RX.search(q):
                inner = set().union(*(vocab[n] for n in whole))
                whole += [
                    n for n, ws in vocab.items() if ws <= inner and n not in whole
                ]
                whole.sort(key=len)
                s.label = (" + ".join(whole[:3]),) * 2
            else:
                core = vocab[whole[0]]
                longer = [
                    n
                    for n, ws in vocab.items()
                    if core < ws and len(n) <= 40 and n not in whole[:1]
                ]
                whole = [n for n in whole if vocab[n] == core]
                s.exclude_names.update(n.lower() for n in longer)
                s.left_out += longer
            s.terms = [n.lower() for n in whole]
            s.names = whole
            s.label = s.label if s.label[0] else (whole[0], whole[0])
            per_word = {}
        if per_word and len(per_word) <= 4:
            for w, ms in per_word.items():
                s.terms += [m for m in ms if m not in s.terms]
                s.names += [
                    n for n, ws in vocab.items() if set(ms) & ws and n not in s.names
                ][:12]
            lbl = " / ".join(w[:1].upper() + w[1:] for w in per_word)
            s.label = (lbl, lbl)
            if not INCLUDE_RX.search(q):
                for w, ms in per_word.items():
                    holders = [n for n, ws in vocab.items() if ws & set(ms)]
                    exact = [n for n in holders if vocab[n] <= set(ms)]
                    extra = [
                        n
                        for n in holders
                        if n not in exact
                        and len(n) <= 40
                        and not any(
                            _name_match(t, vocab[n] - set(ms)) for t in _tokens(q)
                        )
                    ]
                    if exact and extra:
                        s.exclude_names.update(n.lower() for n in extra)
                        s.left_out += [n for n in extra if n not in s.left_out]
            if len(per_word) > 1:
                s.groups = [(w[:1].upper() + w[1:], ms) for w, ms in per_word.items()]
    if s.empty and accounts:
        s.account = account_for(q, accounts)
        if s.account:
            nm = s.account.get("name") or ""
            s.label = (nm, nm)
    if not s.direction and CREDIT_WORDS.search(q):
        s.direction = "credit"
    return s



DE_MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]
LONG_MONTHS = {k: v for k, v in MONTHS.items() if len(k) >= 4 and k not in ("sept",)}
MONTH_WORD = re.compile(
    r"\b(" + "|".join(sorted(LONG_MONTHS, key=len, reverse=True)) + r")\b", re.I
)
SHORT_MONTH = re.compile(
    r"\b(?:in|im|for|für|of|von|bis|to|and|und|than|als)\s+(may|mai|jun|jul|sep|oct|okt|nov|dec|dez|jan|feb|mar|apr|aug)\b",
    re.I,
)


def months_in(text: str) -> list[int]:
    text = periodwords.normalize(text or "")[0]
    found = [LONG_MONTHS[m.group(1).lower()] for m in MONTH_WORD.finditer(text or "")]
    found += [MONTHS[m.group(1).lower()] for m in SHORT_MONTH.finditer(text or "")]
    return list(dict.fromkeys(found))


def _month_window(mo: int, today: date, year: int | None = None) -> tuple[str, str]:
    y = year or (today.year if mo <= today.month else today.year - 1)
    first = date(y, mo, 1)
    end = date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)
    return first.isoformat(), min(end, today).isoformat()


SEASONS = {
    "spring": 3,
    "frühling": 3,
    "fruehling": 3,
    "früelig": 3,
    "frühjahr": 3,
    "summer": 6,
    "sommer": 6,
    "summer's": 6,
    "sumer": 6,
    "autumn": 9,
    "fall": 9,
    "herbst": 9,
    "winter": 12,
}
SEASON_RX = re.compile(
    r"\b(since|seit|sit|from|ab|this|diesen|in|im|over the|during|während|last|letzten)\s+(?:the\s+|dem\s+|em\s+)?"
    r"(spring|frühling|fruehling|früelig|frühjahr|summer|sommer|sumer|autumn|fall|herbst|winter)\b",
    re.I,
)
SINCE_MONTH = re.compile(
    r"\b(?:since|seit|sit|from|ab|starting)\s+(?:(?:the\s+)?(?:beginning|start)\s+of\s+|(?:anfang|beginn)\s+)?(?:(?:dem|em|am|the)\s+)?(?:(\d{1,2})(?:\.|st|nd|rd|th)?\s+(?:of\s+)?)?("
    + "|".join(sorted(LONG_MONTHS, key=len, reverse=True))
    + r")\b(?:\s+(20[12]\d))?",
    re.I,
)
YTD = re.compile(
    r"\b(so far this year|year to date|ytd|this year so far|since (the )?(start|beginning) of (the |this )?year|"
    r"seit (jahres(beginn|anfang)|anfang (des |dieses )?jahres|neujahr)|bisher (in )?diesem jahr|dieses jahr bisher)\b",
    re.I,
)
NUM_WORDS = {
    "one": 1,
    "a": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "nine": 9,
    "twelve": 12,
    "einem": 1,
    "einen": 1,
    "ein": 1,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
    "sechs": 6,
    "neun": 9,
    "zwölf": 12,
    "zwöi": 2,
    "drü": 3,
    "drüü": 3,
}
LAST_N = re.compile(
    r"\b(?:last|past|previous|recent|letzten|vergangenen|letschte)\s+(\d+|"
    + "|".join(sorted(NUM_WORDS, key=len, reverse=True))
    + r")\s+(months?|monate?n?|mönet|monet|weeks?|wochen?|wuche|days?|tage?n?)\b",
    re.I,
)
QUARTER_WORDS = {
    "first": 1,
    "1st": 1,
    "erste": 1,
    "ersten": 1,
    "second": 2,
    "2nd": 2,
    "zweite": 2,
    "zweiten": 2,
    "third": 3,
    "3rd": 3,
    "dritte": 3,
    "dritten": 3,
    "fourth": 4,
    "4th": 4,
    "vierte": 4,
    "vierten": 4,
}
QUARTER_RX = re.compile(
    r"\bq([1-4])\b|\b(first|1st|second|2nd|third|3rd|fourth|4th|erste[nm]?|zweite[nm]?|dritte[nm]?|vierte[nm]?)\s+(?:quarter|quartal)\b"
    r"|\b([1-4])\.\s*quartal\b",
    re.I,
)
LAST_QUARTER = re.compile(
    r"\b(last|previous|letzte[nms]?|vorige[nms]?|vergangene[nms]?)\s+(quarter|quartal)\b",
    re.I,
)
THIS_QUARTER = re.compile(
    r"\b(this|current|dieses|diesem|laufende[nm]?)\s+(quarter|quartal)\b", re.I
)


def _back(today: date, months: int) -> date:
    y, m = today.year, today.month - months
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, min(today.day, 28))


def _quarter(q: int, y: int, today: date) -> tuple[str, str]:
    a = date(y, 3 * q - 2, 1)
    b = date(y + (q == 4), (3 * q) % 12 + 1, 1) - timedelta(days=1)
    return a.isoformat(), min(b, today).isoformat()


SAME_MONTH_THIS = re.compile(r"\b(this|dieses|diesen|diesem)\s+(?:year'?s?\s+)?$", re.I)
SAME_MONTH_LAST = re.compile(
    r"\b(last|previous|letzte[nmrs]?|vorige[nmrs]?|vergangene[nmrs]?|letscht\w*)\s+(?:year'?s?\s+)?$", re.I
)
YEAR_AGO = re.compile(
    r"\b(last year|a year (?:ago|before|earlier)|the year before|previous year|letzte[ns]? jahr|im vorjahr|vorjahr|vor einem jahr|letscht jahr|fernd)\b",
    re.I,
)
COMPARE_WORDS = re.compile(r"\b(more|less|than|vs|versus|compared?|mehr|weniger|als|gegenüber|vergleich\w*)\b", re.I)


def same_month_years(text: str, today: date) -> tuple[int, int, int] | None:
    """(month, earlier year, later year) when a question compares one month across two years:
    'this October than last October', 'Oktober 2025 vs 2026', 'in October compared to a year ago'."""
    text = periodwords.normalize(text or "")[0]
    if not COMPARE_WORDS.search(text):
        return None
    ms = months_in(text)
    if len(ms) != 1:
        return None
    mo = ms[0]
    years = sorted({int(y) for y in re.findall(r"\b(20[12]\d)\b", text)})
    if len(years) == 2:
        return mo, years[0], years[1]
    hits = list(MONTH_WORD.finditer(text)) + list(SHORT_MONTH.finditer(text))
    this = any(SAME_MONTH_THIS.search(text[: m.start()]) for m in hits)
    last = any(SAME_MONTH_LAST.search(text[: m.start()]) for m in hits)
    later = years[0] if len(years) == 1 else (today.year if mo <= today.month else today.year - 1)
    if (len(hits) >= 2 and last) or (YEAR_AGO.search(text) and (this or len(hits) == 1)):
        return mo, later - 1, later
    return None


def period_of(text: str, today: date) -> tuple[str, str, str, list[int]]:
    """(from, to, kind, months) – kind: month|months|since|this_year|year|this_month|quarter; default this year."""
    text = periodwords.normalize(text or "")[0]
    t = (text or "").lower()
    year = None
    if m := re.search(r"\b(20[12]\d)\b", t):
        year = int(m.group(1))
    elif re.search(
        r"\b(last year|previous year|letzte[ns]? jahr|vergangene[ns]? jahr|vorjahr|im vorjahr|letscht jahr|fernd)\b",
        t,
    ):
        year = today.year - 1
    if m := SINCE_MONTH.search(text or ""):
        mo = LONG_MONTHS[m.group(2).lower()]
        y = (
            int(m.group(3))
            if m.group(3)
            else (today.year if mo <= today.month else today.year - 1)
        )
        day = min(28, max(1, int(m.group(1)))) if m.group(1) else 1
        return date(y, mo, day).isoformat(), today.isoformat(), "since", []
    if m := SEASON_RX.search(text or ""):
        mo = SEASONS[m.group(2).lower()]
        y = year or (today.year if mo <= today.month else today.year - 1)
        if m.group(1).lower() in ("since", "seit", "sit", "from", "ab"):
            return date(y, mo, 1).isoformat(), today.isoformat(), "since", []
        a = date(y, mo, 1)
        nxt = mo + 3
        b = date(y + (nxt > 12), (nxt - 1) % 12 + 1, 1) - timedelta(days=1)
        return a.isoformat(), min(b, today).isoformat(), "months", []
    if m := QUARTER_RX.search(t):
        q = int(m.group(1) or m.group(3) or QUARTER_WORDS[m.group(2).lower()])
        y = year or (today.year if 3 * q - 2 <= today.month else today.year - 1)
        a, b = _quarter(q, y, today)
        return a, b, "months", []
    if LAST_QUARTER.search(t):
        q = (today.month - 1) // 3
        y = today.year if q else today.year - 1
        a, b = _quarter(q or 4, y, today)
        return a, b, "months", []
    if THIS_QUARTER.search(t):
        a, b = _quarter((today.month - 1) // 3 + 1, today.year, today)
        return a, b, "since", []
    if pair := same_month_years(text, today):
        mo, y0, y1 = pair
        return _month_window(mo, today, y0)[0], _month_window(mo, today, y1)[1], "months", [mo]
    ms = months_in(text)
    if ms:
        wins = [_month_window(mo, today, year) for mo in ms]
        a, b = min(w[0] for w in wins), max(w[1] for w in wins)
        return a, b, ("month" if len(ms) == 1 else "months"), ms
    if year and year < today.year:
        return f"{year}-01-01", f"{year}-12-31", "year", []
    if re.search(
        r"\b(last month|previous month|letzte[nm]? monat|vormonat|vergangene[nm]? monat|letscht monet|letschte monet)\b",
        t,
    ):
        a, b = analysis.last_month(today)
        return a, b, "month", [int(a[5:7])]
    if re.search(
        r"\b(this month|so far this month|diesen monat|dieser monat|in diesem monat|im laufenden monat|dä monet|de monet)\b",
        t,
    ):
        return today.replace(day=1).isoformat(), today.isoformat(), "this_month", []
    if wk := week_of(t):
        return *week_window(today, wk), []
    if m := LAST_N.search(t):
        g = m.group(1).lower()
        n = NUM_WORDS.get(g) or (int(g) if g.isdigit() else 1)
        unit = m.group(2).lower()
        if unit.startswith(("week", "woch", "wuch")):
            a = today - timedelta(days=7 * n)
        elif unit.startswith(("day", "tag")):
            a = today - timedelta(days=n)
        else:
            return *rolling_window(today, max(1, min(24, n))), []
        return a.isoformat(), today.isoformat(), "since", []
    return date(today.year, 1, 1).isoformat(), today.isoformat(), "this_year", []


WHY_RX = re.compile(r"\b(why|warum|wieso|weshalb|wieso|how come)\b", re.I)


def _why_short(
    led, items: list[dict], acc: dict, start: str, end: str, de: bool
) -> str:
    own = acc.get("account_id")
    main_counts: dict[str, int] = {}
    for b in items:
        if b.get("account_id") != own:
            main_counts[b.get("account_id") or ""] = (
                main_counts.get(b.get("account_id") or "", 0) + 1
            )
    if not main_counts:
        return ""
    main = max(main_counts, key=main_counts.get)
    month = [
        b
        for b in items
        if b.get("account_id") == main
        and start <= (b.get("booking_date") or "") <= end
        and b.get("balance_after") not in (None, "")
    ]
    out = []
    if month:
        low = min(month, key=lambda b: float(b["balance_after"]))
        f = led.add_figure(
            f"Lowest balance {main} {low['booking_date']}",
            float(low["balance_after"]),
            "CHF",
            [low["booking_id"]],
        )
        d = _day(low["booking_date"], "de" if de else "en")
        out.append(
            f"Das Hauptkonto fiel am {d} auf {ph(f)}."
            if de
            else f"The main account fell to {ph(f)} on {d}."
        )
    hist: dict[str, list[int]] = {}
    this: dict[str, dict] = {}
    for b in items:
        if b.get("account_id") != main or float(b.get("amount") or 0) <= 0:
            continue
        cp = b.get("counterparty_name") or ""
        d = b.get("booking_date") or ""
        if not cp or b.get("transaction_type") not in (
            "salary",
            "incoming_transfer",
            "standing_order",
        ):
            continue
        if start <= d <= end:
            this.setdefault(cp, b)
        elif d < start:
            hist.setdefault(cp, []).append(int(d[8:10]))
    late = []
    for cp, b in this.items():
        days = sorted(hist.get(cp, []))
        if len(days) < 3:
            continue
        usual = days[len(days) // 2]
        if int(b["booking_date"][8:10]) - usual >= 5:
            f = led.add_figure(
                f"{cp} {b['booking_date']}",
                float(b["amount"]),
                "CHF",
                [b["booking_id"]],
            )
            dd = _day(b["booking_date"], "de" if de else "en")
            uf = ph(
                led.add_figure(
                    f"{cp} usual day of the month", float(usual), "count", []
                )
            )
            late.append(
                f"{cp} ({ph(f)}) kam erst am {dd} (sonst um den {uf}.)"
                if de
                else f"{cp} ({ph(f)}) only came in on {dd} (usually around day {uf})"
            )
    if late:
        out.append(
            ("Später als sonst: " if de else "Later than usual: ")
            + "; ".join(late[:2])
            + "."
        )
    return " ".join(out)


def _months_between(a: str, b: str) -> int:
    da, db = date.fromisoformat(a), date.fromisoformat(b)
    return max(1, (db.year - da.year) * 12 + db.month - da.month)


COMPARE_OR = re.compile(
    r"\b(more|less|mehr|weniger|higher|lower|höher|tiefer)\b.{0,60}\b(or|oder|than|als|vs)\b"
    r"|\b(compare|vergleich\w*)\b",
    re.I,
)
LAST_BOOKING = re.compile(
    r"\b(when did (?:i|we) last|when was (?:my|the) (?:last|latest|most recent)|(?:my|the) (?:last|latest|most recent) (?:payment|booking|debit|transfer|bill|instalment|installment)"
    r"|(?:my|the) (?:last|latest|most recent) [\w&'-]+ (?:payment|premium|bill|debit|charge|instalment|installment|invoice)"
    r"|last time i (?:paid|got|received)|zuletzt|das letzte mal|letzte[nrs]? [\w&-]*(?:zahlung|buchung|überweisung|rechnung|rate|lastschrift|prämie|abbuchung|belastung)"
    r"|letscht(?:i|e)? mal|zletscht)\b",
    re.I,
)


def _when(a: str, b: str, kind: str, lang: str) -> str:
    if kind == "since":
        da, db = date.fromisoformat(a), date.fromisoformat(b)
        return (
            f"vom {payday.day_label(da, 'de')} {da.year} bis {payday.day_label(db, 'de')} {db.year}"
            if lang == "de"
            else f"from {payday.day_label(da)} {da.year} to {payday.day_label(db)} {db.year}"
        )
    if kind == "year":
        return f"im Jahr {a[:4]}" if lang == "de" else f"in {a[:4]}"
    return window_phrase(a, b, kind if kind != "year" else "months", lang)




def _hay(b: dict) -> str:
    return " ".join(
        str(b.get(k) or "") for k in ("counterparty_name", "booking_text", "reference")
    ).lower()


def _term_hit(hay: str, term: str) -> bool:
    hay = _norm(hay.lower())
    t = _norm(term.lower()).strip()
    if not t:
        return False
    if t.endswith(" "):
        return bool(
            re.search(r"(?<![a-z])" + re.escape(t.strip()) + r"\s*\d+\s*/\s*\d+", hay)
        )
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(t), hay))


async def _names(
    run: Run, start: str, end: str
) -> tuple[list[str], list[dict], dict, list[dict]]:
    bank = run.bank
    lo = (date.fromisoformat(start) - timedelta(days=400)).isoformat()
    items, _ = await bank.all_pages(
        "/bookings", {"from": lo, "to": run.today.isoformat()}
    )
    cards = await analysis.fetch_card_rows(bank, run.ctx, lo, run.today.isoformat())
    try:
        orders = (await bank.get("/standing-orders")).get("items", [])
    except Exception:
        orders = []
    try:
        customer = await bank.get("/customer")
    except Exception:
        customer = {}
    names = [b.get("counterparty_name") or "" for b in items] + [
        c["counterparty"] for c in cards
    ]
    names += [o.get("payee_name") or "" for o in orders]
    names += [o.get("message") or "" for o in orders]
    names += [b.get("reference") or "" for b in items if b.get("reference")]
    names += [b.get("reference") or "" for b in items if b.get("reference")]
    return list(dict.fromkeys(n for n in names if n)), items, customer, orders


def _rows_for(
    subject: Subject,
    items: list[dict],
    cards: list[dict],
    orders: list[dict],
    start: str,
    end: str,
) -> list[dict]:
    so_msg = {
        o.get("standing_order_id"): (o.get("message") or "").lower() for o in orders
    }
    rows = []
    for b in items:
        d = b.get("booking_date") or ""
        if not (start <= d <= end):
            continue
        hay = _hay(b) + " " + so_msg.get(b.get("standing_order_id"), "")
        hit = (subject.types and b.get("transaction_type") in subject.types) or any(
            _term_hit(hay, t) for t in subject.terms
        )
        if not hit or (subject.exclude and subject.exclude.search(hay)):
            continue
        if (b.get("counterparty_name") or "").lower() in subject.exclude_names:
            continue
        rows.append(
            {
                "id": b["booking_id"],
                "date": d,
                "amount": float(b.get("amount") or 0),
                "counterparty": b.get("counterparty_name") or "",
                "text": b.get("booking_text") or "",
                "type": b.get("transaction_type") or "",
                "source": "booking",
                "account": b.get("account_id") or "",
            }
        )
    if not subject.types:
        seen = {r["id"] for r in rows}
        for c in cards:
            if c["id"] in seen or not (start <= (c["date"] or "") <= end):
                continue
            hay = f"{c['counterparty']} {c['text']}".lower()
            if (
                any(_term_hit(hay, t) for t in subject.terms)
                and not (subject.exclude and subject.exclude.search(hay))
                and (c["counterparty"] or "").lower() not in subject.exclude_names
            ):
                rows.append({**c, "source": "card"})
    rows.sort(key=lambda r: (r["date"], r["id"]))
    return rows


def _statement_rows(
    items: list[dict], months: list[int], today: date, year: int | None
) -> list[dict] | None:
    """Card bills are named after the statement month ('Abrechnung Oktober 2026'), not the debit date."""
    if not months:
        return None
    out = []
    for b in items:
        if b.get("transaction_type") != "card_settlement":
            continue
        txt = b.get("booking_text") or ""
        for mo in months:
            y = year or (today.year if mo <= today.month else today.year - 1)
            if re.search(rf"{DE_MONTHS[mo - 1]}\s+{y}", txt, re.I) or (
                b.get("reference") or ""
            ).endswith(f"{y}-{mo:02d}"):
                out.append(
                    {
                        "id": b["booking_id"],
                        "date": b["booking_date"],
                        "amount": float(b["amount"]),
                        "counterparty": b.get("counterparty_name") or "",
                        "text": txt,
                        "type": "card_settlement",
                        "source": "booking",
                        "account": b.get("account_id") or "",
                        "stmt_month": mo,
                    }
                )
    return out


def _cnt(led, label: str, n: int, ids: list[str] | None = None) -> str:
    return ph(
        led.add_figure(label, float(n), "count", list(ids or []), source_api="bookings")
    )


def _ids(rows):
    return list(dict.fromkeys(r["id"] for r in rows if r.get("id")))


def _day(d: str, lang: str) -> str:
    return payday.day_label(date.fromisoformat(d), lang) + f" {d[:4]}"


async def _from_documents(run: Run, s: Subject, q: str, label: str):
    from . import docrecipes, docstore

    try:
        docs = (await run.bank.get("/documents")).get("items", [])
    except Exception:
        return None
    token = getattr(run.bank, "token", "") or ""
    for d in docs[:8]:
        entry = docstore.peek(token, d.get("id") or "")
        if not entry:
            continue
        text = entry.get("text") or ""
        if not any(_term_hit(text, t) for t in s.terms if len(t.strip()) >= 4):
            continue
        fname = entry.get("filename") or d.get("filename") or ""
        de = run.lang == "de"
        try:
            led = await docrecipes.doc_fields(
                run, {"document_id": entry["id"], "question": q}
            )
            led.summary = (
                f"Keine Buchungen zu {label}; laut Ihrem Dokument {fname}: "
                if de
                else f"No bookings for {label}; from your document {fname}: "
            ) + re.sub(r"^(From the document|Laut Dokument): ", "", led.summary)
            led.doc_tokens.add(fname)
            return led
        except Exception:
            pass
        led = run.ledger
        led.doc_tokens.add(fname)
        summary = (
            f"Ich finde keine Buchungen zu {label}, aber Ihr Dokument {fname} nennt {label}. Öffnen Sie es unter Dokumente, dann beantworte ich Fragen dazu."
            if de
            else f"I found no bookings for {label}, but your document {fname} names {label}. Open it under Documents and I can answer from it."
        )
        led.fixed_text = True
        out = run.finish(
            "booking_search",
            {"question": q[:200]},
            summary,
            uispec.stack({"type": "doc_card", "doc_id": entry["id"]}),
            [],
            count=0,
        )
        out.documents[entry["id"]] = fname
        return out
    return None


NAMED_YEAR = re.compile(
    r"\b(this year|so far|year to date|ytd|dieses jahr|diesem jahr|dis jahr|das jahr|dies jahr|im jahr|heuer|bisher|seit jahres\w*|20[12]\d)\b",
    re.I,
)


def default_period_note(q: str, today: date, lang: str) -> str:
    q = periodwords.normalize(q or "")[0]
    if LAST_BOOKING.search(q or "") or NAMED_YEAR.search(q or "") or PER_MONTH.search(q or ""):
        return ""
    if period_of(q, today)[2] != "this_year":
        return ""
    return (
        "Ich habe in Ihrer Frage keinen Zeitraum erkannt und deshalb das laufende Jahr genommen."
        if lang == "de"
        else "I did not recognise a period in your question, so I used this year so far."
    )


async def booking_search(run: Run, params: dict) -> Ledger:  # noqa: F821
    led = await _booking_search(run, params)
    if led.summary and (extra := default_period_note(params.get("question") or "", run.today, run.lang)):
        if extra not in led.summary:
            led.summary = led.summary.rstrip() + " " + extra
    return led


async def _booking_search(run: Run, params: dict) -> Ledger:  # noqa: F821
    q = str(params.get("question") or params.get("terms") or "")
    de = run.lang == "de"
    led = run.ledger
    start, end, kind, months = period_of(q, run.today)
    latest_q = bool(LAST_BOOKING.search(q))
    if latest_q and kind == "this_year":
        start, kind = (run.today - timedelta(days=400)).isoformat(), "since"
    names, items, customer, orders = await _names(run, start, end)
    s = subject_of(q, names, run.ctx.accounts, customer)
    if s.empty:
        extra = await doc_names(run.bank, q)
        if extra:
            s.terms = [w.lower() for w in extra]
            s.label = (" / ".join(extra), " / ".join(extra))
    if params.get("terms") and s.empty:
        extra = [t.strip() for t in str(params["terms"]).split("|") if t.strip()]
        s.terms, s.label = extra, (" / ".join(extra), " / ".join(extra))
    year_m = re.search(r"\b(20[12]\d)\b", q)
    when = _when(start, end, kind, run.lang)
    if s.depot:
        try:
            pf = await run.bank.get("/portfolio")
        except Exception:
            pf = {}
        value = pf.get("total_value_chf")
        if value is None:
            raise ValueError("no portfolio")
        name = pf.get("depot_name") or "Depot"
        led.doc_tokens.add(name)
        fid = led.add_figure(
            f"Value {name}", float(value), "CHF", source_api="/portfolio"
        )
        asof = pf.get("as_of") or run.today.isoformat()
        summary = (
            f"Ihr {name} ist {ph(fid)} wert (Stand {_day(asof, 'de')})."
            if de
            else f"Your {name} is worth {ph(fid)} (as of {_day(asof, 'en')})."
        )
        led.must_use, led.fixed_text = [fid], True
        return run.finish(
            "booking_search",
            {"question": q[:200]},
            summary,
            uispec.stack(uispec.kpi(name, fid)),
            [],
            count=0,
        )
    if s.account and GOAL_WORDS.search(q) and goal_amount(s.account) is not None:
        acc = s.account
        bal_v = float(acc.get("current_balance") or 0)
        goal_v = goal_amount(acc)
        bal = led.add_figure(
            f"Balance {acc.get('name')}", bal_v, "CHF", source_api="/accounts"
        )
        goal = led.add_figure(
            f"Savings goal {acc.get('name')}", goal_v, "CHF", source_api="/accounts"
        )
        gap = led.add_figure(
            f"Missing to the goal {acc.get('name')}",
            round(max(0.0, goal_v - bal_v), 2),
            "CHF",
            source_api="/accounts",
        )
        d = acc.get("balance_date") or run.today.isoformat()
        reached = bal_v >= goal_v
        if de:
            summary = (
                f"Auf {acc.get('name')} sind {ph(bal)} (Stand {_day(d, 'de')}); das Ziel von {ph(goal)} ist erreicht."
                if reached
                else f"Auf {acc.get('name')} sind {ph(bal)} (Stand {_day(d, 'de')}); bis zum Ziel von {ph(goal)} fehlen noch {ph(gap)}."
            )
        else:
            summary = (
                f"{acc.get('name')} holds {ph(bal)} (as of {_day(d, 'en')}); the goal of {ph(goal)} is reached."
                if reached
                else f"{acc.get('name')} holds {ph(bal)} (as of {_day(d, 'en')}); {ph(gap)} are missing to the goal of {ph(goal)}."
            )
        led.must_use, led.fixed_text = [gap if not reached else bal], True
        return run.finish(
            "booking_search",
            {"question": q[:200]},
            summary,
            uispec.stack(
                uispec.kpi(acc.get("name") or "", bal),
                uispec.kpi("Ziel" if de else "Goal", goal),
                uispec.kpi("Fehlt" if de else "Missing", gap),
            ),
            [],
            count=0,
        )
    if (
        s.account
        and BALANCE_WORDS.search(q)
        and not (
            FLOW_WORDS.search(q) and not re.search(r"\bleft\b|übrig|noch", q, re.I)
        )
    ):
        acc = s.account
        fid = led.add_figure(
            f"Balance {acc.get('name')}",
            float(acc.get("current_balance") or 0),
            "CHF",
            source_api="/accounts",
        )
        d = acc.get("balance_date") or run.today.isoformat()
        summary = (
            f"Auf {acc.get('name')} sind {ph(fid)} (Stand {_day(d, 'de')})."
            if de
            else f"{acc.get('name')} holds {ph(fid)} (as of {_day(d, 'en')})."
        )
        led.must_use, led.fixed_text = [fid], True
        return run.finish(
            "booking_search",
            {"question": q[:200]},
            summary,
            uispec.stack(uispec.kpi(acc.get("name") or "", fid)),
            [],
            count=0,
        )
    if s.account:
        acc = s.account
        own = [
            b
            for b in items
            if b.get("account_id") == acc.get("account_id")
            and start <= (b.get("booking_date") or "") <= end
            and b.get("transaction_type") != "interest"
        ]
        out_rows = [b for b in own if float(b["amount"]) < 0]
        in_rows = [b for b in own if float(b["amount"]) > 0]
        rows_b = out_rows if (OUT_OF.search(q) or not in_rows) else in_rows
        moved_out = rows_b is out_rows
        total = round(sum(abs(float(b["amount"])) for b in rows_b), 2)
        ids = [b["booking_id"] for b in rows_b]
        fid = led.add_figure(
            f"{'Out of' if moved_out else 'Into'} {acc.get('name')} {start} to {end}",
            total,
            "CHF",
            ids,
        )
        bal = led.add_figure(
            f"Balance {acc.get('name')}",
            float(acc.get("current_balance") or 0),
            "CHF",
            source_api="/accounts",
        )
        n = len(rows_b)
        if de:
            summary = (
                f"{when[:1].upper()}{when[1:]} sind {ph(fid)} in {_cnt(led, 'Transfers', n, ids)} Überträgen {'von' if moved_out else 'auf'} {acc.get('name')} {'abgeflossen' if moved_out else 'eingegangen'}; Saldo heute {ph(bal)}."
                if n
                else f"{when[:1].upper()}{when[1:]} gab es keine Überträge {'von' if moved_out else 'auf'} {acc.get('name')} ({ph(fid)}); Saldo heute {ph(bal)}."
            )
        else:
            summary = (
                f"{when[:1].upper()}{when[1:]} {_cnt(led, 'Transfers', n, ids)} transfers took {ph(fid)} {'out of' if moved_out else 'into'} {acc.get('name')}; it holds {ph(bal)} today."
                if n
                else f"{when[:1].upper()}{when[1:]} nothing moved {'out of' if moved_out else 'into'} {acc.get('name')} ({ph(fid)}); it holds {ph(bal)} today."
            )
        if n and moved_out and kind == "month" and WHY_RX.search(q):
            summary += " " + _why_short(led, items, acc, start, end, de)
        rows_n = [
            {
                "id": b["booking_id"],
                "date": b["booking_date"],
                "amount": float(b["amount"]),
            }
            for b in rows_b
        ]
        trows = []
        for r in rows_n[-12:]:
            f = led.add_figure(
                f"Transfer {r['date']}", abs(r["amount"]), "CHF", [r["id"]]
            )
            trows.append(
                {
                    "cells": [_day(r["date"], run.lang), {"fig": f}],
                    "booking_ids": [r["id"]],
                }
            )
        spec = (
            uispec.stack(uispec.table([("Datum" if de else "Date"), "CHF"], trows))
            if trows
            else uispec.stack(uispec.kpi(acc.get("name") or "", fid))
        )
        led.must_use, led.fixed_text = [fid], True
        return run.finish(
            "booking_search", {"question": q[:200]}, summary, spec, rows_n, count=n
        )

    label = s.label[1 if de else 0] or ("Ihre Suche" if de else "your search")
    led.doc_tokens.update(n for n in [label, *s.names] if any(ch.isdigit() for ch in n))
    cards_from = date.fromisoformat(start) - timedelta(days=5)
    if kind == "rolling":
        cards_from = cards_from.replace(day=1) - timedelta(days=5)
    cards = await analysis.fetch_card_rows(
        run.bank,
        run.ctx,
        cards_from.isoformat(),
        end,
    )
    if s.statement:
        rows_all = _statement_rows(
            items, months, run.today, int(year_m.group(1)) if year_m else None
        )
        if rows_all is None:
            rows_all = _rows_for(s, items, cards, orders, start, end)
    else:
        rows_all = _rows_for(s, items, cards, orders, start, end)
    if s.empty:
        rows_all = []
    debits = [
        r
        for r in rows_all
        if r["amount"] < 0
        and not run.ctx.is_own_transfer({**r, "cp_iban": "", "standing_order_id": ""})
    ]
    credits = [
        r for r in rows_all if r["amount"] > 0 and r["type"] != "card_settlement"
    ]
    net = bool(NET_WORDS.search(q)) and debits and credits
    if s.direction == "credit":
        rows, sign = (credits or debits), ("in" if credits else "out")
    else:
        rows, sign = (debits or credits), ("out" if debits else "in")
    if (
        not rows
        and s.terms
        and not _rows_for(s, items, cards, orders, "2000-01-01", run.today.isoformat())
    ):
        from_doc = await _from_documents(run, s, q, label)
        if from_doc is not None:
            return from_doc
    if not rows:
        fid = led.add_figure(f"{label} {start} to {end}", 0.0, "CHF", [])
        a, b = _day(start, run.lang), _day(end, run.lang)
        summary = (
            f"Ich habe zwischen {a} und {b} keine Buchungen zu {label} gefunden ({ph(fid)}); gesucht in allen Konten, Karten und Daueraufträgen, Ein- und Ausgängen."
            if de
            else f"I found no bookings matching {label} between {a} and {b} ({ph(fid)}); I searched all accounts, cards and standing orders, money in and out."
        )
        led.must_use, led.fixed_text = [fid], True
        return run.finish(
            "booking_search",
            {"question": q[:200]},
            summary,
            uispec.stack(uispec.kpi(label, fid)),
            [],
            count=0,
        )
    children: list[dict] = []
    total_v = round(sum(abs(r["amount"]) for r in rows), 2)
    if net:
        total_v = round(
            sum(abs(r["amount"]) for r in debits) - sum(r["amount"] for r in credits), 2
        )
        rows = debits + credits
    total = led.add_figure(
        f"{label} {'net ' if net else ''}{'received' if sign == 'in' else 'paid'} {start} to {end}",
        total_v,
        "CHF",
        _ids(rows),
    )
    n = len(rows)
    per_month = PER_MONTH.search(q)
    rate = None
    for r in reversed(rows):
        if m := re.search(r"\brate\s+(\d+)\s*/\s*(\d+)", r["text"], re.I):
            cand = (int(m.group(1)), int(m.group(2)), abs(r["amount"]), r)
            if rate is None or (rate[0] >= rate[1] and cand[0] < cand[1]):
                rate = cand
    if net:
        dsum = led.add_figure(
            f"{label} paid {start} to {end}",
            round(sum(abs(r["amount"]) for r in debits), 2),
            "CHF",
            _ids(debits),
        )
        csum = led.add_figure(
            f"{label} refunds {start} to {end}",
            round(sum(r["amount"] for r in credits), 2),
            "CHF",
            _ids(credits),
        )
        summary = (
            f"{when[:1].upper()}{when[1:]} netto {ph(total)} für {label}: {ph(dsum)} bezahlt, {ph(csum)} zurückerhalten."
            if de
            else f"{when[:1].upper()}{when[1:]} you paid {ph(total)} net for {label}: {ph(dsum)} paid, {ph(csum)} refunded."
        )
    elif rate and re.search(
        r"\b(how many|wie viele|left|übrig|remaining|noch)\b", q, re.I
    ):
        done, of, amt, last = rate
        left_v = led.add_figure(
            f"{label} instalments left",
            round((of - done) * amt, 2),
            "CHF",
            [last["id"]],
        )
        paid_all = [
            {"id": b["booking_id"], "amount": float(b["amount"])}
            for b in items
            if re.search(
                r"\brate\s+\d+\s*/\s*" + str(of), b.get("booking_text") or "", re.I
            )
            and (b.get("counterparty_name") or "") == last["counterparty"]
        ]
        paidf = led.add_figure(
            f"{last['counterparty']} instalments paid so far",
            round(sum(abs(r["amount"]) for r in paid_all), 2),
            "CHF",
            _ids(paid_all),
        )
        summary = (
            f"{last['counterparty']}: Rate {_cnt(led, 'Instalment paid', done)} von {_cnt(led, 'Instalments', of)} ist bezahlt ({_day(last['date'], 'de')}); {_cnt(led, 'Instalments left', of - done)} Raten fehlen noch ({ph(left_v)}); bisher bezahlt {ph(paidf)}."
            if de
            else f"{last['counterparty']}: instalment {_cnt(led, 'Instalment paid', done)} of {_cnt(led, 'Instalments', of)} is paid ({_day(last['date'], 'en')}); {_cnt(led, 'Instalments left', of - done)} are left ({ph(left_v)}); paid so far {ph(paidf)}."
        )
        total = paidf
    elif per_month:
        latest: dict[str, dict] = {}
        for r in rows:
            latest[r["counterparty"] or r["text"]] = r
        figs = []
        for cp, r in latest.items():
            f = led.add_figure(
                f"{cp} latest {r['date']}", abs(r["amount"]), "CHF", [r["id"]]
            )
            figs.append((cp, f, r))
        mv = led.add_figure(
            f"{label} per month",
            round(sum(abs(r["amount"]) for _, _, r in figs), 2),
            "CHF",
            [r["id"] for _, _, r in figs],
        )
        parts = ", ".join(f"{cp} {ph(f)}" for cp, f, _ in figs[:4])
        summary = (
            f"{label}: {ph(mv)} pro Monat ({parts}; letzte Buchungen)."
            if de and len(figs) > 1
            else f"{label}: {ph(mv)} pro Monat (letzte Buchung {_day(figs[0][2]['date'], 'de')})."
            if de
            else f"{label}: {ph(mv)} per month ({parts}; latest bookings)."
            if len(figs) > 1
            else f"{label}: {ph(mv)} per month (latest booking {_day(figs[0][2]['date'], 'en')})."
        )
        total = mv
    elif pair := same_month_years(q, run.today):
        mo, y0, y1 = pair
        nm = DE_MONTHS[mo - 1] if de else date(2000, mo, 1).strftime("%B")
        parts = []
        for y in (y1, y0):
            a, b = _month_window(mo, run.today, y)
            rs = [r for r in rows if a <= r["date"] <= b]
            v = round(sum(abs(r["amount"]) for r in rs), 2)
            parts.append((f"{nm} {y}", led.add_figure(f"{label} {nm} {y}", v, "CHF", _ids(rs)), v, len(rs)))
        cap = label[:1].upper() + label[1:]
        body = "; ".join(
            f"{yl} {ph(f)} ({_cnt(led, yl + chr(32) + label, c)})" if c else (f"{yl}: keine Buchung" if de else f"{yl}: none")
            for yl, f, _, c in parts
        )
        diff = round(abs(parts[0][2] - parts[1][2]), 2)
        if diff < 0.005:
            tail = " Gleich viel." if de else " The same."
        else:
            df = led.add_figure(f"{label} {nm} {y1} vs {y0} difference", diff, "CHF", [])
            more = parts[0][2] > parts[1][2]
            tail = (
                f" {nm} {y1}: {ph(df)} {'mehr' if more else 'weniger'} als {nm} {y0}."
                if de
                else f" {nm} {y1}: {ph(df)} {'more' if more else 'less'} than {nm} {y0}."
            )
        summary = f"{cap}: {body}.{tail}"
        children.append(
            uispec.table(
                [("Monat" if de else "Month"), "CHF", ("Anzahl" if de else "Count")],
                [{"cells": [yl, {"fig": f}, str(c)], "booking_ids": []} for yl, f, _, c in parts],
            )
        )
    elif len(months) >= 2:
        parts, best = [], None
        for mo in months:
            rs = [
                r
                for r in rows
                if int((r.get("stmt_month") or int(r["date"][5:7]))) == mo
            ]
            v = round(sum(abs(r["amount"]) for r in rs), 2)
            f = led.add_figure(
                f"{label} {DE_MONTHS[mo - 1] if de else date(2000, mo, 1).strftime('%B')}",
                v,
                "CHF",
                _ids(rs),
            )
            nm = DE_MONTHS[mo - 1] if de else date(2000, mo, 1).strftime("%B")
            when_m = (
                (" am " if de else " on ")
                + ", ".join(_day(r["date"], run.lang) for r in rs)
                if 0 < len(rs) <= 2
                else ""
            )
            parts.append((nm, f, v, len(rs), when_m))
        vals = [x[2] for x in parts]
        best = parts[vals.index(max(vals))]
        same = len(set(vals)) == 1
        cap = label[:1].upper() + label[1:]
        body = "; ".join(
            f"{nm} {ph(f)}" + (w if w else f" ({_cnt(led, nm + chr(32) + label, c)})")
            if c
            else (f"{nm}: keine Buchung" if de else f"{nm}: none")
            for nm, f, _, c, w in parts
        )
        summary = (
            f"{cap}: {body}." + ("" if same else f" Mehr im {best[0]}.")
            if de
            else f"{cap}: {body}." + ("" if same else f" More in {best[0]}.")
        )
        parts = [x[:4] for x in parts]
        trows = [
            {"cells": [nm, {"fig": f}, str(c)], "booking_ids": []}
            for nm, f, _, c in parts
        ]
        children.append(
            uispec.table(
                [("Monat" if de else "Month"), "CHF", ("Anzahl" if de else "Count")],
                trows,
            )
        )
    elif len(s.groups) >= 2:
        parts = []
        for gl, ms in s.groups:
            rs = [
                r
                for r in rows
                if any(
                    _term_hit(f"{r['counterparty']} {r['text']}".lower(), t) for t in ms
                )
            ]
            v = round(sum(abs(r["amount"]) for r in rs), 2)
            parts.append(
                (
                    gl,
                    led.add_figure(f"{gl} {start} to {end}", v, "CHF", _ids(rs)),
                    v,
                    len(rs),
                )
            )
        top = max(parts, key=lambda x: x[2])
        via_notes = []
        for gl, ms in s.groups:
            via = [
                r
                for r in rows
                if any(_term_hit(f"{r['counterparty']} {r['text']}".lower(), t) for t in ms)
                and r["counterparty"]
                and not any(_term_hit(r["counterparty"].lower(), t) for t in ms)
            ]
            if via:
                vf = led.add_figure(
                    f"{gl} paid via {via[0]['counterparty']}",
                    round(sum(abs(r["amount"]) for r in via), 2),
                    "CHF",
                    _ids(via),
                )
                via_notes.append(
                    f" {gl}: inklusive {ph(vf)} über {via[0]['counterparty']} (Buchungstext nennt {gl})."
                    if de
                    else f" {gl} includes {ph(vf)} paid via {via[0]['counterparty']} (the booking text names {gl})."
                )
        body = "; ".join(
            f"{gl} {ph(f)} ({_cnt(led, gl + chr(32) + label, c)})"
            for gl, f, _, c in parts
        )
        summary = (
            f"{when[:1].upper()}{when[1:]}: {body}. Mehr bei {top[0]}."
            if de
            else f"{when[:1].upper()}{when[1:]}: {body}. More at {top[0]}."
        )
        summary += "".join(via_notes)
        trows = [
            {"cells": [gl, {"fig": f}, str(c)], "booking_ids": []}
            for gl, f, _, c in parts
        ]
        children.append(
            uispec.table(
                [("Händler" if de else "Payee"), "CHF", ("Anzahl" if de else "Count")],
                trows,
            )
        )
    elif latest_q:
        last = rows[-1]
        f = led.add_figure(
            f"{last['counterparty'] or label} {last['date']}",
            abs(last["amount"]),
            "CHF",
            [last["id"]],
        )
        d = _day(last["date"], run.lang)
        who = last["counterparty"] or label
        if sign == "in":
            summary = (
                f"Zuletzt kamen {ph(f)} am {d} von {who}."
                if de
                else f"The last one was {ph(f)} from {who} on {d}."
            )
        else:
            summary = (
                f"Zuletzt haben Sie am {d} {ph(f)} an {who} bezahlt."
                if de
                else f"You last paid {ph(f)} to {who} on {d}."
            )
        same_day = [r for r in rows if r["date"] == last["date"]]
        if len(same_day) > 1:
            parts_d = " + ".join(
                ph(led.add_figure(f"{r['counterparty'] or label} {r['date']} {r['id']}", abs(r["amount"]), "CHF", [r["id"]]))
                for r in same_day
            )
            f = led.add_figure(
                f"{last['counterparty'] or label} {last['date']} total",
                round(sum(abs(r["amount"]) for r in same_day), 2),
                "CHF",
                _ids(same_day),
            )
            k = _cnt(led, "Bookings that day", len(same_day))
            if sign == "in":
                summary = (
                    f"Zuletzt kamen am {d} {ph(f)} von {who} ({k} Buchungen: {parts_d})."
                    if de
                    else f"The last one was {ph(f)} from {who} on {d} ({k} bookings: {parts_d})."
                )
            else:
                summary = (
                    f"Zuletzt haben Sie am {d} {ph(f)} an {who} bezahlt ({k} Buchungen: {parts_d})."
                    if de
                    else f"You last paid {ph(f)} to {who} on {d} ({k} bookings: {parts_d})."
                )
        elif len(rows) > 1:
            prev = rows[-2]
            pf = led.add_figure(
                f"{prev['counterparty'] or label} {prev['date']}",
                abs(prev["amount"]),
                "CHF",
                [prev["id"]],
            )
            summary += (
                f" Davor am {_day(prev['date'], 'de')}: {ph(pf)}."
                if de
                else f" Before that on {_day(prev['date'], 'en')}: {ph(pf)}."
            )
        total = f
    else:
        dates = ""
        if n <= 3:
            dates = (" am " if de else " on ") + ", ".join(
                _day(r["date"], run.lang) for r in rows
            )
        if s.statement and months and n == 1:
            mname = (
                DE_MONTHS[months[0] - 1]
                if de
                else date(2000, months[0], 1).strftime("%B")
            )
            summary = (
                f"Ihre Kreditkartenrechnung für {mname} {start[:4]} betrug {ph(total)}, belastet am {_day(rows[0]['date'], 'de')}."
                if de
                else f"Your credit card bill for {mname} {start[:4]} was {ph(total)}, debited on {_day(rows[0]['date'], 'en')}."
            )
        elif sign == "in":
            summary = (
                f"{when[:1].upper()}{when[1:]} haben Sie {ph(total)} von {label} erhalten ({_cnt(led, 'Bookings', n, _ids(rows))} {'Buchung' if n == 1 else 'Buchungen'}{dates})."
                if de
                else f"{when[:1].upper()}{when[1:]} you received {ph(total)} from {label} ({_cnt(led, 'Bookings', n, _ids(rows))} {'booking' if n == 1 else 'bookings'}{dates})."
            )
        else:
            summary = (
                f"{when[:1].upper()}{when[1:]} haben Sie {ph(total)} für {label} bezahlt ({_cnt(led, 'Bookings', n, _ids(rows))} {'Buchung' if n == 1 else 'Buchungen'}{dates})."
                if de
                else f"{when[:1].upper()}{when[1:]} you paid {ph(total)} for {label} ({_cnt(led, 'Bookings', n, _ids(rows))} {'booking' if n == 1 else 'bookings'}{dates})."
            )
    if (
        kind == "rolling"
        and not net
        and not per_month
        and not latest_q
        and len(s.groups) < 2
        and not s.statement
    ):
        fa, fb = analysis.months_back(run.today, _months_between(start, end))
        full = [
            r
            for r in _rows_for(s, items, cards, orders, fa, fb)
            if (
                r["amount"] < 0
                and not run.ctx.is_own_transfer(
                    {**r, "cp_iban": "", "standing_order_id": ""}
                )
                if sign == "out"
                else r["amount"] > 0 and r["type"] != "card_settlement"
            )
        ]
        summary += full_months_note(led, label, total_v, full, fa, fb, run.lang)
    if not children:
        by_m = analysis.by_month(rows, start, end) if len(months) < 2 else []
        if len([g for g in by_m if g["count"]]) > 1 and len(by_m) <= 24:
            points = []
            for g in by_m:
                f = led.add_figure(
                    f"{label} {g['key']}", g["value"], "CHF", g["booking_ids"]
                )
                points.append(
                    {"label": g["key"], "fig": f, "booking_ids": g["booking_ids"]}
                )
            children.append(
                uispec.chart(
                    "bar", f"{label}: " + ("pro Monat" if de else "per month"), points
                )
            )
        else:
            trows = []
            for r in rows[-8:]:
                f = led.add_figure(
                    f"{r['counterparty'] or label} {r['date']}",
                    abs(r["amount"]),
                    "CHF",
                    [r["id"]],
                )
                trows.append(
                    {
                        "cells": [
                            _day(r["date"], run.lang),
                            r["counterparty"] or r["text"][:40],
                            {"fig": f},
                        ],
                        "booking_ids": [r["id"]],
                    }
                )
            children.append(
                uispec.table(
                    [
                        ("Datum" if de else "Date"),
                        ("Gegenpartei" if de else "Counterparty"),
                        "CHF",
                    ],
                    trows,
                )
            )
    seen_cp = {(r.get("counterparty") or "").lower() for r in cards} | {
        (b.get("counterparty_name") or "").lower() for b in items
    }
    s.left_out = [n for n in s.left_out if n.lower() in seen_cp]
    if s.left_out:
        names_out = ", ".join(s.left_out[:3])
        summary += (
            f" Nur {label}, ohne {names_out}."
            if de
            else f" {label} only, without {names_out}."
        )
    led.must_use, led.fixed_text = [total], True
    return run.finish(
        "booking_search",
        {"question": q[:200]},
        summary,
        uispec.stack(*children),
        rows,
        count=n,
    )



SKIP_RECIPES = {
    "booking_search",
    "propose_payment",
    "propose_memory",
    "propose_standing_order_3a",
    "bank_products",
    "credit_check",
    "rate_scenario",
    "budget_plan",
    "scenario_working_hours",
    "scenario_canton_move",
    "money_diagram",
    "topics_and_goals",
    "savings_ideas",
    "afford_payments",
    "cash_until_salary",
    "contract_vs_reality",
}


FORWARD_RECIPES = {"next_salary", "upcoming", "cash_until_salary"}


def mismatch(
    subject: Subject,
    led,
    own_names: set[str] | None = None,
    question: str = "",
    today: date | None = None,
) -> bool:
    if subject.empty:
        return False
    name = (led.recipe or {}).get("name", "")
    if len(months_in(question or "")) >= 2 and name in (
        "credit_check",
        "spending_filtered",
        "compare_months",
    ):
        return True
    if (
        name in FORWARD_RECIPES
        and today
        and PERIOD_RX.search(question or "")
        and period_of(question, today)[2]
        in ("month", "months", "year", "since", "rolling")
    ):
        return True
    if name == "credit_check":
        hay_c = " ".join(
            [f.get("label", "") for f in led.figures] + [led.summary or ""]
        ).lower()
        if subject.terms and not any(k and k in hay_c for k in subject.keys()):
            return True
        if re.search(
            r"\b(how much|wie ?viel|wieviel|total|insgesamt)\b", question or "", re.I
        ) and (
            not today
            or period_of(question, today)[2]
            in ("this_year", "year", "since", "months", "rolling")
        ):
            return True
    if name == "credit_check" and today and PERIOD_RX.search(question or ""):
        qa, qb, kind, _ = period_of(question, today)
        if kind in ("month", "months", "year", "since", "rolling"):
            hay_d = " ".join(
                [f.get("label", "") for f in led.figures] + [led.summary or ""]
            )
            seen = re.findall(r"20[12][0-9]-[01][0-9]-[0-3][0-9]", hay_d)
            if seen and not any(qa <= d <= qb for d in seen):
                return True
    if (
        name == "spending_filtered"
        and len(subject.groups) >= 2
        and COMPARE_OR.search(question or "")
    ):
        return True
    if (
        LAST_BOOKING.search(question or "")
        and name != "booking_search"
        and not name.startswith("doc_")
        and not subject.account
    ):
        return True
    if name in SKIP_RECIPES or name.startswith("doc_"):
        return False
    if (
        subject.account
        and (BALANCE_WORDS.search(question or "") or GOAL_WORDS.search(question or ""))
        and not FLOW_WORDS.search(question or "")
        and not any(
            (f.get("label") or "").lower().startswith(("balance", "saldo"))
            and (subject.account.get("name") or "").lower()
            in (f.get("label") or "").lower()
            for f in led.figures
        )
    ):
        return True
    hay = " ".join(
        [f.get("label", "") for f in led.figures]
        + [str((led.recipe or {}).get("params", "")), led.summary or ""]
    ).lower()
    keys = subject.keys()
    hit = any(k and k in hay for k in keys) or any(
        w in hay
        for k in subject.names
        for w in _tokens(k)
        if w not in GENERIC_NAME_WORDS and len(w) >= 4
    )
    if subject.types and not subject.terms:
        hit = hit and not (subject.direction == "credit" and "spending" in hay)
    zero = (
        bool(led.must_use)
        and not any(o and o in hay for o in (own_names or set()))
        and all(
            abs(next((f["value"] for f in led.figures if f["id"] == fid), 1.0)) < 0.005
            for fid in led.must_use
        )
    )
    per_month = (
        bool(PER_MONTH.search(question or ""))
        and not PER_MONTH.search(led.summary or "")
        and name == "spending_filtered"
    )
    two_months = len(months_in(question or "")) >= 2 and name in (
        "credit_check",
        "spending_filtered",
        "compare_months",
    )
    return (
        (not hit)
        or zero
        or per_month
        or two_months
        or wrong_period(led, name, question, today)
    )


WINDOW_RECIPES = {"spending_filtered", "online_shops", "spending_by_category"}


def wrong_period(led, name: str, question: str, today: date | None = None) -> bool:
    if name == "rent_check" and today and question and PERIOD_RX.search(question):
        qa, qb, kind, _ = period_of(question, today)
        if kind not in ("this_year", "year", "since", "month"):
            return False
        months = ((led.recipe or {}).get("params") or {}).get("months") or 3
        try:
            ra = analysis.same_day_back(today, int(months))
        except (TypeError, ValueError):
            return False
        return (
            abs((date.fromisoformat(qa) - ra).days) > 3
            or qb < (today - timedelta(days=3)).isoformat()
        )
    if (
        not today
        or name not in WINDOW_RECIPES
        or not question
        or not PERIOD_RX.search(question)
    ):
        return False
    dates = []
    for f in led.figures:
        dates += re.findall(r"20[12][0-9]-[01][0-9]-[0-3][0-9]", f.get("label", ""))
    if not dates:
        return False
    try:
        ra, rb = date.fromisoformat(min(dates)), date.fromisoformat(max(dates))
        qa, qb, _, _ = period_of(question, today)
    except ValueError:
        return False
    return (
        abs((date.fromisoformat(qa) - ra).days) > 3
        or abs((date.fromisoformat(qb) - rb).days) > 3
    )


ORG_AFTER = r"[^\n]{0,40}?\b(AG|SA|GmbH|Versicherung\w*|Krankenkasse|Kasse|Assurance|Insurance)\b"


async def doc_names(bank, text: str) -> list[str]:
    from . import docstore

    words = [w for w in _caps(" " + (text or "")) if len(w) >= 4]
    words = [
        p
        for w in words
        for p in re.split(r"[-–]", w)
        if len(p) >= 4 and _norm(p.lower()) not in STOP
    ]
    if not words:
        return []
    try:
        docs = (await bank.get("/documents")).get("items", [])
    except Exception:
        return []
    token = getattr(bank, "token", "") or ""
    found = []
    for d in docs[:8]:
        body = (docstore.peek(token, d.get("id") or "") or {}).get("text") or ""
        for w in words:
            if w not in found and re.search(r"\b" + re.escape(w) + ORG_AFTER, body):
                found.append(w)
    return found


async def subject_for(bank, ctx, today: date, text: str) -> Subject:
    run = Run(bank, ctx, today)
    start, end, _, _ = period_of(text, today)
    names, _, customer, _ = await _names(run, start, end)
    s = subject_of(text, names, ctx.accounts, customer)
    if s.empty:
        extra = await doc_names(bank, text)
        if extra:
            s.terms = [w.lower() for w in extra]
            s.label = (" / ".join(extra), " / ".join(extra))
    return s


RECIPES = {"booking_search": booking_search}



FOLLOW = re.compile(
    r"^\W*(and|und|what about|how about|same for|also|auch|dasselbe|was ist mit|wie ist es mit|und was|und wie)\b",
    re.I,
)
PERIOD_RX = re.compile(
    r"\b(?:(?:this|last|previous|current)\s+(?:year|month)|(?:dieses|letztes|vergangenes|im letzten|im)\s+(?:jahr|vorjahr)"
    r"|(?:diesen|letzten|vorigen)\s+monat|so far|bisher|year to date|seit jahresbeginn"
    r"|(?:(?:in|im|for|für|since|seit|of)\s+)?(?:"
    + "|".join(sorted(LONG_MONTHS, key=len, reverse=True))
    + r")(?:\s+20[12]\d)?"
    r"|(?:(?:in|im)\s+)?20[12]\d)\b"
    r"|"
    + SEASON_RX.pattern
    + r"|"
    + QUARTER_RX.pattern
    + r"|"
    + LAST_QUARTER.pattern
    + r"|"
    + LAST_N.pattern
    + r"|\b(?:since|seit|sit|from|ab)\s+(?:"
    + "|".join(sorted(LONG_MONTHS, key=len, reverse=True))
    + r")\b",
    re.I,
)


def _caps(text: str) -> list[str]:
    words = re.findall(r"[A-Za-zÀ-ÿ][\wÀ-ÿ&'-]*", text or "")
    return [
        w
        for i, w in enumerate(words)
        if w[:1].isupper() and i > 0 and _norm(w.lower()) not in STOP and len(w) >= 3
    ]


def _swap_name(prev: str, rest: str) -> str | None:
    new = [w for w in re.findall(r"[A-Za-zÀ-ÿ][\wÀ-ÿ&'-]*", rest) if w[:1].isupper()]
    new = [w for w in new if _norm(w.lower()) not in STOP and len(w) >= 3]
    old = _caps(prev)
    if not new or len(old) != 1 or len(new) > 3:
        return None
    return re.sub(r"\b" + re.escape(old[0]) + r"\b", " ".join(new), prev, count=1)


def merge_followup(user_texts: list[str], depth: int = 0) -> str | None:
    if len(user_texts) < 2 or depth > 3:
        return None
    cur = user_texts[-1].strip()
    words = re.findall(r"\w+", cur)
    if not words or len(words) > 9:
        return None
    periods = [m.group(0) for m in PERIOD_RX.finditer(cur)]
    if not (FOLLOW.search(cur) or (periods and len(words) <= 4)):
        return None
    prev = merge_followup(user_texts[:-1], depth + 1) or user_texts[-2].strip()
    rest = PERIOD_RX.sub(" ", FOLLOW.sub(" ", cur))
    content = [
        w
        for w in _tokens(rest)
        if _norm(w) not in STOP and w not in ("much", "many", "viel", "viele")
    ]
    if content:
        if periods:
            return cur
        swapped = _swap_name(prev, rest)
        if swapped:
            return swapped
        prev_p = [m.group(0) for m in PERIOD_RX.finditer(prev)]
        return cur.rstrip("?!. ") + (" " + prev_p[0] if prev_p else "") + "?"
    if not periods:
        return None
    new_p = " ".join(periods)
    if PERIOD_RX.search(prev):
        first = iter([new_p])
        base = PERIOD_RX.sub(lambda _m: next(first, " "), prev)
        return re.sub(r"\s+", " ", base.rstrip("?!. ")).strip() + "?"
    return re.sub(r"\s+", " ", prev.rstrip("?!. ") + " " + new_p).strip() + "?"
