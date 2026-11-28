
from collections import defaultdict
from dataclasses import dataclass, field

TRANSFER_TYPES = {"account_transfer", "securities_buy"}
INCOME_TYPES = {"salary", "interest", "dividend"}


def display_value(value: float, unit: str = "CHF") -> str:
    if unit == "count":
        return f"{int(round(value))}"
    if unit == "%":
        return f"{value:.2f}".rstrip("0").rstrip(".") + " %"
    sign = "-" if value < 0 else ""
    return f"{sign}{unit} {abs(value):,.2f}".replace(",", "'")


def figure_kind(source_document, source_api, booking_ids, unit) -> str:
    if source_document:
        return "document"
    if booking_ids or source_api:
        return "account"
    return "general"


@dataclass
class Ledger:
    figures: list[dict] = field(default_factory=list)
    facts: list[dict] = field(default_factory=list)
    computes: dict[str, dict] = field(default_factory=dict)
    tools: list[dict] = field(default_factory=list)
    booking_ids: set[str] = field(default_factory=set)
    documents: dict[str, str] = field(default_factory=dict)
    widget: dict | None = None
    spec: dict | None = None
    summary: str = ""
    customer_id: str = ""
    recipe: dict | None = None
    based_on: dict | None = None
    pending: dict | None = None
    actions: list[dict] = field(default_factory=list)
    recipe_via: str = ""
    steps: list[dict] = field(default_factory=list)
    routing: str = "apertus"
    wording: str = ""
    memory_used: list[dict] = field(default_factory=list)
    memory_rejected: str = ""
    advisor_reason: str = ""
    must_use: list[str] = field(default_factory=list)
    fixed_text: bool = False
    follow_up: dict | None = None
    product: dict | None = None
    offer: dict | None = None
    products: list = field(default_factory=list)
    doc_tokens: set = field(default_factory=set)
    doc_texts: dict = field(default_factory=dict)

    def add_figure(
        self,
        label: str,
        value: float,
        unit: str = "CHF",
        booking_ids: list[str] | None = None,
        source_document: str | None = None,
        source_api: str | None = None,
        source_quote: str | None = None,
        parts: list[dict] | None = None,
    ) -> str:
        for f in self.figures:
            if (
                f["label"] == label
                and abs(f["value"] - value) < 0.005
                and f["unit"] == unit
            ):
                return f["id"]
        fid = f"F{len(self.figures) + 1}"
        ids = list(booking_ids or [])
        self.booking_ids.update(ids)
        self.figures.append(
            {
                "id": fid,
                "label": label,
                "value": round(float(value), 2),
                "unit": unit,
                "source_booking_ids": ids,
                "source_document": source_document,
                "source_api": source_api,
                "kind": figure_kind(source_document, source_api, ids, unit),
                "display": display_value(float(value), unit),
            }
        )
        if source_quote:
            self.figures[-1]["source_quote"] = source_quote
        if parts:
            self.figures[-1]["parts"] = [
                {"label": str(p["label"])[:80], "value": round(float(p["value"]), 2), "source": p.get("source") or "", **({"op": "plus"} if p.get("op") == "plus" else {})}
                for p in parts[:40]
            ]
        return fid

    def add_fact(
        self,
        label: str,
        value: float,
        booking_id: str | None = None,
        source_api: str | None = None,
        unit: str = "CHF",
    ) -> str:
        return self.add_figure(
            label,
            value,
            unit,
            [booking_id] if booking_id else [],
            source_api=source_api,
        )

    widget_figs: list[str] = field(default_factory=list)


def normalize_booking(b: dict) -> dict:
    return {
        "id": b.get("booking_id"),
        "date": b.get("booking_date"),
        "text": b.get("booking_text") or "",
        "counterparty": b.get("counterparty_name") or "",
        "amount": float(b.get("amount", 0)),
        "type": b.get("transaction_type") or "",
        "account": b.get("account_id") or "",
        "cp_iban": (b.get("counterparty_iban") or "").replace(" ", ""),
    }


def normalize_card_tx(t: dict) -> dict:
    return {
        "id": t.get("card_transaction_id"),
        "date": t.get("transaction_date"),
        "text": t.get("merchant_name") or t.get("merchant_text") or "",
        "counterparty": t.get("merchant_name") or "",
        "amount": -float(t.get("amount_chf", 0)),
        "type": "card_purchase",
        "account": t.get("card_id") or "",
    }


def select(
    rows: list[dict], direction: str = "any", include_types=None, exclude_types=None
) -> list[dict]:
    out = []
    for r in rows:
        if direction == "debit" and r["amount"] >= 0:
            continue
        if direction == "credit" and r["amount"] <= 0:
            continue
        if include_types and r["type"] not in include_types:
            continue
        if exclude_types and r["type"] in exclude_types:
            continue
        out.append(r)
    return out


def _group_key(row: dict, group_by: str) -> str:
    if group_by == "month":
        return (row["date"] or "")[:7]
    if group_by == "counterparty":
        return row["counterparty"] or row["text"][:40]
    if group_by == "transaction_type":
        return row["type"]
    if group_by == "category":
        return row.get("category") or "other"
    return "total"


def _agg(values: list[float], op: str) -> float:
    if op == "count":
        return float(len(values))
    if not values:
        return 0.0
    if op == "avg":
        return sum(values) / len(values)
    if op == "min":
        return min(values)
    if op == "max":
        return max(values)
    return sum(values)


def compute(
    rows: list[dict], op: str = "sum", group_by: str = "none", direction: str = "any"
) -> dict:
    """Group rows and aggregate. Spending (direction=debit) is reported as a positive magnitude."""
    sign = -1.0 if direction == "debit" else 1.0
    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        buckets[_group_key(r, group_by)].append(r)
    groups = []
    for key in sorted(buckets):
        rs = buckets[key]
        value = _agg([sign * r["amount"] for r in rs], op)
        groups.append(
            {
                "key": key,
                "value": round(value, 2),
                "count": len(rs),
                "booking_ids": [r["id"] for r in rs],
            }
        )
    if group_by in ("counterparty", "transaction_type", "category"):
        groups.sort(key=lambda g: -abs(g["value"]))
    total = round(_agg([sign * r["amount"] for r in rows], op), 2)
    return {
        "op": op,
        "group_by": group_by,
        "total": total,
        "count": len(rows),
        "booking_ids": [r["id"] for r in rows],
        "groups": groups if group_by != "none" else [],
    }
