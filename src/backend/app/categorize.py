
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from . import visitor
from .docpipeline import LLMClient

CATEGORIES: tuple[str, ...] = (
    "groceries",
    "restaurants_going_out",
    "online_shopping",
    "transport",
    "housing_rent",
    "utilities_telecom",
    "insurance_health",
    "subscriptions_media",
    "travel",
    "health_pharmacy",
    "childcare_education",
    "taxes",
    "savings_transfers",
    "loan_interest_amortisation",
    "income_salary",
    "income_other",
    "cash",
    "fees",
    "other",
)

Reason = Literal["rule", "keyword", "llm", "unresolved"]


class Categorization(BaseModel):
    category: str
    reason: Reason
    matched: str = ""

    @property
    def deterministic(self) -> bool:
        return self.reason in ("rule", "keyword")


def _kw(*words: str) -> re.Pattern:
    return re.compile("|".join(words), re.I)


# Ordered: the first matching entry wins, so specific entries come before general ones.
# They are matched against "counterparty | booking text".
KEYWORD_RULES: list[tuple[str, re.Pattern]] = [
    (
        "online_shopping",
        _kw(r"klarna.*(zalando|about you|asos|h&m)", r"(zalando|about you).*klarna"),
    ),
    (
        "restaurants_going_out",
        _kw(r"uber[ *]*eats", r"\bmensa\b", r"sv restaurant", r"migros take away"),
    ),
    (
        "insurance_health",
        _kw(
            r"krankenversicherung",
            r"krankenkasse",
            r"\bkpt\b",
            r"helsana",
            r"assura",
            r"\bcss\b",
            r"sanitas",
            r"swica",
            r"mobiliar",
            r"\baxa\b",
            r"gebäudeversicherung",
            r"kautionplus",
            r"versicherung",
            r"haftpflicht",
            r"prämie",
        ),
    ),
    (
        "loan_interest_amortisation",
        _kw(
            r"klarna",
            r"ratenwerk",
            r"leasing",
            r"darlehen",
            r"hypothek",
            r"kredit(?!karte)",
            r"amortisation",
        ),
    ),
    (
        "housing_rent",
        _kw(
            r"\bmiete\b",
            r"liegenschaftsverwaltung",
            r"wohnbau",
            r"immobilien",
            r"nebenkosten",
        ),
    ),
    (
        "taxes",
        _kw(
            r"steueramt",
            r"steuerverwaltung",
            r"steuern",
            r"bundessteuer",
            r"steuerberatung",
        ),
    ),
    (
        "utilities_telecom",
        _kw(
            r"swisscom",
            r"sunrise",
            r"salt mobile",
            r"wingo",
            r"lebara",
            r"upc\b",
            r"\bekz\b",
            r"elektrizit",
            r"stadtwerk",
            r"energie wasser",
            r"serafe",
            r"werke und gebühren",
            r"strom",
            r"wasser/abwasser",
            r"internet",
            r"abo mobile",
        ),
    ),
    (
        "travel",
        _kw(
            r"booking\.com",
            r"airbnb",
            r"hotel",
            r"hostel",
            r"camping",
            r"rooms ",
            r"ferienwohnung",
            r"reka",
            r"ostello",
            r"moby lines",
            r"blue star ferries",
            r"interrail",
            r"trenitalia",
            r"tgv",
            r"easyjet",
            r"swiss\b",
            r"klm",
            r"vueling",
            r"tap air",
            r"nightjet",
            r"edelweiss",
            r"hertz",
            r"alamo",
            r"auto europe",
            r"masseria",
            r"skischule",
            r"bergbahnen",
            r"skipass",
            r"lenzerheide",
            r"ratp",
            r"tmb barcelona",
            r"mvg m",
            r"transport for london",
            r"carris",
            r"motel one",
            r"lodge",
            r"bergoase",
            r"national park",
            r"museum|musée|rijks|tate modern|sagrada|knossos|castello",
        ),
    ),
    (
        "transport",
        _kw(
            r"\bsbb\b",
            r"\bzvv\b",
            r"libero",
            r"tarifverbund",
            r"parkingpay",
            r"parkhaus",
            r"mobility",
            r"socar",
            r"\bavia\b",
            r"migrol(?!ino)",
            r"\bshell\b",
            r"chevron",
            r"\beko\b",
            r"\beni\b",
            r"\baral\b",
            r"\bq8\b",
            r"totalenergies",
            r"tesla supercharger",
            r"swisscharge",
            r"ionity",
            r"tankstelle",
            r"strassenverkehrsamt",
            r"garage",
            r"\buber\b(?! eats)",
            r"taxi",
            r"velo",
            r"easyride",
            r"halbtax",
            r"auto-leasing",
        ),
    ),
    (
        "subscriptions_media",
        _kw(
            r"netflix",
            r"spotify",
            r"disney\+?",
            r"\bnzz\b",
            r"tages-?anzeiger",
            r"tamedia",
            r"icloud",
            r"chatgpt",
            r"dropbox",
            r"youtube",
            r"strava",
            r"fitnesspark",
            r"activ fitness",
            r"kletterhalle",
            r"mitgliedschaft",
            r"abo\b",
        ),
    ),
    (
        "health_pharmacy",
        _kw(
            r"apotheke",
            r"amavita",
            r"dropa",
            r"drogerie",
            r"pharmacy",
            r"dr\. med",
            r"\bpraxis\b",
            r"zahnarzt",
            r"kieferorthop",
            r"physiotherap",
            r"dermatolog",
            r"kinderarzt",
            r"arztpraxis",
            r"fielmann",
            r"optik",
            r"spital",
            r"klinik",
        ),
    ),
    (
        "childcare_education",
        _kw(
            r"\bkita\b",
            r"betreuung",
            r"schwimmschule",
            r"musikschule",
            r"kinderturnen",
            r"\bschule\b",
            r"universität",
            r"sprachschule",
            r"junioren",
            r"hort\b",
            r"ferienkurse",
            r"kindergarten",
        ),
    ),
    (
        "restaurants_going_out",
        _kw(
            r"restaurant",
            r"ristorante",
            r"trattoria",
            r"pizzeria",
            r"osteria",
            r"taverna",
            r"gelateria",
            r"eiscaf",
            r"\bbar\b",
            r"\bcaf[eé]\b",
            r"kafi",
            r"kapitel",
            r"bistrot",
            r"take away",
            r"foodtruck",
            r"smood",
            r"uber eats",
            r"mcdonald",
            r"burger",
            r"holy cow",
            r"hiltl",
            r"tibits",
            r"nooch",
            r"kaufleuten",
            r"mensa",
            r"\bmensa\b",
            r"sv restaurant",
            r"dussmann",
            r"kantine",
            r"starbucks",
            r"shake shack",
            r"in-n-out",
            r"pret a manger",
            r"too good to go",
            r"selecta",
            r"ticketcorner",
            r"kino",
            r"cinemas",
            r"gurtenfestival",
            r"theatre",
            r"frau gerolds",
            r"gasthof",
            r"bierhalle",
            r"rosso",
            r"clouds",
            r"takumi",
            r"dishoom",
            r"keller",
            r"glacier",
            r"cr[eê]perie",
            r"strandbad",
            r"zoo zürich",
            r"alpamare",
            r"europa-park",
            r"rössli",
            r"the bird",
            r"time out market",
            r"boqueria",
            r"sous le pont",
            r"seebeiz",
            r"hofbräu",
            r"viktualienmarkt",
            r"kebap",
            r"naxos",
            r"pastéis",
            r"rooftop",
            r"lido bianco",
            r"elafonisi",
            r"bar ca",
            r"el xampanyet",
            r"taverna",
            r"chez vrony",
            r"findlerhof",
            r"bergrestaurant",
            r"crown & anchor",
            r"pathé|path.",
        ),
    ),
    (
        "groceries",
        _kw(
            r"migros(?! take)",
            r"\bcoop\b(?! restaurant)",
            r"coop\.fi",
            r"coop pronto",
            r"coop italia",
            r"denner",
            r"\blidl\b",
            r"\baldi\b",
            r"\bvolg\b",
            r"conad",
            r"migrolino",
            r"carrefour",
            r"super u",
            r"despar",
            r"edeka",
            r"rewe",
            r"intermarch",
            r"sklavenitis",
            r"\bpam\b",
            r"sigma",
            r"panificio",
            r"bakery",
            r"bäckerei",
            r"boulangerie",
            r"\bkiosk\b",
            r"k kiosk",
            r"whole foods",
            r"tesco",
            r"albert heijn",
            r"vassilopoulos",
            r"pingo doce",
            r"e\.leclerc",
            r"supermarkt",
            r"lebensmittel",
            r"metzgerei",
            r"gemüse",
        ),
    ),
    (
        "other",
        _kw(
            r"h&m", r"\bc&a\b", r"globus", r"manor", r"dosenbach", r"\bobi\b", r"jumbo", r"micasa", r"loeb",
            r"hornbach", r"decathlon", r"jelmoli", r"uniqlo", r"target", r"brockenhaus", r"second hand",
            r"office world", r"zügelhilfe", r"elektro ", r"schreinerei", r"malerei", r"gartenbau", r"haustechnik",
            r"salon", r"kraut & kunst", r"glückskette", r"berghilfe", r"7-eleven", r"fotografie", r"hilton", r"marriott",
        ),
    ),
    (
        "online_shopping",
        _kw(
            r"galaxus",
            r"digitec",
            r"zalando",
            r"brack",
            r"amazon",
            r"microspot",
            r"interdiscount",
            r"aliexpress",
            r"\betsy\b",
            r"ricardo",
            r"vinted",
            r"temu",
            r"shein",
            r"about you",
            r"blacksocks",
            r"asos",
            r"apple store",
            r"ikea",
            r"orell f",
            r"media markt",
            r"\bfust\b",
            r"franz carl weber",
        ),
    ),
]

TYPE_RULES: dict[str, str] = {
    "salary": "income_salary",
    "atm": "cash",
    "fee": "fees",
    "loan_interest": "loan_interest_amortisation",
    "loan_amortisation": "loan_interest_amortisation",
    "securities_buy": "savings_transfers",
    "account_transfer": "savings_transfers",
    "dividend": "income_other",
    "interest": "income_other",
    "card_settlement": "other",
}

OWN_ACCOUNT = re.compile(
    r"sparkonto|vorsorgekonto|privatkonto|säule 3a|depot|notgroschen", re.I
)


def _canon(item: dict) -> dict:
    if "counterparty" not in item and "text" not in item and "type" not in item:
        return item
    out = dict(item)
    out.setdefault("counterparty_name", item.get("counterparty"))
    out.setdefault("booking_text", item.get("text"))
    out.setdefault("transaction_type", item.get("type"))
    return out


def _text(item: dict) -> str:
    name = item.get("counterparty_name") or item.get("merchant_name") or ""
    text = item.get("booking_text") or item.get("merchant_text") or ""
    ref = item.get("reference") or ""
    return f"{name} | {text} | {ref}"


def _amount(item: dict) -> float:
    if "amount" in item and item["amount"] is not None:
        return float(item["amount"])
    if "amount_chf" in item and item["amount_chf"] is not None:
        return -float(item["amount_chf"])
    return 0.0


def _key(item: dict) -> str:
    name = (
        (item.get("counterparty_name") or item.get("merchant_name") or "")
        .strip()
        .lower()
    )
    return re.sub(r"\s+", " ", name)


class Categorizer:

    def __init__(
        self, llm: LLMClient | None = None, cache_path: str | Path | None = None
    ):
        self.llm = llm
        self.cache_path = Path(cache_path) if cache_path else None
        self.rules: dict[str, list[tuple[str, re.Pattern, str]]] = {}
        self.cache: dict[str, str] = {}
        self.llm_calls = 0
        if self.cache_path and self.cache_path.exists():
            try:
                self.cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.cache = {}

    def add_rule(self, customer_id: str, pattern: str, category: str) -> None:
        """`pattern` is a case-insensitive substring of counterparty or text; prefix `re:` for a regex."""
        if category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r}")
        if not pattern.strip():
            raise ValueError("empty pattern")
        rx = (
            re.compile(pattern[3:], re.I)
            if pattern.startswith("re:")
            else re.compile(re.escape(pattern.strip()), re.I)
        )
        rules = self.rules.setdefault(visitor.scope(customer_id), [])
        rules[:] = [r for r in rules if r[0] != pattern]
        rules.insert(0, (pattern, rx, category))

    def remove_rule(self, customer_id: str, pattern: str) -> None:
        self.rules[visitor.scope(customer_id)] = [
            r for r in self.rules.get(visitor.scope(customer_id), []) if r[0] != pattern
        ]

    def rules_for(self, customer_id: str) -> list[dict]:
        return [
            {"pattern": p, "category": c} for p, _, c in self.rules.get(visitor.scope(customer_id), [])
        ]

    def categorize_deterministic(
        self, item: dict, customer_id: str = ""
    ) -> Categorization | None:
        item = _canon(item)
        text = _text(item)
        for pattern, rx, category in self.rules.get(visitor.scope(customer_id), []):
            if rx.search(text):
                return Categorization(category=category, reason="rule", matched=pattern)
        ttype = item.get("transaction_type") or ""
        amount = _amount(item)
        if ttype == "standing_order" and OWN_ACCOUNT.search(_key(item)):
            return Categorization(
                category="savings_transfers",
                reason="keyword",
                matched="standing order to own account",
            )
        if item.get("channel") == "fee":
            return Categorization(
                category="fees", reason="keyword", matched="card fee"
            )
        if ttype in TYPE_RULES and ttype != "card_settlement":
            return Categorization(
                category=TYPE_RULES[ttype], reason="keyword", matched=f"type:{ttype}"
            )
        if ttype == "card_settlement":
            return Categorization(
                category="other",
                reason="keyword",
                matched="type:card_settlement (see card transactions)",
            )
        if amount > 0 and ttype in (
            "incoming_transfer",
            "twint_p2p",
            "twint_merchant",
            "domestic",
            "international",
            "standing_order",
        ):
            return Categorization(
                category="income_other", reason="keyword", matched=f"credit:{ttype}"
            )
        if ttype == "twint_p2p":
            return Categorization(
                category="other", reason="keyword", matched="TWINT payment to a person"
            )
        for category, rx in KEYWORD_RULES:
            m = rx.search(text)
            if m:
                return Categorization(
                    category=category, reason="keyword", matched=m.group(0)
                )
        if ttype == "twint_p2p":
            return Categorization(
                category="other", reason="keyword", matched="TWINT payment to a person"
            )
        return None

    async def categorize_all(
        self, items: list[dict], customer_id: str = ""
    ) -> list[Categorization]:
        items = [_canon(i) for i in items]
        results: list[Categorization | None] = [
            self.categorize_deterministic(i, customer_id) for i in items
        ]
        pending: dict[str, dict] = {}
        for item, res in zip(items, results):
            if res is None:
                pending.setdefault(_key(item) or _text(item).lower(), item)
        todo = {k: v for k, v in pending.items() if k not in self.cache}
        if todo and self.llm is not None:
            await self._ask_llm(todo)
        out: list[Categorization] = []
        for item, res in zip(items, results):
            if res is None:
                k = _key(item) or _text(item).lower()
                cat = self.cache.get(k)
                res = (
                    Categorization(category=cat, reason="llm", matched=k)
                    if cat in CATEGORIES
                    else Categorization(
                        category="other", reason="unresolved", matched=k
                    )
                )
            out.append(res)
        return out

    async def _ask_llm(self, todo: dict[str, dict]) -> None:
        keys = list(todo)
        for start in range(0, len(keys), 40):
            batch = keys[start : start + 40]
            payload = [
                {
                    "id": i,
                    "counterparty": todo[k].get("counterparty_name")
                    or todo[k].get("merchant_name"),
                    "text": (
                        todo[k].get("booking_text")
                        or todo[k].get("merchant_text")
                        or ""
                    )[:80],
                    "type": todo[k].get("transaction_type") or todo[k].get("channel"),
                }
                for i, k in enumerate(batch)
            ]
            self.llm_calls += 1
            answer = await self.llm.complete_json(  # type: ignore[union-attr]
                "You assign bank transactions of a Swiss retail customer to exactly one category from: "
                + ", ".join(CATEGORIES)
                + '. Reply with JSON only: {"<id>": "<category>"}. Use "other" if unsure.',
                json.dumps(payload, ensure_ascii=False),
            )
            if not isinstance(answer, dict):
                continue
            for i, k in enumerate(batch):
                cat = answer.get(str(i))
                if cat in CATEGORIES:
                    self.cache[k] = cat
        self._save()

    def _save(self) -> None:
        if self.cache_path:
            try:
                self.cache_path.write_text(
                    json.dumps(self.cache, ensure_ascii=False, indent=1),
                    encoding="utf-8",
                )
            except OSError:
                pass


_default = Categorizer()


def add_rule(customer_id: str, pattern: str, category: str) -> None:
    _default.add_rule(customer_id, pattern, category)


def categorize(item: dict, customer_id: str = "") -> Categorization | None:
    return _default.categorize_deterministic(item, customer_id)


def coverage(
    items: list[dict], customer_id: str = "", categorizer: Categorizer | None = None
) -> dict[str, Any]:
    c = categorizer or Categorizer()
    placed = 0
    missed: dict[str, int] = {}
    by_cat: dict[str, int] = {}
    for item in items:
        item = _canon(item)
        res = c.categorize_deterministic(item, customer_id)
        if res:
            placed += 1
            by_cat[res.category] = by_cat.get(res.category, 0) + 1
        else:
            missed[_key(item)] = missed.get(_key(item), 0) + 1
    total = len(items)
    return {
        "total": total,
        "without_llm": placed,
        "share": round(placed / total, 4) if total else 1.0,
        "by_category": by_cat,
        "missed": dict(sorted(missed.items(), key=lambda kv: -kv[1])),
    }


CATEGORY_WORDS: tuple[tuple[str, re.Pattern], ...] = (
    ("restaurants_going_out", _kw(r"restaurants?", r"dining", r"eating out", r"going out", r"caf[eé]s?", r"bars?\b", r"gastro\w*", r"ausgehen", r"essen gehen")),
    ("groceries", _kw(r"groceries", r"grocery", r"supermarkets?", r"lebensmittel", r"einkauf")),
    ("online_shopping", _kw(r"online[- ]?shop\w*", r"online purchases?")),
    ("transport", _kw(r"transport\w*", r"public transit", r"commut\w+", r"fuel", r"petrol", r"verkehr", r"\bov\b")),
    ("subscriptions_media", _kw(r"subscriptions?", r"streaming", r"\babos?\b")),
    ("travel", _kw(r"travel", r"holidays?", r"reisen", r"ferien")),
    ("health_pharmacy", _kw(r"pharmac\w*", r"drugstore", r"apotheke")),
    ("insurance_health", _kw(r"insurance", r"versicherung\w*")),
    ("utilities_telecom", _kw(r"utilities", r"telecom", r"phone bill", r"internet", r"strom", r"nebenkosten")),
    ("childcare_education", _kw(r"childcare", r"daycare", r"kita", r"education", r"school")),
    ("housing_rent", _kw(r"\brent\b", r"miete")),
    ("cash", _kw(r"cash withdrawals?", r"atm", r"bargeld")),
)


def match_category(text: str) -> str | None:
    for cat, rx in CATEGORY_WORDS:
        if rx.search(text or ""):
            return cat
    return None


SOURCE_LABELS = {"rule": "your rule", "keyword": "bank rule", "llm": "filed by Trustli"}


SOURCE_LABELS_DE = {"rule": "Ihre Regel", "keyword": "Bankregel", "llm": "von Trustli abgelegt"}


def source_note(reasons, lang: str = "en") -> str:
    have = set(reasons)
    labels = SOURCE_LABELS_DE if lang == "de" else SOURCE_LABELS
    parts = [labels[r] for r in ("rule", "keyword", "llm") if r in have]
    return (" und " if lang == "de" else " and ").join(parts) if len(parts) < 3 else ", ".join(parts)


def file_rows(rows: list[dict], customer_id: str = "") -> dict:
    groups: dict[str, list[dict]] = {}
    reasons: dict[str, set] = {}
    unfiled: list[dict] = []
    for r in rows:
        res = categorize(r, customer_id)
        cat = res.category if res else "other"
        groups.setdefault(cat, []).append(r)
        if res:
            reasons.setdefault(cat, set()).add(res.reason)
        if cat == "other":
            unfiled.append(r)
    return {"groups": groups, "reasons": reasons, "unfiled": unfiled}


CATEGORY_LABELS = {
    "groceries": "Groceries",
    "restaurants_going_out": "Restaurants and going out",
    "online_shopping": "Online shopping",
    "transport": "Transport",
    "housing_rent": "Rent",
    "utilities_telecom": "Utilities and telecom",
    "insurance_health": "Health insurance",
    "subscriptions_media": "Subscriptions and media",
    "travel": "Travel",
    "health_pharmacy": "Pharmacy and health",
    "childcare_education": "Childcare and education",
    "taxes": "Taxes",
    "savings_transfers": "Savings transfers",
    "loan_interest_amortisation": "Loan interest and repayment",
    "income_salary": "Salary",
    "income_other": "Other income",
    "cash": "Cash",
    "fees": "Fees",
    "other": "Other",
}


def category_label(category: str) -> str:
    return CATEGORY_LABELS.get(category) or category.replace("_", " ").capitalize()
