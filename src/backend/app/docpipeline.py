"""Document pipeline: classify an uploaded document, extract evidenced fields, match it to the account.

Everything is deterministic first (keywords, regex for Swiss formats). The LLM only fills gaps, and
every value it returns must quote text that really occurs in the OCR text, otherwise it is flagged.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, PrivateAttr, SerializeAsAny, create_model

from . import egress, settings

DocType = Literal[
    "payslip",
    "rental_contract",
    "insurance_policy",
    "pension_certificate",
    "payment_reminder",
    "instalment_contract",
    "mortgage_contract",
    "renewal_offer",
    "interest_statement",
    "travel_offer",
    "invoice",
    "rent_change",
    "other",
]
DOC_TYPES: tuple[str, ...] = DocType.__args__  # type: ignore[attr-defined]




class LLMClient(Protocol):
    async def complete_json(
        self, system: str, user: str, image: bytes | None = None
    ) -> Any: ...


class ApertusClient:

    async def complete_json(
        self, system: str, user: str, image: bytes | None = None
    ) -> Any:
        content: Any = user
        if image:
            b64 = base64.b64encode(image).decode()
            content = [
                {"type": "text", "text": user},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                },
            ]
        payload = {
            "model": settings.llm_model(),
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
        }
        try:
            resp = await egress.request(
                "POST",
                f"{settings.llm_url()}/chat/completions",
                timeout=120,
                json=payload,
                headers={"Authorization": f"Bearer {settings.llm_key()}"},
            )
            if resp.status_code >= 400:
                return None
            return parse_json_loose(resp.json()["choices"][0]["message"]["content"])
        except Exception:
            return None


def default_llm() -> LLMClient | None:
    return ApertusClient() if settings.llm_key() else None


def parse_json_loose(text: str) -> Any:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
    return None



AMT = r"(?:CHF )?[+\-−]?(?:\d{1,3}(?:'\d{3})+|\d{1,3}(?: \d{3})+(?=[.,]\d{2}(?!\d))|\d+)(?:[.,]\d{1,2})?(?![\d])(?!\.\d)"
MONTHS = (
    "Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember"
).split("|")
DATE = r"(?:\d{1,2}\.\d{1,2}\.\d{4}|\d{1,2}\. ?(?:" + "|".join(MONTHS) + r") \d{4})"
IBAN = r"CH\d{2}(?: ?[0-9A-Z]{4}){4} ?[0-9A-Z]"


def normalize(text: str) -> tuple[str, str]:
    t = text.replace("’", "'").replace("‘", "'").replace(" ", " ").replace("|", " ")
    t = t.replace("**", "").replace("__", "")
    lines = []
    for line in t.splitlines():
        line = re.sub(r"^\s*#+\s*", "", line)
        line = re.sub(r"\s+", " ", line).strip()
        line = re.sub(r"\b(\d{1,2}) \.(\d{1,2})\.(\d{4})\b", r"\1.\2.\3", line)
        if line and not re.fullmatch(r"[-:\s]+", line):
            lines.append(line)
    nl = "\n".join(lines)
    return nl, " ".join(lines)


def parse_amount(raw: str) -> Decimal:
    clean = raw.replace("CHF", "").replace("'", "").replace(" ", "").replace("−", "-").replace("+", "").strip()
    return Decimal(re.sub(r",(\d{1,2})$", r".\1", clean))


def parse_date(raw: str) -> date | None:
    raw = raw.strip()
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", raw)
    if m:
        d, mo, y = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})\. ?([A-Za-zä]+) (\d{4})", raw)
        if not m or m.group(2) not in MONTHS:
            return None
        d, mo, y = int(m.group(1)), MONTHS.index(m.group(2)) + 1, int(m.group(3))
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _value(kind: str, raw: str) -> Any:
    raw = raw.strip()
    if kind == "amt":
        return parse_amount(raw)
    if kind == "amt_abs":
        return abs(parse_amount(raw))
    if kind == "pct":
        return Decimal(raw)
    if kind == "int":
        return int(raw)
    if kind == "date":
        return parse_date(raw)
    return raw




class Ev(BaseModel):

    value: Decimal | date | int | str
    evidence: str
    raw: str = ""
    verified: bool = False
    source: Literal["regex", "llm"] = "regex"


class Row(BaseModel):
    cells: dict[str, Ev]


class DocFields(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Classification(BaseModel):
    doc_type: DocType
    confidence: float
    method: Literal["keywords", "llm", "keywords+llm", "none"] = "keywords"
    scores: dict[str, int] = {}


def verify_value(value: Any, evidence: str, flat: str) -> bool:
    """A value counts as verified only if its quote occurs in the text and contains the value."""
    if not evidence or evidence not in flat:
        return False
    if isinstance(value, bool):
        return False
    if isinstance(value, Decimal):
        for tok in re.findall(AMT, evidence):
            try:
                if abs(parse_amount(tok)) == abs(value):
                    return True
            except InvalidOperation:
                continue
        return False
    if isinstance(value, date):
        return any(parse_date(m) == value for m in re.findall(DATE, evidence))
    if isinstance(value, int):
        return str(value) in re.findall(r"\d+", evidence)
    return str(value).strip().lower() in evidence.lower()



KEYWORDS: dict[str, list[tuple[str, int]]] = {
    "payslip": [
        (r"lohnabrechnung", 6),
        (r"abrechnungsperiode", 3),
        (r"nettolohn", 3),
        (r"bruttolohn", 3),
        (r"ahv/iv/eo", 2),
        (r"auszahlungsdatum", 2),
    ],
    "rental_contract": [
        (r"mietvertrag", 6),
        (r"mietzins", 3),
        (r"vermieter", 2),
        (r"mieterin|mieter\b", 2),
        (r"mietbeginn", 2),
    ],
    "payment_reminder": [
        (r"\d\. mahnung|zahlungserinnerung|mahnung", 6),
        (r"mahngebühr", 3),
        (r"zahlteil", 2),
        (r"inkasso", 2),
    ],
    "instalment_contract": [
        (r"ratenvertrag|teilzahlungsvertrag|konsumkreditvertrag", 6),
        (r"monatsrate", 3),
        (r"nettokreditbetrag", 3),
        (r"effektiver jahreszins", 2),
        (r"kreditnehmerin|kreditgeberin", 1),
    ],
    "mortgage_contract": [
        (r"hypothekar-?rahmenvertrag|hypothekarvertrag", 5),
        (r"belehnungswert", 2),
        (r"tragbarkeit", 2),
        (r"register-schuldbrief", 2),
        (r"kreditnehmer", 1),
    ],
    "renewal_offer": [
        (r"verlängerungsofferte", 6),
        (r"ihre optionen", 3),
        (r"keine weisung", 3),
        (r"konditionen ab", 3),
        (r"anschlussfinanzierung", 2),
    ],
    "interest_statement": [
        (r"zins- und saldobestätigung|zinsausweis", 7),
        (r"schuldzinsen", 3),
        (r"steuererklärung", 1),
        (r"belastete zinsen", 3),
    ],
    "pension_certificate": [
        (r"vorsorgeausweis", 4),
        (r"altersguthaben", 3),
        (r"koordinationsabzug", 3),
        (r"umwandlungssatz|pensionierung", 2),
    ],
    "insurance_policy": [
        (r"versicherungspolice|police\b", 6),
        (r"prämie", 2),
        (r"franchise", 2),
        (r"grundversicherung", 2),
        (r"versichertennummer", 1),
    ],
    "travel_offer": [
        (r"reiseofferte|reiseverlauf", 6),
        (r"offerte [a-z]{2,4}-\d{4}", 3),
        (r"preisübersicht", 2),
        (r"abflug|rückflug", 2),
        (r"annullationskosten", 1),
    ],
    "invoice": [
        (r"\brechnung\b", 4),
        (r"rechnungsbetrag", 3),
        (r"zahlteil", 2),
        (r"zahlbar durch|bezahlen sie den betrag|zahlbar bis", 2),
        (r"mahnung|mahngebühr", -10),
    ],
    "rent_change": [
        (r"mietzinsanpassung|mietzinserhöhung|mietzinssenkung|mietzinsherabsetzung|anpassung des mietzinses", 7),
        (r"referenzzinssatz", 3),
        (r"\bsinkt\b|gesunken|\bsteigt\b|gestiegen|senkung|erhöhung", 2),
        (r"vmwg|art\. 269\w*|art\. 270\w*|mieterkonto", 3),
        (r"neu ab", 2),
        (r"\bbisher\b", 1),
    ],
}
# A hit is counted at most this many times so that a long text cannot drown the title words.
MAX_HITS = 2


def keyword_scores(text: str) -> dict[str, int]:
    _, flat = normalize(text)
    low = flat.lower()
    scores: dict[str, int] = {}
    for dtype, rules in KEYWORDS.items():
        total = 0
        for pat, weight in rules:
            hits = len(re.findall(pat, low))
            total += weight * min(hits, MAX_HITS)
        scores[dtype] = max(total, 0)
    return scores


def classify_text(text: str) -> Classification:
    scores = keyword_scores(text)
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top_type, top = ranked[0]
    second = ranked[1][1]
    if top < 6:
        return Classification(
            doc_type="other",
            confidence=0.4,
            method="none",
            scores=scores,
        )
    ratio = (top - second) / top
    mass = min(1.0, top / 14)
    conf = round(0.6 * ratio + 0.4 * mass, 2)
    return Classification(
        doc_type=top_type, confidence=conf, method="keywords", scores=scores
    )  # type: ignore[arg-type]


CLASSIFY_SYSTEM = (
    "You classify Swiss bank-customer documents. Reply with JSON only: "
    '{"doc_type": "<one of: ' + ", ".join(DOC_TYPES) + '>"}.'
)
LLM_ACCEPT_AT = 0.75


async def classify(
    text: str, image: bytes | None = None, llm: LLMClient | None = None
) -> Classification:
    det = (
        classify_text(text)
        if text and text.strip()
        else Classification(doc_type="other", confidence=0.0, method="none")
    )
    if det.confidence >= LLM_ACCEPT_AT or llm is None:
        return det
    answer = await llm.complete_json(
        CLASSIFY_SYSTEM, text[:6000] or "(see image)", image
    )
    guess = answer.get("doc_type") if isinstance(answer, dict) else None
    if guess not in DOC_TYPES:
        return det
    if guess == det.doc_type:
        return det.model_copy(
            update={"confidence": max(det.confidence, 0.8), "method": "keywords+llm"}
        )
    top_two = [
        k for k, _ in sorted(det.scores.items(), key=lambda kv: kv[1], reverse=True)[:2]
    ]
    if not text.strip() or guess in top_two or det.doc_type == "other":
        return det.model_copy(
            update={"doc_type": guess, "confidence": 0.6, "method": "llm"}
        )
    return det




def P(s: str) -> str:
    return s.replace("@AMT@", AMT).replace("@DATE@", DATE).replace("@IBAN@", IBAN)


# (field, kind, pattern, group, uses_lines)
Spec = tuple[str, str, str, str, bool]


def F(
    field: str, kind: str, pattern: str, group: str = "v", lines: bool = False
) -> Spec:
    return (field, kind, P(pattern), group, lines)


# (row_name, pattern, {cell: (group, kind)})
RowSpec = tuple[str, str, dict[str, tuple[str, str]]]

TRANCHE = r"\d{4}-\d{4}\.\d{2}"

SPECS: dict[str, list[Spec]] = {
    "payslip": [
        F("employer", "str", r"^(?P<v>[^\n·]{3,60}?) · Lohnabrechnung", lines=True),
        F(
            "period_from",
            "date",
            r"Abrechnungsperiode (?P<v>@DATE@) [–-] (?P<b>@DATE@)",
        ),
        F("period_to", "date", r"Abrechnungsperiode (?P<a>@DATE@) [–-] (?P<v>@DATE@)"),
        F("payout_date", "date", r"Auszahlungsdatum (?P<v>@DATE@)"),
        F("gross", "amt", r"Bruttolohn (?P<v>@AMT@)"),
        F("total_deductions", "amt_abs", r"Total Abzüge (?P<v>@AMT@)"),
        F("net", "amt", r"Nettolohn (?P<v>@AMT@)"),
        F("child_allowance", "amt", r"Kinderzulage[^\d]{0,60}? (?P<v>@AMT@)"),
        F("payout", "amt", r"Auszahlung (?P<v>@AMT@)"),
        F(
            "pension_employee",
            "amt_abs",
            r"Pensionskasse \(BVG\), Beitrag Arbeitnehmer (?P<v>@AMT@)",
        ),
        F("iban", "str", r"IBAN (?P<v>@IBAN@)"),
    ],
    "rental_contract": [
        F("contract_number", "str", r"Vertrag Nr\. (?P<v>MV-[\w-]+)"),
        F("landlord", "str", r"vertreten durch (?P<v>[^,]+?(?:AG|GmbH))"),
        F("address", "str", r"Adresse (?P<v>.{5,60}?) Objekt"),
        F("start_date", "date", r"Mietbeginn: (?P<v>@DATE@)"),
        F("rent_net", "amt", r"Nettomietzins (?P<v>@AMT@)"),
        F("utilities", "amt", r"Akontozahlung Nebenkosten \([^)]*\) (?P<v>@AMT@)"),
        F("rent_gross", "amt", r"Total Bruttomietzins (?P<v>@AMT@)"),
        F("notice_months", "int", r"Kündigungsfrist von (?P<v>\d+) Monaten"),
        F("first_termination", "date", r"erstmals auf den (?P<v>@DATE@)"),
        F(
            "deposit_amount",
            "amt",
            r"Sicherheitsleistung beträgt \d+ Nettomonatsmieten \(CHF (?P<v>@AMT@)\)",
        ),
        F("deposit_insurer", "str", r"\((?P<v>[A-Za-zÄÖÜäöü ]+? AG), Police Nr"),
        F("deposit_premium", "amt", r"Jahresprämie CHF (?P<v>@AMT@)"),
    ],
    "insurance_policy": [
        F("insurer", "str", r"^(?P<v>[^\n·]{3,60}?) · Police", lines=True),
        F("policy_number", "str", r"Versichertennummer (?P<v>\d[\d.]+\d)"),
        F("valid_from", "date", r"Gültig ab (?P<v>@DATE@)"),
        F("premium_current", "amt", r"Total Monatsprämie (?P<v>@AMT@) (?P<b>@AMT@)"),
        F("premium_next", "amt", r"Total Monatsprämie (?P<a>@AMT@) (?P<v>@AMT@)"),
        F(
            "premium_increase",
            "amt",
            r"Gesamtprämie erhöht sich um CHF (?P<v>@AMT@) pro Monat",
        ),
        F("franchise", "amt", r"Franchise pro Kalenderjahr CHF (?P<v>@AMT@)"),
        F(
            "fitness_benefit",
            "str",
            r"Prävention und Fitness \([^)]*\) (?P<v>\d+ %, max\. CHF \d[\d']* pro Kalenderjahr)",
        ),
        F(
            "foreign_emergency",
            "str",
            r"Notfallbehandlung im Ausland \([^)]*\) (?P<v>\d+ %[^.]{0,60}?unbegrenzt)",
        ),
        F(
            "cancellation_cover",
            "str",
            r"Annullationskosten / Reiseabbruch (?P<v>nicht versichert)",
        ),
        F("notice_deadline", "date", r"Grundversicherung bis (?P<v>@DATE@) auf den"),
        F("next_premium_due", "date", r"Prämie für \w+ \d{4} von CHF @AMT@ [^.]{0,60}?fällig am (?P<v>@DATE@)"),
        F("no_action", "str", r"(?P<v>müssen Sie nichts (?:zu )?tun)"),
    ],
    "invoice": [
        F("creditor", "str", r"^(?P<v>[^\n·]{3,60}?) · Rechnung", lines=True),
        F(
            "creditor",
            "str",
            r"Konto / Zahlbar an @IBAN@ (?P<v>[^\n]{3,60}?) (?:Postfach|\S+(?:strasse|weg|gasse|platz)\b|\d{4} )",
        ),
        F("invoice_number", "str", r"Rechnung Nr\. (?P<v>[\w-]+)"),
        F("invoice_date", "date", r"^[A-ZÄÖÜ][\wäöü. -]{2,30}, (?P<v>@DATE@)$", lines=True),
        F("period_from", "date", r"(?P<v>@DATE@) ?[–—-] ?(?P<b>@DATE@)"),
        F("period_to", "date", r"(?P<a>@DATE@) ?[–—-] ?(?P<v>@DATE@)"),
        F("total_due", "amt", r"Total Rechnungsbetrag (?:CHF )?(?P<v>@AMT@)"),
        F("total_due", "amt", r"Betrag von CHF (?P<v>@AMT@) bis"),
        F(
            "pay_by",
            "date",
            r"(?:zahlbar|bezahlen|überweisen|begleichen)\b(?:[^.]|(?<=\d)\.(?=\d)){0,80}? bis (?:spätestens |zum )?(?P<v>@DATE@)",
        ),
        F("iban", "str", r"Konto / Zahlbar an (?P<v>@IBAN@)"),
        F("reference", "str", r"Referenz (?P<v>RF\d{2}(?: ?[0-9A-Z]{4})*(?: ?[0-9A-Z]{1,3})?|\d{2}(?: \d{5}){5})"),
        F(
            "reduction_deadline",
            "date",
            r"(?:Tarifreduktion|Ermässigung|Kostenbeitrag|Verbilligung)[^.]{0,160}? bis (?P<v>@DATE@)",
        ),
    ],
    "rent_change": [
        F("landlord", "str", r"^(?P<v>[^\n·]{3,60}?) · Mietzinsanpassung", lines=True),
        F("landlord", "str", r"IBAN @IBAN@, (?P<v>[^,]{3,60}?),"),
        F("effective_date", "date", r"Mietzins\w* (?:per|ab) (?P<v>@DATE@)"),
        F("effective_date", "date", r"neu ab (?P<v>@DATE@)"),
        F("rent_old", "amt", r"Total Bruttomietzins(?: pro Monat)? (?P<v>@AMT@) (?P<b>@AMT@)"),
        F("rent_new", "amt", r"Total Bruttomietzins(?: pro Monat)? (?P<a>@AMT@) (?P<v>@AMT@)"),
        F("net_old", "amt", r"Nettomietzins (?P<v>@AMT@) (?P<b>@AMT@)"),
        F("net_new", "amt", r"Nettomietzins (?P<a>@AMT@) (?P<v>@AMT@)"),
        F("rent_difference", "amt", r"um CHF (?P<v>@AMT@) pro Monat"),
        F(
            "ref_rate_old_pct",
            "pct",
            r"Referenzzinssatz(?:[^.]|(?<=\d)\.(?=\d)){0,40}? von (?P<v>\d+\.\d+) ?% auf (?P<b>\d+\.\d+) ?%",
        ),
        F(
            "ref_rate_new_pct",
            "pct",
            r"Referenzzinssatz(?:[^.]|(?<=\d)\.(?=\d)){0,40}? von (?P<a>\d+\.\d+) ?% auf (?P<v>\d+\.\d+) ?%",
        ),
        F("objection_deadline", "date", r"bis (?P<v>@DATE@) schriftlich"),
        F("standing_order_note", "str", r"(?P<v>passen Sie Ihren Dauerauftrag an)"),
        F("iban", "str", r"IBAN (?P<v>@IBAN@)"),
    ],
    "pension_certificate": [
        F("institution", "str", r"^(?P<v>[^\n·]{3,70}?) · Vorsorgeausweis", lines=True),
        F("member_number", "str", r"Versichertennummer (?P<v>\d[\d.]+\d)"),
        F(
            "annual_salary",
            "amt",
            r"Massgebender Jahreslohn(?: \([^)]*\))? (?P<v>@AMT@)",
        ),
        F(
            "insured_salary",
            "amt",
            r"Versicherter Lohn Sparen(?: und Risiko)? (?P<v>@AMT@)",
        ),
        F(
            "savings_balance_bvg",
            "amt",
            r"Aktuelles Altersguthaben @DATE@ (?P<v>@AMT@) (?P<b>@AMT@)",
        ),
        F(
            "savings_balance_total",
            "amt",
            r"Aktuelles Altersguthaben @DATE@ (?P<a>@AMT@) (?P<v>@AMT@)",
        ),
        F("retirement_date", "date", r"Ordentliches Pensionierungsdatum (?P<v>@DATE@)"),
        F("pension_at_65", "amt", r"\b65 @DATE@ @AMT@ (?P<v>@AMT@)"),
        F("spouse_pension", "amt", r"Ehegattenrente (?P<v>@AMT@)"),
        F("partner_pension", "amt", r"Lebenspartnerrente(?: ¹)? (?P<v>@AMT@)"),
        F(
            "employee_contribution_year",
            "amt",
            r"Beitrag jährlich @AMT@ @AMT@ (?P<v>@AMT@)",
        ),
        F("buy_in_max", "amt", r"Maximal möglicher Einkauf per @DATE@ ²? (?P<v>@AMT@)"),
    ],
    "payment_reminder": [
        F("creditor", "str", r"^(?P<v>[^\n·]{3,60}?) · \d\. Mahnung", lines=True),
        F("reminder_level", "int", r"(?P<v>\d)\. Mahnung"),
        F("invoice_number", "str", r"Rechnung Nr\. (?P<v>[\w-]+)"),
        F("invoice_date", "date", r"Rechnung Nr\. [\w-]+ vom (?P<v>@DATE@)"),
        F("invoice_due_date", "date", r"Rechnungsbetrag \(fällig am (?P<v>@DATE@)\)"),
        F(
            "invoice_amount",
            "amt",
            r"Rechnungsbetrag \(fällig am @DATE@\) (?P<v>@AMT@)",
        ),
        F("reminder_fee", "amt", r"Mahngebühr \d\. Mahnung (?P<v>@AMT@)"),
        F("total_due", "amt", r"Total zahlbar bis @DATE@ (?P<v>@AMT@)"),
        F("pay_by", "date", r"Total zahlbar bis (?P<v>@DATE@)"),
        F("iban", "str", r"Konto / Zahlbar an (?P<v>@IBAN@)"),
        F("qr_reference", "str", r"Referenz (?P<v>\d{2}(?: \d{5}){5})"),
        F("instalment_offer", "str", r"(?P<v>Ratenzahlung an \(z\. B\. [^)]*\))"),
    ],
    "instalment_contract": [
        F("contract_number", "str", r"Nr\. (?P<v>[A-Z]{2,5}-\d{4}-\d+)"),
        F("creditor", "str", r"Kreditgeberin (?P<v>[^,]+?(?:AG|GmbH))"),
        F("cash_price", "amt", r"Barzahlungspreis (?P<v>@AMT@)"),
        F("down_payment", "amt_abs", r"Anzahlung \([^)]*\) (?P<v>@AMT@)"),
        F("net_credit", "amt", r"Nettokreditbetrag (?P<v>@AMT@)"),
        F("instalments", "int", r"Anzahl Monatsraten (?P<v>\d+)"),
        F("monthly_rate", "amt", r"Monatsrate (?P<v>@AMT@)"),
        F("total_repayment", "amt", r"Gesamtbetrag der Raten (?P<v>@AMT@)"),
        F("total_interest", "amt", r"Gesamtkosten des Kredits \(Zinsen\) (?P<v>@AMT@)"),
        F("effective_rate_pct", "pct", r"Effektiver Jahreszins (?P<v>\d+\.\d+) %"),
        F("first_instalment", "date", r"erstmals am (?P<v>@DATE@)"),
        F("last_instalment", "date", r"letztmals am (?P<v>@DATE@)"),
        F("iban", "str", r"Konto IBAN (?P<v>@IBAN@)"),
        F("early_repayment", "str", r"Vorzeitige Rückzahlung: (?P<v>[^.]{10,200}\.)"),
        F("late_fee", "amt", r"Mahngebühr von CHF (?P<v>@AMT@)"),
    ],
    "mortgage_contract": [
        F("contract_number", "str", r"Vertrag Nr\. (?P<v>HY-[\d-]+)"),
        F("property_value", "amt", r"Kaufpreis / Belehnungswert CHF (?P<v>@AMT@)"),
        F("credit_limit", "amt", r"Kreditlimite CHF (?P<v>@AMT@)"),
        F("collateral", "amt", r"Register-Schuldbrief CHF (?P<v>@AMT@)"),
        F("total_amount", "amt", r"3\. Tranchen.*? Total (?P<v>@AMT@)"),
        F("amortisation_per_quarter", "amt", r"CHF (?P<v>@AMT@) pro Quartal"),
        F("amortisation_until", "date", r"spätestens bis (?P<v>@DATE@)"),
        F(
            "affordability_rate_pct",
            "int",
            r"kalkulatorischen Zinssatz von (?P<v>\d+) %",
        ),
    ],
    "renewal_offer": [
        F(
            "tranche",
            "str",
            r"Verlängerungsofferte Tranche (?P<v>@TR@)".replace("@TR@", TRANCHE),
        ),
        F("amount", "amt", r"Konditionen ab @DATE@ \(Betrag CHF (?P<v>@AMT@)\)"),
        F("new_term_start", "date", r"Konditionen ab (?P<v>@DATE@)"),
        F("maturity", "date", r"fällig am (?P<v>@DATE@)"),
        F("current_rate_pct", "pct", r"Heutiger Zins: (?P<v>\d+\.\d+) %"),
        F(
            "current_interest_year",
            "amt",
            r"Heutiger Zins: \d+\.\d+ % = CHF (?P<v>@AMT@) pro Jahr",
        ),
        F("response_deadline", "date", r"bis zum (?P<v>@DATE@) keine Rückmeldung"),
        F(
            "default_action",
            "str",
            r"(?P<v>überführen wir die Tranche per @DATE@ automatisch in eine SARON-Hypothek)",
        ),
    ],
    "interest_statement": [
        F("year", "int", r"Zins- und Saldobestätigung (?P<v>\d{4})"),
        F("contract_number", "str", r"Rahmenvertrag (?P<v>HY-[\d-]+)"),
        F(
            "balance_start",
            "amt",
            r"Total (?P<v>@AMT@) @AMT@ @AMT@ @AMT@ In der Steuererklärung",
        ),
        F(
            "balance_end",
            "amt",
            r"Total @AMT@ (?P<v>@AMT@) @AMT@ @AMT@ In der Steuererklärung",
        ),
        F(
            "total_interest",
            "amt",
            r"Total @AMT@ @AMT@ (?P<v>@AMT@) @AMT@ In der Steuererklärung",
        ),
        F(
            "total_amortisation",
            "amt",
            r"Total @AMT@ @AMT@ @AMT@ (?P<v>@AMT@) In der Steuererklärung",
        ),
        F("debit_iban", "str", r"Privatkonto IBAN (?P<v>@IBAN@)"),
    ],
    "travel_offer": [
        F("provider", "str", r"^(?P<v>[^\n·]{3,60}?) · Offerte", lines=True),
        F("offer_number", "str", r"Offerte (?P<v>[A-Z]{2,4}-\d{4}-\d+)"),
        F("total_price", "amt", r"Total Arrangement für \d+ Personen (?P<v>@AMT@)"),
        F("travellers", "int", r"Total Arrangement für (?P<v>\d+) Personen"),
        F("deposit", "amt", r"Anzahlung \d+ % \(CHF (?P<v>@AMT@)\)"),
        F("balance_due", "amt", r"Restzahlung \(CHF (?P<v>@AMT@)\)"),
        F(
            "balance_due_date",
            "date",
            r"Restzahlung \(CHF @AMT@\) bis spätestens (?P<v>@DATE@)",
        ),
        F(
            "cancellation_insurance",
            "amt",
            r"Reiseabbruchversicherung \([^)]*\) (?P<v>@AMT@)",
        ),
        F("offer_valid_until", "date", r"Gültigkeit dieser Offerte: bis (?P<v>@DATE@)"),
        F(
            "extra_costs_estimate",
            "amt",
            r"lokale Transporte für \d+ Personen \(ca\. CHF [\d']+ pro Person und Tag\) (?P<v>@AMT@)",
        ),
        F(
            "cancellation_terms",
            "str",
            r"Annullationskosten pro Person: (?P<v>[^.]{10,300})\.",
        ),
    ],
}

ROW_SPECS: dict[str, list[RowSpec]] = {
    "mortgage_contract": [
        (
            "tranches",
            P(
                rf"(?P<id>{TRANCHE}) (?P<product>Festhypothek \d+ Jahre|SARON-Hypothek(?: \([^)]*\))?) "
                r"(?P<amount>@AMT@) (?P<start>@DATE@) (?P<maturity>@DATE@) (?P<rate>SARON \+ \d+\.\d+ ?%|\d+\.\d+ ?%)"
            ),
            {
                "tranche": ("id", "str"),
                "product": ("product", "str"),
                "amount": ("amount", "amt"),
                "start": ("start", "date"),
                "maturity": ("maturity", "date"),
                "rate": ("rate", "str"),
            },
        )
    ],
    "renewal_offer": [
        (
            "options",
            P(
                r"(?P<name>Festhypothek \d+ Jahre|SARON-Hypothek \(Rahmen \d Jahre\)) "
                r"(?P<rate>SARON \+ \d+\.\d+ ?%|\d+\.\d+ ?%) (?P<interest>@AMT@) (?P<diff>@AMT@) "
                r"(?P<term>(?:variabel, )?bis @DATE@)"
            ),
            {
                "option": ("name", "str"),
                "rate": ("rate", "str"),
                "interest_per_year": ("interest", "amt"),
                "difference_to_today": ("diff", "amt"),
                "term": ("term", "str"),
            },
        ),
        (
            "tranches_overview",
            P(
                rf"(?P<id>{TRANCHE}) (?P<product>Festhypothek \d+ Jahre|SARON-Hypothek) (?P<balance>@AMT@) (?P<rate>\d+\.\d+ %(?: \(SARON \+ [\d.]+\))?) (?P<due>@DATE@)"
            ),
            {
                "tranche": ("id", "str"),
                "product": ("product", "str"),
                "balance": ("balance", "amt"),
                "rate": ("rate", "str"),
                "maturity": ("due", "date"),
            },
        ),
    ],
    "interest_statement": [
        (
            "tranches",
            P(
                rf"(?P<id>{TRANCHE}) (?P<product>Festhypothek \d+ Jahre|SARON-Hypothek) (?P<sb>@AMT@) (?P<se>@AMT@) "
                r"(?P<interest>@AMT@) (?P<amort>@AMT@)(?= \d{4}-|\s*Total)"
            ),
            {
                "tranche": ("id", "str"),
                "balance_start": ("sb", "amt"),
                "balance_end": ("se", "amt"),
                "interest": ("interest", "amt"),
                "amortisation": ("amort", "amt"),
            },
        ),
        (
            "postings",
            P(
                rf"(?P<val>@DATE@) (?P<id>{TRANCHE}) (?P<pf>\d\d\.\d\d\.)[–-](?P<pt>@DATE@) (?P<rate>\d+\.\d+) % "
                r"(?P<base>@AMT@) (?P<interest>@AMT@)"
            ),
            {
                "value_date": ("val", "date"),
                "tranche": ("id", "str"),
                "rate_pct": ("rate", "pct"),
                "base": ("base", "amt"),
                "interest": ("interest", "amt"),
            },
        ),
    ],
}


def _make_schema(dtype: str) -> type[DocFields]:
    fields: dict[str, Any] = {
        name: (Ev | None, None) for name, *_ in SPECS.get(dtype, [])
    }
    for row_name, _p, _c in ROW_SPECS.get(dtype, []):
        fields[row_name] = (list[Row], [])
    name = "".join(w.capitalize() for w in dtype.split("_")) + "Fields"
    return create_model(name, __base__=DocFields, **fields)


SCHEMAS: dict[str, type[DocFields]] = {t: _make_schema(t) for t in DOC_TYPES}


class ExtractedDocument(BaseModel):
    doc_type: DocType
    confidence: float = 0.0
    fields: SerializeAsAny[DocFields]
    unverified: list[str] = []
    _payee: dict | None = PrivateAttr(default=None)

    def ev(self, name: str) -> Ev | None:
        return getattr(self.fields, name, None)

    def value(self, name: str) -> Any:
        e = self.ev(name)
        return e.value if e else None

    def rows(self, name: str) -> list[Row]:
        return list(getattr(self.fields, name, []) or [])


def _search(spec: Spec, nl: str, flat: str) -> Ev | None:
    field, kind, pattern, group, use_lines = spec
    m = re.search(pattern, nl if use_lines else flat, re.I if not use_lines else re.M)
    if not m:
        return None
    raw = m.group(group)
    try:
        val = _value(kind, raw)
    except (InvalidOperation, ValueError):
        return None
    if val is None:
        return None
    evidence = m.group(0)
    return Ev(
        value=val,
        evidence=evidence,
        raw=raw,
        verified=verify_value(val, evidence, flat),
    )


def extract_fields(doc_type: str, text: str) -> ExtractedDocument:
    nl, flat = normalize(text)
    values: dict[str, Any] = {}
    for spec in SPECS.get(doc_type, []):
        if spec[0] in values:
            continue
        ev = _search(spec, nl, flat)
        if ev:
            values[spec[0]] = ev
    for row_name, pattern, cells in ROW_SPECS.get(doc_type, []):
        rows = []
        seen: set[str] = set()
        for m in re.finditer(pattern, flat):
            if m.group(0) in seen:
                continue
            seen.add(m.group(0))
            row: dict[str, Ev] = {}
            for cell, (group, kind) in cells.items():
                raw = m.group(group)
                try:
                    val = _value(kind, raw)
                except (InvalidOperation, ValueError):
                    continue
                if val is not None:
                    row[cell] = Ev(
                        value=val,
                        evidence=m.group(0),
                        raw=raw,
                        verified=verify_value(val, m.group(0), flat),
                    )
            rows.append(Row(cells=row))
        values[row_name] = rows
    schema = SCHEMAS.get(doc_type, SCHEMAS["other"])
    fields = schema(**values)
    return ExtractedDocument(
        doc_type=doc_type, fields=fields, unverified=_unverified(fields)
    )  # type: ignore[arg-type]


def _unverified(fields: DocFields) -> list[str]:
    bad = []
    for name in type(fields).model_fields:
        v = getattr(fields, name)
        if isinstance(v, Ev) and not v.verified:
            bad.append(name)
        elif isinstance(v, list):
            for i, row in enumerate(v):
                bad += [
                    f"{name}[{i}].{c}" for c, e in row.cells.items() if not e.verified
                ]
    return bad


EXTRACT_SYSTEM = (
    "Extract the requested fields from the German document text. Reply with JSON only: "
    '{"<field>": {"value": <string or number>, "evidence": "<exact quote copied from the text>"}}. '
    "Omit fields that are not in the text. Never guess; the quote must be copied character by character."
)

_KINDS = {
    "amt": "amt",
    "amt_abs": "amt",
    "pct": "pct",
    "int": "int",
    "date": "date",
    "str": "str",
}


async def fill_with_llm(
    doc: ExtractedDocument, text: str, llm: LLMClient | None
) -> ExtractedDocument:
    if llm is None:
        return doc
    _, flat = normalize(text)
    missing: dict[str, str] = {}
    for s in SPECS.get(doc.doc_type, []):
        if getattr(doc.fields, s[0], None) is None:
            missing.setdefault(s[0], s[1])
    if not missing:
        return doc
    answer = await llm.complete_json(
        EXTRACT_SYSTEM, f"Fields: {json.dumps(missing)}\n\nText:\n{text[:8000]}"
    )
    if not isinstance(answer, dict):
        return doc
    for name, kind in missing.items():
        item = answer.get(name)
        if not isinstance(item, dict) or "value" not in item:
            continue
        evidence = (
            re.sub(r"\s+", " ", str(item.get("evidence", ""))).replace("’", "'").strip()
        )
        raw = str(item["value"])
        try:
            val = _value(kind, raw)
        except (InvalidOperation, ValueError):
            continue
        if val is None:
            continue
        setattr(
            doc.fields,
            name,
            Ev(
                value=val,
                evidence=evidence,
                raw=raw,
                verified=verify_value(val, evidence, flat),
                source="llm",
            ),
        )
    doc.unverified = _unverified(doc.fields)
    return doc


async def process(
    text: str, image: bytes | None = None, llm: LLMClient | None = None
) -> ExtractedDocument:
    cls = await classify(text, image, llm)
    doc = extract_fields(cls.doc_type, text)
    doc.confidence = cls.confidence
    return await fill_with_llm(doc, text, llm)




class Match(BaseModel):
    doc_type: DocType
    status: Literal["matches", "differs", "not_found", "scheduled"]
    applicable: bool = True
    summary: str
    expected: Decimal | None = None
    actual: Decimal | None = None
    difference: Decimal | None = None
    booking_ids: list[str] = []
    details: dict[str, Any] = {}


def D(x: Any) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"))


async def _bookings(client, **params) -> list[dict]:
    items, _ = await client.all_pages(
        "/bookings", {k: v for k, v in params.items() if v is not None}
    )
    return items


async def _today(client) -> date:
    try:
        return date.fromisoformat((await client.get("/system/info"))["today"])
    except Exception:
        return date.today()


def _short_name(name: str) -> str:
    return re.sub(r"\s+(AG|GmbH|SA|Ltd)\b.*$", "", name or "").strip()


def _diff(expected: Decimal | None, actual: Decimal | None) -> Decimal | None:
    return (actual - expected) if expected is not None and actual is not None else None


def _status(expected: Decimal | None, actual: Decimal | None) -> str:
    if actual is None:
        return "not_found"
    return (
        "matches"
        if expected is not None and abs(actual - expected) < Decimal("0.005")
        else "differs"
    )


async def match_to_account(doc: ExtractedDocument, client, text: str = "") -> Match:
    handler = _MATCHERS.get(doc.doc_type)
    if not handler:
        return Match(
            doc_type=doc.doc_type,
            status="not_found",
            applicable=False,
            summary="No account matching for this document type.",
        )
    payee = await payee_in_text(text, client) if text else None
    if payee:
        doc._payee = payee
    match = await handler(doc, client)
    if payee:
        match.details.setdefault("payee", {"name": payee.get("name"), "iban": payee.get("iban")})
    return match


async def payee_in_text(text: str, client) -> dict | None:
    try:
        payees = (await client.get("/payees")).get("items", [])
    except Exception:
        return None
    _, flat = normalize(text)
    compact = re.sub(r"\s", "", flat).upper()
    for p in payees:
        iban = re.sub(r"\s", "", p.get("iban") or "").upper()
        if len(iban) >= 15 and iban in compact:
            return p
    low = flat.lower()
    named = [p for p in payees if len(p.get("name") or "") >= 5 and p["name"].lower() in low]
    return max(named, key=lambda p: len(p["name"])) if named else None


def _sender(doc: ExtractedDocument, field: str) -> str:
    payee = doc._payee
    if payee and payee.get("name"):
        return str(payee["name"])
    return str(doc.value(field) or "")


async def _history(client, name: str, iban: str = "", months: int = 15) -> list[dict]:
    today = await _today(client)
    since = (today - timedelta(days=31 * months)).isoformat()
    rows = await _bookings(client, direction="debit", q=iban or name, **{"from": since})
    if not rows and iban and name:
        rows = await _bookings(client, direction="debit", q=name, **{"from": since})
    return sorted(rows, key=lambda r: (r["booking_date"], r["booking_id"]))


async def _upcoming_for(client, name: str, days: int = 120) -> list[dict]:
    start = await _today(client)
    try:
        data = await client.get(
            "/upcoming-payments", {"from": start.isoformat(), "to": (start + timedelta(days=days)).isoformat()}
        )
    except Exception:
        return []
    short = _short_name(name).lower()
    return sorted(
        [u for u in data.get("items", []) if short and short in str(u.get("payee_name") or "").lower()],
        key=lambda u: u.get("due_date") or "",
    )


def _amount_of(u: dict) -> Decimal:
    return D(u.get("amount_chf", u.get("amount", 0)))


async def _match_invoice(doc: ExtractedDocument, client) -> Match:
    total = doc.value("total_due")
    creditor = _sender(doc, "creditor")
    iban = str(doc.value("iban") or (doc._payee or {}).get("iban") or "")
    if total is None or not creditor:
        return Match(doc_type="invoice", status="not_found", summary="Invoice amount or creditor could not be read.")
    history = await _history(client, creditor, iban)
    since = doc.value("invoice_date")
    paid = [
        r
        for r in history
        if since and r["booking_date"] >= since.isoformat() and abs(D(abs(r["amount"])) - total) < Decimal("0.005")
    ]
    details: dict[str, Any] = {
        "creditor": creditor,
        "history": [
            {"date": r["booking_date"], "amount": str(D(abs(r["amount"]))), "booking_id": r["booking_id"]}
            for r in history[-13:]
        ],
    }
    if paid:
        last = D(abs(paid[-1]["amount"]))
        return Match(
            doc_type="invoice",
            status="matches",
            expected=total,
            actual=last,
            difference=Decimal("0.00"),
            booking_ids=[r["booking_id"] for r in paid],
            summary=f"Paid: CHF {last} to {creditor} on {paid[-1]['booking_date']}.",
            details=details,
        )
    upcoming = [u for u in await _upcoming_for(client, creditor) if abs(_amount_of(u) - total) < Decimal("0.005")]
    if upcoming:
        u = upcoming[0]
        details["scheduled_due_date"] = u.get("due_date")
        details["scheduled_amount"] = str(_amount_of(u))
        details["scheduled_text"] = u.get("description") or ""
        return Match(
            doc_type="invoice",
            status="scheduled",
            expected=total,
            booking_ids=[r["booking_id"] for r in history[-3:]],
            summary=f"Scheduled, not paid yet (due {u.get('due_date')}): CHF {details['scheduled_amount']} to {creditor}.",
            details=details,
        )
    return Match(
        doc_type="invoice",
        status="not_found",
        expected=total,
        booking_ids=[r["booking_id"] for r in history[-3:]],
        summary=f"No payment of CHF {total} to {creditor} booked or scheduled yet.",
        details=details,
    )


async def _match_rent_change(doc: ExtractedDocument, client) -> Match:
    old, new = doc.value("rent_old"), doc.value("rent_new")
    landlord = _sender(doc, "landlord")
    iban = str(doc.value("iban") or (doc._payee or {}).get("iban") or "")
    if old is None or new is None or not landlord:
        return Match(
            doc_type="rent_change", status="not_found", summary="Old or new rent or the landlord could not be read."
        )
    history = await _history(client, landlord, iban, months=4)
    try:
        orders = (await client.get("/standing-orders")).get("items", [])
    except Exception:
        orders = []
    short = _short_name(landlord).lower()
    so = next(
        (
            o
            for o in orders
            if short and short in str(o.get("payee_name") or "").lower() and o.get("status", "active") == "active"
        ),
        None,
    )
    details: dict[str, Any] = {"landlord": landlord, "new_rent": str(new)}
    if so:
        details["standing_order"] = {
            "id": so.get("standing_order_id"),
            "amount": str(D(so.get("amount", 0))),
            "day": so.get("day"),
            "message": so.get("message") or "",
            "next_execution_date": so.get("next_execution_date"),
            "for_following_month": bool(
                re.search(r"folgemonat|following month|im voraus|in advance", so.get("message") or "", re.I)
            ),
        }
    if not history:
        return Match(
            doc_type="rent_change",
            status="not_found",
            expected=old,
            summary=f"No rent payments to {landlord} in the last months.",
            details=details,
        )
    last = D(abs(history[-1]["amount"]))
    return Match(
        doc_type="rent_change",
        status=_status(old, last),  # type: ignore[arg-type]
        expected=old,
        actual=last,
        difference=_diff(old, last),
        booking_ids=[r["booking_id"] for r in history],
        summary=f"Rent paid now CHF {last}; the letter's current rent is CHF {old}, new rent CHF {new}.",
        details=details,
    )


async def _match_payslip(doc: ExtractedDocument, client) -> Match:
    start, end = doc.value("period_from"), doc.value("period_to")
    payout, net = doc.value("payout"), doc.value("net")
    expected = payout or net
    if not (start and end and expected is not None):
        return Match(
            doc_type="payslip",
            status="not_found",
            summary="Payslip period or amount could not be read.",
        )
    rows = await _bookings(
        client,
        direction="credit",
        transaction_type="salary",
        **{"from": start.isoformat(), "to": (end + timedelta(days=10)).isoformat()},
    )
    employer = _short_name(str(doc.value("employer") or ""))
    if employer:
        preferred = [
            r
            for r in rows
            if employer.lower() in (r.get("counterparty_name") or "").lower()
        ]
        rows = preferred or rows
    if not rows:
        return Match(
            doc_type="payslip",
            status="not_found",
            expected=expected,
            summary=f"No salary credit found between {start} and {end}.",
        )
    row = rows[0]
    actual = D(row["amount"])
    allowance = doc.value("child_allowance")
    details: dict[str, Any] = {"booking_date": row["booking_date"]}
    if allowance is not None:
        details["child_allowance_in_payout"] = bool(
            net is not None and abs(expected - net - allowance) < Decimal("0.005")
        )
        details["child_allowance_credited"] = (
            abs(actual - expected) < Decimal("0.005")
            and details["child_allowance_in_payout"]
        )
    st = _status(expected, actual)
    summary = (
        f"Payslip payout CHF {expected} equals the credit of {row['booking_date']}."
        if st == "matches"
        else f"Payslip payout CHF {expected}, but the credit on {row['booking_date']} is CHF {actual}."
    )
    return Match(
        doc_type="payslip",
        status=st,
        expected=expected,
        actual=actual,
        difference=_diff(expected, actual),
        booking_ids=[row["booking_id"]],
        summary=summary,
        details=details,
    )  # type: ignore[arg-type]


async def _match_rental(doc: ExtractedDocument, client) -> Match:
    expected = doc.value("rent_gross") or doc.value("rent_net")
    landlord = _short_name(str(doc.value("landlord") or ""))
    if expected is None or not landlord:
        return Match(
            doc_type="rental_contract",
            status="not_found",
            summary="Rent amount or landlord could not be read.",
        )
    today = await _today(client)
    rows = await _bookings(
        client,
        direction="debit",
        q=landlord,
        **{"from": (today - timedelta(days=120)).isoformat(), "to": today.isoformat()},
    )
    rows = sorted(rows, key=lambda r: r["booking_date"])
    details: dict[str, Any] = {
        "payments": [
            {"date": r["booking_date"], "amount": str(D(abs(r["amount"])))}
            for r in rows
        ]
    }
    premium = doc.value("deposit_premium")
    insurer = _short_name(str(doc.value("deposit_insurer") or ""))
    if premium is not None and insurer:
        prem_rows = await _bookings(client, direction="debit", q=insurer)
        prem_rows = sorted(prem_rows, key=lambda r: r["booking_date"])
        details["deposit_insurance"] = {
            "expected": str(premium),
            "booking_ids": [r["booking_id"] for r in prem_rows],
            "last_amount": str(D(abs(prem_rows[-1]["amount"]))) if prem_rows else None,
            "matches": bool(prem_rows)
            and abs(D(abs(prem_rows[-1]["amount"])) - premium) < Decimal("0.005"),
        }
    if not rows:
        return Match(
            doc_type="rental_contract",
            status="not_found",
            expected=expected,
            summary=f"No payments to {landlord} in the last 120 days.",
            details=details,
        )
    amounts = [D(abs(r["amount"])) for r in rows]
    last = amounts[-1]
    st = (
        "matches"
        if all(abs(a - expected) < Decimal("0.005") for a in amounts)
        else "differs"
    )
    return Match(
        doc_type="rental_contract",
        status=st,  # type: ignore[arg-type]
        expected=expected,
        actual=last,
        difference=_diff(expected, last),
        booking_ids=[r["booking_id"] for r in rows],
        summary=f"{len(rows)} rent payments in the last 120 days, latest CHF {last}; contract says CHF {expected}.",
        details=details,
    )


async def _scheduled_due(client, creditor: str, pay_by) -> dict | None:
    start = await _today(client)
    end = max(pay_by, start) + timedelta(days=45) if pay_by else start + timedelta(days=120)
    try:
        data = await client.get(
            "/upcoming-payments", {"from": start.isoformat(), "to": end.isoformat()}
        )
    except Exception:
        return None
    for u in sorted(data.get("items", []), key=lambda r: r.get("due_date") or ""):
        if creditor.lower() in str(u.get("payee_name") or "").lower():
            return {
                "due_date": u.get("due_date"),
                "amount": D(u.get("amount_chf", u.get("amount", 0))),
            }
    return None


async def _match_reminder(doc: ExtractedDocument, client) -> Match:
    total = doc.value("total_due")
    creditor = _short_name(str(doc.value("creditor") or ""))
    invoice_date = doc.value("invoice_date")
    if total is None or not creditor:
        return Match(
            doc_type="payment_reminder",
            status="not_found",
            summary="Reminder amount or creditor could not be read.",
        )
    since = (invoice_date or (await _today(client)) - timedelta(days=180)).isoformat()
    rows = await _bookings(client, direction="debit", q=creditor, **{"from": since})
    pending: list[dict] = []
    try:
        payments = (await client.get("/payments", {"status": "pending"})).get(
            "items", []
        )
        pending = [
            p
            for p in payments
            if creditor.lower()
            in str(p.get("payee_name") or p.get("counterparty_name") or "").lower()
        ]
    except Exception:
        pass
    details: dict[str, Any] = {
        "open": not rows,
        "pending_payment_ids": [p.get("payment_id") for p in pending],
    }
    if pending:
        details["pending_amount"] = str(D(pending[0].get("amount", 0)))
    if not rows:
        due = await _scheduled_due(client, creditor, doc.value("pay_by"))
        if due:
            details["scheduled_due_date"] = due["due_date"]
            details["scheduled_amount"] = str(due["amount"])
            return Match(
                doc_type="payment_reminder",
                status="scheduled",
                expected=total,
                summary=f"Scheduled, not paid yet (due {due['due_date']}): CHF {due['amount']} to {creditor} is in your upcoming payments.",
                details=details,
            )
        extra = (
            " A pending payment for it is already captured but not executed."
            if pending
            else ""
        )
        return Match(
            doc_type="payment_reminder",
            status="not_found",
            expected=total,
            summary=f"No payment to {creditor} since {since}; the reminder is still open.{extra}",
            details=details,
        )
    actual = D(abs(rows[0]["amount"]))
    return Match(
        doc_type="payment_reminder",
        status=_status(total, actual),
        expected=total,
        actual=actual,
        difference=_diff(total, actual),
        booking_ids=[r["booking_id"] for r in rows],
        summary=f"A payment of CHF {actual} to {creditor} was booked on {rows[0]['booking_date']}.",
        details=details,
    )  # type: ignore[arg-type]


async def _match_instalment(doc: ExtractedDocument, client) -> Match:
    rate, n = doc.value("monthly_rate"), doc.value("instalments")
    number, first = doc.value("contract_number"), doc.value("first_instalment")
    if rate is None or not n or not number:
        return Match(
            doc_type="instalment_contract",
            status="not_found",
            summary="Instalment terms could not be read.",
        )
    today = await _today(client)
    rows = sorted(
        await _bookings(client, direction="debit", q=str(number)),
        key=lambda r: r["booking_date"],
    )
    paid = len(rows)
    due = 0
    if first:
        y, m = first.year, first.month
        while date(y, m, min(first.day, 28)) <= today and due < n:
            due += 1
            m += 1
            if m == 13:
                y, m = y + 1, 1
    paid_total = sum((D(abs(r["amount"])) for r in rows), Decimal("0"))
    remaining = int(n) - paid
    details = {
        "paid_count": paid,
        "due_count_until_today": due,
        "remaining_count": remaining,
        "remaining_amount": str(rate * remaining),
        "paid_total": str(paid_total),
        "last_payment_date": rows[-1]["booking_date"] if rows else None,
        "amounts_all_equal_rate": all(
            abs(D(abs(r["amount"])) - rate) < Decimal("0.005") for r in rows
        ),
    }
    if not rows:
        return Match(
            doc_type="instalment_contract",
            status="not_found",
            expected=rate,
            summary=f"No instalment bookings for {number}.",
            details=details,
        )
    ok = details["amounts_all_equal_rate"] and (not due or paid == due)
    return Match(
        doc_type="instalment_contract",
        status="matches" if ok else "differs",
        expected=rate,
        actual=D(abs(rows[-1]["amount"])),
        difference=_diff(rate, D(abs(rows[-1]["amount"]))),
        booking_ids=[r["booking_id"] for r in rows],
        summary=f"{paid} of {n} instalments paid (expected {due} due by {today}); {remaining} left, CHF {rate * remaining} still to pay.",
        details=details,
    )


async def _match_interest(doc: ExtractedDocument, client) -> Match:
    year, total = doc.value("year"), doc.value("total_interest")
    if not year or total is None:
        return Match(
            doc_type="interest_statement",
            status="not_found",
            summary="Year or total interest could not be read.",
        )
    data = await client.get(
        "/loan-transactions",
        {"type": "interest", "from": f"{year}-01-01", "to": f"{year}-12-31"},
    )
    items = data.get("items", [])
    loans = (await client.get("/loans")).get("items", [])
    by_number = {l["number"]: l["loan_id"] for l in loans}
    actual = D(sum(D(i["amount"]) for i in items))
    per_tranche = []
    for row in doc.rows("tranches"):
        tr = row.cells.get("tranche")
        iv = row.cells.get("interest")
        if not tr or not iv:
            continue
        loan_id = by_number.get(str(tr.value))
        booked = (
            D(sum(D(i["amount"]) for i in items if i["loan_id"] == loan_id))
            if loan_id
            else None
        )
        per_tranche.append(
            {
                "tranche": tr.value,
                "document": str(iv.value),
                "booked": str(booked) if booked is not None else None,
                "matches": booked is not None
                and abs(booked - iv.value) < Decimal("0.005"),
            }
        )  # type: ignore[operator]
    amort = D(
        sum(
            D(i["amount"])
            for i in (
                await client.get(
                    "/loan-transactions",
                    {
                        "type": "amortisation",
                        "from": f"{year}-01-01",
                        "to": f"{year}-12-31",
                    },
                )
            ).get("items", [])
        )
    )
    details = {
        "per_tranche": per_tranche,
        "amortisation_booked": str(amort),
        "amortisation_document": str(doc.value("total_amortisation")),
    }
    st = _status(total, actual if items else None)
    if st == "matches" and per_tranche and not all(p["matches"] for p in per_tranche):
        st = "differs"
    return Match(
        doc_type="interest_statement",
        status=st,  # type: ignore[arg-type]
        expected=total,
        actual=actual if items else None,
        difference=_diff(total, actual if items else None),
        booking_ids=[i["booking_id"] for i in items if i.get("booking_id")],
        summary=f"Interest {year}: statement CHF {total}, loan transactions CHF {actual} ({len(items)} charges).",
        details=details,
    )


async def _match_policy(doc: ExtractedDocument, client) -> Match:
    insurer = _short_name(_sender(doc, "insurer"))
    current = doc.value("premium_current")
    if not insurer or current is None:
        return Match(
            doc_type="insurance_policy",
            status="not_found",
            summary="Insurer or premium could not be read.",
        )
    rows = sorted(
        await _bookings(client, direction="debit", q=insurer),
        key=lambda r: r["booking_date"],
    )
    details: dict[str, Any] = {
        "next_premium": str(doc.value("premium_next")),
        "increase": str(doc.value("premium_increase")),
    }
    nxt = doc.value("premium_next")
    if nxt is not None:
        ahead = [u for u in await _upcoming_for(client, insurer) if abs(_amount_of(u) - nxt) < Decimal("0.005")]
        if ahead:
            details["next_premium_scheduled"] = {
                "due_date": ahead[0].get("due_date"),
                "amount": str(_amount_of(ahead[0])),
                "text": ahead[0].get("description") or "",
            }
    if not rows:
        return Match(
            doc_type="insurance_policy",
            status="not_found",
            expected=current,
            summary=f"No premium payments to {insurer}.",
            details=details,
        )
    last = D(abs(rows[-1]["amount"]))
    return Match(
        doc_type="insurance_policy",
        status=_status(current, last),
        expected=current,
        actual=last,
        difference=_diff(current, last),
        booking_ids=[r["booking_id"] for r in rows[-3:]],
        summary=f"Latest premium booked CHF {last}; policy shows CHF {current} per month for the current year.",
        details=details,
    )  # type: ignore[arg-type]


async def _match_loans(doc: ExtractedDocument, client) -> Match:
    loans = (await client.get("/loans")).get("items", [])
    by_number = {l["number"]: l for l in loans}
    rows = doc.rows("tranches") or doc.rows("tranches_overview")
    results = []
    for row in rows:
        tr = row.cells.get("tranche")
        loan = by_number.get(str(tr.value)) if tr else None
        if not loan:
            results.append({"tranche": tr.value if tr else None, "found": False})
            continue
        c = row.cells
        mat = c.get("maturity")
        results.append(
            {
                "tranche": tr.value,
                "found": True,
                "maturity_matches": bool(mat)
                and str(mat.value) == loan["maturity_date"],
                "document_amount": str(c["amount"].value)
                if "amount" in c
                else str(c["balance"].value)
                if "balance" in c
                else None,
                "current_balance": str(D(loan["balance"])),
            }
        )
    if doc.doc_type == "renewal_offer":
        number, maturity, amount = (
            doc.value("tranche"),
            doc.value("maturity"),
            doc.value("amount"),
        )
        loan = by_number.get(str(number))
        if loan:
            ok = (
                str(maturity) == loan["maturity_date"]
                and amount is not None
                and abs(D(loan["balance"]) - amount) < Decimal("0.005")
            )
            return Match(
                doc_type="renewal_offer",
                status="matches" if ok else "differs",
                expected=amount,
                actual=D(loan["balance"]),
                difference=_diff(amount, D(loan["balance"])),
                summary=f"Tranche {number} runs until {loan['maturity_date']} with balance CHF {D(loan['balance'])}.",
                details={"tranches": results, "loan_id": loan["loan_id"]},
            )
        return Match(
            doc_type="renewal_offer",
            status="not_found",
            summary=f"Tranche {number} not found among the loans.",
            details={"tranches": results},
        )
    if not results or not all(r.get("found") for r in results):
        return Match(
            doc_type=doc.doc_type,
            status="not_found",
            summary="Tranches not found among the loans.",
            details={"tranches": results},
        )
    ok = all(r["maturity_matches"] for r in results)
    return Match(
        doc_type=doc.doc_type,
        status="matches" if ok else "differs",
        summary="Tranche numbers and maturities agree with the loans; balances differ only by amortisation since the contract date."
        if ok
        else "Maturities differ from the loans.",
        details={"tranches": results},
    )


async def _match_travel(doc: ExtractedDocument, client) -> Match:
    total = doc.value("total_price")
    accounts = (await client.get("/accounts")).get("items", [])
    savings = [
        {
            "account_id": a["account_id"],
            "name": a["name"],
            "balance": str(D(a["current_balance"])),
        }
        for a in accounts
        if a.get("type") == "savings"
    ]
    return Match(
        doc_type="travel_offer",
        status="not_found",
        applicable=False,
        expected=total,
        summary="A travel offer has no bookings yet; compare the price with savings.",
        details={"savings_accounts": savings},
    )


async def _match_none(doc: ExtractedDocument, client) -> Match:
    return Match(
        doc_type=doc.doc_type,
        status="not_found",
        applicable=False,
        summary="This document explains terms; there are no bookings to compare.",
    )


_MATCHERS = {
    "payslip": _match_payslip,
    "rental_contract": _match_rental,
    "payment_reminder": _match_reminder,
    "instalment_contract": _match_instalment,
    "interest_statement": _match_interest,
    "insurance_policy": _match_policy,
    "mortgage_contract": _match_loans,
    "renewal_offer": _match_loans,
    "travel_offer": _match_travel,
    "pension_certificate": _match_none,
    "invoice": _match_invoice,
    "rent_change": _match_rent_change,
}




class Suggestion(BaseModel):
    questions: list[str]
    widget: dict[str, Any]


COMPARABLE = {
    "insurance_policy",
    "rental_contract",
    "instalment_contract",
    "renewal_offer",
    "mortgage_contract",
}


def suggest(doc: ExtractedDocument) -> Suggestion:
    t = doc.doc_type
    has = lambda n: doc.ev(n) is not None  # noqa: E731
    if t == "payslip":
        qs = [
            "Does the salary on this payslip match what I received on my account?",
            "Why is my net salary lower than my gross salary?",
        ]
        qs.append(
            "Is the child allowance included in my salary?"
            if has("child_allowance")
            else "How much of my gross salary goes to pension fund and social deductions?"
        )
        widget = {
            "type": "bar",
            "title": "Salary credits per month",
            "compute": {
                "op": "sum",
                "direction": "credit",
                "transaction_types": ["salary"],
                "group_by": "month",
            },
        }
    elif t == "rental_contract":
        qs = [
            "How much of my salary goes to rent?",
            "Can I cancel my flat at the end of March? What notice period applies?",
            "What does the rent deposit insurance cost me, compared to a normal deposit?",
        ]
        widget = {
            "type": "table",
            "title": "Rent payments",
            "compute": {
                "op": "sum",
                "direction": "debit",
                "q": _short_name(str(doc.value("landlord") or "rent")),
                "group_by": "month",
            },
        }
    elif t == "payment_reminder":
        qs = ["Explain this letter?"]
        widget = {
            "type": "kpi",
            "title": "Open reminder",
            "source": "document",
            "value_field": "total_due",
        }
    elif t == "instalment_contract":
        qs = [
            "How much do I still owe on this contract?",
            "Can I pay it off early, and what changes?",
            "When is the last instalment?",
        ]
        widget = {
            "type": "kpi",
            "title": "Remaining instalments",
            "compute": {
                "op": "sum",
                "direction": "debit",
                "q": str(doc.value("contract_number") or ""),
                "group_by": "none",
            },
        }
    elif t == "mortgage_contract":
        qs = [
            "How much of my mortgage do I have to pay back, and by when?",
            "When does each tranche mature?",
            "How much interest do I pay per year?",
        ]
        widget = {
            "type": "table",
            "title": "Mortgage tranches",
            "source": "document",
            "rows_field": "tranches",
        }
    elif t == "renewal_offer":
        qs = [
            "Which option in the renewal offer is the cheapest right now, and what are the risks?",
            "What happens if I don't answer the offer by the deadline?",
            "Can I pay back part of the tranche when it matures?",
        ]
        widget = {
            "type": "table",
            "title": "Renewal options per year",
            "source": "document",
            "rows_field": "options",
        }
    elif t == "interest_statement":
        qs = [
            "Does the interest on the statement match the debits on my account?",
            "How much interest can I claim in my tax return?",
            "How did interest per tranche develop?",
        ]
        widget = {
            "type": "bar",
            "title": "Mortgage interest per quarter",
            "compute": {
                "op": "sum",
                "direction": "debit",
                "transaction_types": ["loan_interest"],
                "group_by": "month",
            },
        }
    elif t == "pension_certificate":
        qs = [
            "What does my pension fund certificate mean for me?",
            "Is my partner covered if something happens to me?",
            "How much could I buy into the pension fund?",
        ]
        widget = {
            "type": "kpi",
            "title": "Pension savings balance",
            "source": "document",
            "value_field": "savings_balance_total",
        }
    elif t == "insurance_policy":
        qs = [
            "How much more will I pay per month next year?",
            "Do I get money back for my gym membership?",
            "Am I covered if I get sick abroad? What about trip cancellation?",
        ]
        widget = {
            "type": "kpi",
            "title": "Monthly premium next year",
            "source": "document",
            "value_field": "premium_next",
        }
    elif t == "travel_offer":
        qs = [
            "Can I afford this trip with my current savings?",
            "What do I pay when, and what if I cancel?",
            "Am I covered if I get sick on the trip?",
        ]
        widget = {
            "type": "kpi",
            "title": "Trip price",
            "source": "document",
            "value_field": "total_price",
        }
    else:
        qs = [
            "What is this document about?",
            "Which amounts and dates does it contain?",
        ]
        widget = {
            "type": "table",
            "title": "Document facts",
            "source": "document",
            "rows_field": None,
        }
    if t == "invoice":
        qs = ["Explain this letter?", "Did I already pay it?"]
        widget = {"type": "kpi", "title": "Invoice amount", "source": "document", "value_field": "total_due"}
    elif t == "rent_change":
        qs = ["Explain this letter?", "How much of my salary goes to rent?"]
        widget = {"type": "kpi", "title": "New monthly rent", "source": "document", "value_field": "rent_new"}
    if t in COMPARABLE:
        qs = ["Compare with my payments", *qs]
    if t == "insurance_policy" and (has("no_action") or has("next_premium_due")):
        qs = ["Explain this letter?", *qs]
    return Suggestion(questions=qs[:3], widget=widget)
