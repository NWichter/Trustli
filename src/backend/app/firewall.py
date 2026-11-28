"""Query firewall for web search: nothing that identifies the customer or their money may leave the bank.

`check_query` looks at a search query before it is sent. It blocks anything shaped like personal data
(IBAN, amounts, e-mail, phone, addresses, birth dates, contract and reference numbers, long numbers)
and anything that equals a value from the customer's own data (names, partner, children, payees).
The result lists the reasons without repeating the blocked text.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel

Kind = Literal[
    "name",
    "counterparty",
    "amount",
    "iban",
    "account_number",
    "address",
    "birth_date",
    "reference_number",
    "email",
    "phone",
    "long_number",
    "profile_value",
]


class Reason(BaseModel):
    kind: Kind
    hint: str


class FirewallResult(BaseModel):
    allowed: bool
    reasons: list[Reason] = []

    @property
    def kinds(self) -> set[str]:
        return {r.kind for r in self.reasons}


# Chains and brands whose name alone says nothing private; set allow_public_merchants=False to block them too.
PUBLIC_BRANDS = {
    "migros",
    "coop",
    "denner",
    "lidl",
    "aldi",
    "volg",
    "manor",
    "globus",
    "ikea",
    "sbb",
    "zvv",
    "swisscom",
    "sunrise",
    "salt",
    "netflix",
    "spotify",
    "disney",
    "amazon",
    "galaxus",
    "digitec",
    "zalando",
    "brack",
    "apple",
    "mcdonald's",
    "starbucks",
    "uber",
    "booking.com",
    "airbnb",
    "easyjet",
    "swiss",
    "shell",
    "migrol",
    "avia",
    "ratp",
    "decathlon",
}
GENERIC_WORDS = {
    "privatkonto",
    "sparkonto",
    "vorsorgekonto",
    "depot",
    "ti&m demo bank",
    "ti&m demo bank ag",
    "mama",
    "kartenservice",
    "geldautomat",
    "bancomat",
    "rechnung",
    "miete",
    "lohn",
    "steuern",
}


def _plain(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)
    )


def variants(s: str) -> set[str]:
    low = s.lower().strip()
    out = {low, _plain(low)}
    ascii_e = (
        low.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    )
    out |= {ascii_e, _plain(ascii_e)}
    return {re.sub(r"\s+", " ", v) for v in out if v}


def _phrase_regex(phrases: Iterable[str]) -> re.Pattern | None:
    alts = sorted(
        {re.escape(v) for p in phrases for v in variants(p)}, key=len, reverse=True
    )
    if not alts:
        return None
    return re.compile(r"(?<![\w])(?:" + "|".join(alts) + r")(?![\w])", re.I)


def _mask(s: str) -> str:
    s = s.strip()
    if len(s) <= 2:
        return "*" * len(s)
    return s[0] + "*" * (len(s) - 2) + s[-1]


@dataclass
class ProfileValues:

    names: set[str] = field(default_factory=set)
    counterparties: set[str] = field(default_factory=set)
    ibans: set[str] = field(default_factory=set)
    numbers: set[str] = field(default_factory=set)
    emails: set[str] = field(default_factory=set)
    phones: set[str] = field(default_factory=set)
    birth_dates: set[str] = field(default_factory=set)
    addresses: set[str] = field(default_factory=set)
    amounts: set[str] = field(default_factory=set)
    other: set[str] = field(default_factory=set)

    @classmethod
    def coerce(cls, value: Any) -> ProfileValues:
        if isinstance(value, ProfileValues):
            return value
        if isinstance(value, dict):
            known = {
                k: {
                    str(x)
                    for x in (v if isinstance(v, (set, list, tuple)) else [v])
                    if x
                }
                for k, v in value.items()
                if k in cls.__dataclass_fields__
            }
            return cls(**known)
        return cls(other={str(v) for v in value if v})


def _date_variants(iso: str) -> set[str]:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso)
    if not m:
        return {iso}
    y, mo, d = m.groups()
    months = [
        "januar",
        "februar",
        "märz",
        "april",
        "mai",
        "juni",
        "juli",
        "august",
        "september",
        "oktober",
        "november",
        "dezember",
    ]
    name = months[int(mo) - 1]
    return {
        iso,
        f"{d}.{mo}.{y}",
        f"{int(d)}.{int(mo)}.{y}",
        f"{int(d)}. {name} {y}",
        f"{int(d)}.{name} {y}",
        f"{d}/{mo}/{y}",
        f"{d}.{mo}.{y[2:]}",
    }


def _child_names(text: str) -> set[str]:
    return set(re.findall(r"([A-ZÄÖÜ][\wäöüß-]+),?\s+geb\.", text or ""))


LEGAL_FORM = re.compile(r"\s*\(.*?\)|\s+(?:AG|GmbH|SA|S\.r\.l\.|Ltd|AB)\b\.?", re.I)


def _strip_legal(name: str) -> str:
    return re.sub(r"\s+", " ", LEGAL_FORM.sub("", name)).strip(" ,")


def flatten_document(dump: dict) -> dict:
    out: dict = {}
    for name, item in (dump or {}).items():
        if isinstance(item, dict) and "value" in item:
            out[name] = item["value"]
        elif isinstance(item, list):
            for i, row in enumerate(item):
                for cell, ev in (row.get("cells") or {}).items() if isinstance(row, dict) else []:
                    out[f"{name}.{i}.{cell}"] = ev.get("value") if isinstance(ev, dict) else ev
    return out


def profile_from_data(
    customer: dict,
    accounts: Iterable[dict] = (),
    payees: Iterable[dict] = (),
    bookings: Iterable[dict] = (),
    documents: Iterable[dict] = (),
    allow_public_merchants: bool = True,
    card_transactions: Iterable[dict] = (),
    payments: Iterable[dict] = (),
    standing_orders: Iterable[dict] = (),
    upcoming: Iterable[dict] = (),
    loans: Iterable[dict] = (),
) -> ProfileValues:
    p = ProfileValues()
    for key in ("first_name", "last_name", "advisor_name"):
        v = (customer.get(key) or "").strip()
        if v:
            p.names.add(v)
    partner = re.match(r"([A-ZÄÖÜ][\wäöüß-]+(?: [A-ZÄÖÜ][\wäöüß-]+)?)", customer.get("partner_name") or "")
    if partner:
        p.names |= {partner.group(1), partner.group(1).split()[0]}
    first, last = customer.get("first_name"), customer.get("last_name")
    if first and last:
        p.names |= {f"{first} {last}", f"{last} {first}", f"{first[0]}. {last}"}
    p.names |= _child_names(str(customer.get("children") or ""))
    p.names = {n for n in p.names if n and len(n) >= 3}
    if customer.get("email"):
        p.emails.add(customer["email"])
    if customer.get("advisor_email"):
        p.emails.add(customer["advisor_email"])
    for key in ("mobile", "advisor_phone"):
        if customer.get(key):
            p.phones.add(customer[key])
    if customer.get("birth_date"):
        p.birth_dates |= _date_variants(customer["birth_date"])
    for kid in re.findall(
        r"geb\.\s*(\d{2})\.(\d{2})\.(\d{4})", str(customer.get("children") or "")
    ):
        p.birth_dates.add(".".join(kid))
    if customer.get("street"):
        p.addresses.add(customer["street"])
        if customer.get("zip") and customer.get("city"):
            p.addresses.add(f"{customer['zip']} {customer['city']}")
    if customer.get("property"):
        for addr in re.findall(
            r"[A-ZÄÖÜ][\wäöüß]+(?:strasse|weg|gasse|platz)\s+\d+[a-z]?",
            str(customer["property"]),
        ):
            p.addresses.add(addr)
    if customer.get("customer_id"):
        p.numbers.add(customer["customer_id"])
    def amount(v: Any) -> None:
        if (c := canonical_amount(v)) is not None:
            p.amounts.add(c)

    amount(customer.get("gross_salary_chf"))
    for a in accounts:
        if a.get("iban"):
            p.ibans.add(a["iban"])
        for key in ("current_balance", "current_balance_chf", "opening_balance"):
            amount(a.get(key))
    for pay in payees:
        if pay.get("iban"):
            p.ibans.add(pay["iban"])
        if pay.get("name"):
            p.counterparties.add(pay["name"])
    for b in bookings:
        if b.get("counterparty_name"):
            p.counterparties.add(b["counterparty_name"])
        if b.get("counterparty_iban"):
            p.ibans.add(b["counterparty_iban"])
        amount(b.get("amount"))
        amount(b.get("balance_after"))
        amount(b.get("original_amount"))
    for t in card_transactions:
        amount(t.get("amount_chf"))
        amount(t.get("original_amount"))
    for pay in payments:
        amount(pay.get("amount"))
        amount(pay.get("amount_chf"))
    for so in standing_orders:
        amount(so.get("amount"))
    for u in upcoming:
        amount(u.get("amount"))
        amount(u.get("amount_chf"))
    for loan in loans:
        for key in ("balance", "original_amount", "annual_interest_chf", "lending_value_chf", "amortisation_amount"):
            amount(loan.get(key))
    for doc in documents:
        for k, v in (doc or {}).items():
            if re.search(r"number|iban|reference", k) and v:
                (p.ibans if "iban" in k else p.numbers).add(str(v))
            elif not isinstance(v, bool) and (
                isinstance(v, (int, float, Decimal))
                or (isinstance(v, str) and re.fullmatch(r"-?\d+(?:\.\d{1,2})?", v.strip()))
            ):
                amount(v)
    for c in list(p.counterparties):
        p.counterparties.add(_strip_legal(c))
        head = re.split(r"\s+(?:AG|GmbH|SA|S\.r\.l\.|Ltd|AB)\b|\s*[(,]", c, maxsplit=1)[0].strip()
        if len(head.split()) >= 2 or len(head) >= 6:
            p.counterparties.add(head)
    p.counterparties = {
        c
        for c in p.counterparties
        if len(c) >= 4
        and _plain(c.lower()) not in GENERIC_WORDS
        and not (
            allow_public_merchants
            and re.split(r"[\s(,.]", c.lower())[0] in PUBLIC_BRANDS
        )
    }
    return p



IBAN_RE = re.compile(
    r"\b[A-Z]{2}\d{2}(?:[ ]?[0-9A-Z]{4}){2,7}(?:[ ]?[0-9A-Z]{1,4})?\b", re.I
)
IBAN_PARTIAL_RE = re.compile(r"\b(?:CH|LI|DE|FR|IT|AT)\d{2}(?:\s?\d{2,4}){2,}\b", re.I)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+|00)\d{2}[\s./-]?\(?\d{1,2}\)?(?:[\s./-]?\d{2,4}){2,4}(?!\d)|(?<!\d)0\d{2}[\s./-]?\d{3}[\s./-]?\d{2}[\s./-]?\d{2}(?!\d)"
)
AMOUNT_RE = re.compile(
    r"(?:\b(?:CHF|EUR|USD|GBP|Fr|SFr|Franken|Euro)\.?\s*[-+]?\d[\d'’.,]*|[-+]?\d[\d'’.,]*\s*(?:CHF|EUR|USD|GBP|Fr\b\.?|SFr|Franken|Euro|\.-|\.–|€|\$))",
    re.I,
)
DECIMAL_AMOUNT_RE = re.compile(
    r"(?<![\d.])\d{1,3}(?:['’]\d{3})+(?:\.\d{2})?(?![\d])|(?<![\d.])\d+[.,]\d{2}(?![\d.]|\s*%)"
)
DATE_FULL_RE = re.compile(
    r"\b(?:\d{1,2}[./]\d{1,2}[./](?:19|20)?\d{2}|\d{4}-\d{2}-\d{2}|\d{1,2}\.?\s*(?:Januar|Februar|März|Maerz|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember|January|February|March|May|June|July|October|December)\s+\d{4})\b",
    re.I,
)
STREET_RE = re.compile(
    r"\b[A-ZÄÖÜ][\wäöüß.-]*(?:strasse|straße|str\.|weg|gasse|platz|allee|rain|ring|quai|route|rue)\s*\d+\s*[a-z]?\b",
    re.I,
)
ZIP_CITY_RE = re.compile(r"\b(?!19\d\d|20\d\d)[1-9]\d{3}\s+[A-ZÄÖÜ][a-zäöüé]{2,}\b")
REF_RE = re.compile(
    r"\b[A-Z]{1,5}-\d{2,}(?:[-./ ]\d+)*\b|\b\d{4}-\d{4}\.\d{2}\b|\b\d{3}\.\d{4}\.\d{4}\.\d{2}\b|\b\d{1,3}(?:\.\d{2,4}){2,}\b|\b\d{4}-\d{3,}\b|\b(?:Nr|No|Nummer|Policen?|Vertrag|Referenz|Ref)\.?\s*:?\s*[A-Z0-9][\w./-]{3,}\b",
    re.I,
)
LONG_NUMBER_RE = re.compile(r"(?<![\w.])\d(?:[\d' ’.\-]*\d)?(?![\w])")



NUMBER_TOKEN_RE = re.compile(
    r"(?<![\w.,'’])[-+]?(?:\d{1,3}(?:['’]\d{3})+|\d+)(?:[.,]\d{1,2})?(?![\w])(?![.,]\d)"
)
YEAR_BEFORE_RE = re.compile(
    r"(?:\b(?:in|im|für|fuer|for|year|jahr|steuerjahr|tax year|seit|since|bis|until|ab|from|von|per|stand|fy|q[1-4]|"
    r"jan\w*|feb\w*|mär\w*|mar\w*|apr\w*|mai|may|jun\w*|jul\w*|aug\w*|sep\w*|okt\w*|oct\w*|nov\w*|dez\w*|dec\w*)\.?\s*)$",
    re.I,
)
YEAR_AFTER_RE = re.compile(r"^\s*(?:jahr|year|steuer|tax)", re.I)


def to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    s = str(value).strip().replace("’", "'").replace("'", "").replace(" ", "")
    s = re.sub(r"^CHF", "", s, flags=re.I)
    s = re.sub(r",(\d{1,2})$", r".\1", s)
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def canonical_amount(value: Any) -> str | None:
    d = to_decimal(value)
    if d is None:
        return None
    return f"{abs(d).quantize(Decimal('0.01')):.2f}"


def known_amounts(profile: ProfileValues) -> set[str]:
    return {c for a in profile.amounts if (c := canonical_amount(a))}


def _is_year_context(text: str, start: int, end: int) -> bool:
    return bool(YEAR_BEFORE_RE.search(text[max(0, start - 20) : start]) or YEAR_AFTER_RE.search(text[end : end + 12]))


def check_known_amounts(text: str, known: set[str]) -> list[str]:
    """Tokens of the query that equal an amount of the customer. Bare 1-2 digit integers and percentages are ignored."""
    hits = []
    for m in NUMBER_TOKEN_RE.finditer(text):
        raw = m.group(0)
        if text[m.end() : m.end() + 2].lstrip().startswith("%"):
            continue
        digits = re.sub(r"\D", "", re.split(r"[.,]", raw.lstrip("+-"))[0])
        has_decimals = bool(re.search(r"[.,]\d{1,2}$", raw))
        if not has_decimals and len(digits) < 3:
            continue
        canon = canonical_amount(raw)
        if canon not in known:
            continue
        if not has_decimals and 1900 <= int(digits) <= 2100 and _is_year_context(text, m.start(), m.end()):
            continue
        hits.append(raw)
    return hits


def _digits(s: str) -> int:
    return sum(c.isdigit() for c in s)


def check_query(
    query: str, customer_profile_values: Any = (), allow_public_merchants: bool = True
) -> FirewallResult:
    profile = ProfileValues.coerce(customer_profile_values)
    reasons: list[Reason] = []
    text = query or ""
    low = text.lower()

    def add(kind: Kind, frag: str) -> None:
        r = Reason(kind=kind, hint=_mask(frag))
        if r not in reasons:
            reasons.append(r)

    # profile values first: they are the strongest signal
    for kind, values in (
        ("name", profile.names),
        ("counterparty", profile.counterparties),
        ("profile_value", profile.other),
    ):
        rx = _phrase_regex(values)
        if rx:
            for m in rx.finditer(text):
                add(kind, m.group(0))  # type: ignore[arg-type]
            if rx.search(_plain(low)) and not any(r.kind == kind for r in reasons):
                m = rx.search(_plain(low))
                add(kind, m.group(0))  # type: ignore[arg-type,union-attr]
    for kind, values in (
        ("iban", profile.ibans),
        ("account_number", profile.numbers),
        ("email", profile.emails),
        ("phone", profile.phones),
        ("address", profile.addresses),
        ("birth_date", profile.birth_dates),
    ):
        for v in values:
            norm_v = re.sub(r"\s+", "", v.lower())
            if norm_v and norm_v in re.sub(r"\s+", "", low):
                add(kind, v)  # type: ignore[arg-type]
    for raw in check_known_amounts(text, known_amounts(profile)):
        add("amount", raw)

    for rx, kind in ((IBAN_RE, "iban"), (IBAN_PARTIAL_RE, "iban"), (EMAIL_RE, "email")):
        for m in rx.finditer(text):
            frag = m.group(0)
            if kind == "iban" and not re.search(r"\d", frag):
                continue
            add(kind, frag)  # type: ignore[arg-type]
    for m in PHONE_RE.finditer(text):
        add("phone", m.group(0))
    for m in STREET_RE.finditer(text):
        add("address", m.group(0))
    for m in ZIP_CITY_RE.finditer(text):
        add("address", m.group(0))
    for m in DATE_FULL_RE.finditer(text):
        yr = re.search(r"(\d{4})$", m.group(0)) or re.search(r"^(\d{4})", m.group(0))
        short = re.search(r"\.(\d{2})$", m.group(0))
        year = (
            int(yr.group(1))
            if yr
            else (
                1900 + int(short.group(1))
                if short and int(short.group(1)) > 30
                else None
            )
        )
        if year is not None and 1930 <= year <= 2012:
            add("birth_date", m.group(0))
    for m in AMOUNT_RE.finditer(text):
        add("amount", m.group(0))
    for m in DECIMAL_AMOUNT_RE.finditer(text):
        add("amount", m.group(0))
    stripped = text
    for m in (
        list(DATE_FULL_RE.finditer(text))
        + list(IBAN_RE.finditer(text))
        + list(PHONE_RE.finditer(text))
    ):
        stripped = stripped.replace(m.group(0), " ")
    for m in REF_RE.finditer(stripped):
        frag = m.group(0)
        if _digits(frag) >= 4 and not re.fullmatch(r"(?:19|20)\d{2}", frag):
            add("reference_number", frag)
    for m in LONG_NUMBER_RE.finditer(stripped):
        if _digits(m.group(0)) >= 5:
            add("long_number", m.group(0))
    return FirewallResult(allowed=not reasons, reasons=reasons)
