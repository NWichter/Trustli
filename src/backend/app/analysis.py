"""Deterministic analyses over bookings and card purchases (no LLM).

Used by the agent tools and by the recipes. Definitions (documented in src/eval/README.md):
spending = debits, without transfers between the customer's own accounts and without credit card
settlements (replaced by the individual card purchases). Refunds are reported separately.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import categorize
from .ledger import INCOME_TYPES, TRANSFER_TYPES, normalize_booking, normalize_card_tx

OWN_ACCOUNT_RX = re.compile(
    r"^(?:sparkonto|vorsorgekonto|privatkonto|depot|säule 3a)", re.I
)
HYBRID_RETAILERS = re.compile(
    r"ikea|orell f|media ?markt|\bfust\b|franz carl weber|apple store", re.I
)


@dataclass
class Context:
    accounts: list[dict] = field(default_factory=list)
    own_ibans: set[str] = field(default_factory=set)
    own_names: set[str] = field(default_factory=set)
    own_standing_orders: set[str] = field(default_factory=set)
    credit_cards: list[dict] = field(default_factory=list)
    customer_id: str = ""

    def is_own_transfer(self, row: dict) -> bool:
        if row["type"] in TRANSFER_TYPES:
            return True
        if row.get("cp_iban") and row["cp_iban"] in self.own_ibans:
            return True
        if (
            row.get("standing_order_id")
            and row["standing_order_id"] in self.own_standing_orders
        ):
            return True
        cp = (row.get("counterparty") or "").strip()
        return bool(cp) and (
            cp.lower() in self.own_names or bool(OWN_ACCOUNT_RX.match(cp))
        )


async def load_context(bank) -> Context:
    accounts = (await bank.get("/accounts")).get("items", [])
    try:
        orders = (await bank.get("/standing-orders")).get("items", [])
    except Exception:
        orders = []
    try:
        cards = (await bank.get("/cards")).get("items", [])
    except Exception:
        cards = []
    try:
        customer_id = (await bank.get("/customer")).get("customer_id", "")
    except Exception:
        customer_id = ""
    return Context(
        accounts=accounts,
        own_ibans={(a.get("iban") or "").replace(" ", "") for a in accounts} - {""},
        own_names={(a.get("name") or "").strip().lower() for a in accounts} - {""},
        own_standing_orders={
            o["standing_order_id"] for o in orders if o.get("credit_account_id")
        },
        credit_cards=[c for c in cards if c.get("type") == "credit"],
        customer_id=customer_id,
    )


def _norm_booking(b: dict) -> dict:
    row = normalize_booking(b)
    row["standing_order_id"] = b.get("standing_order_id") or ""
    row["source"] = "booking"
    row["channel"] = ""
    return row


def _norm_card(t: dict) -> dict:
    row = normalize_card_tx(t)
    row["text"] = (
        f"{t.get('merchant_name') or ''} {t.get('merchant_text') or ''}".strip()
    )
    row["source"] = "card"
    row["channel"] = t.get("channel") or ""
    row["cp_iban"] = ""
    row["standing_order_id"] = ""
    return row


async def fetch_bookings(
    bank, from_, to_, account=None, q=None, direction=None
) -> list[dict]:
    terms = [t.strip() for t in (q or "").split("|") if t.strip()] or [None]
    seen: dict[str, dict] = {}
    for term in terms:
        items, _ = await bank.all_pages(
            "/bookings",
            {
                "from": from_,
                "to": to_,
                "account": account,
                "q": term,
                "direction": direction,
            },
        )
        for b in items:
            seen[b["booking_id"]] = b
    return [_norm_booking(b) for b in seen.values()]


async def fetch_card_rows(
    bank, ctx: Context, from_, to_, account=None, q=None
) -> list[dict]:
    terms = [t.strip() for t in (q or "").split("|") if t.strip()] or [None]
    seen: dict[str, dict] = {}
    for card in ctx.credit_cards:
        if account and card.get("linked_account") != account:
            continue
        for term in terms:
            items, _ = await bank.all_pages(
                f"/cards/{card['card_id']}/transactions",
                {"from": from_, "to": to_, "q": term},
            )
            for t in items:
                seen[t["card_transaction_id"]] = t
    return [_norm_card(t) for t in seen.values()]


async def spending_rows(
    bank,
    ctx: Context,
    from_: str,
    to_: str,
    account: str | None = None,
    q: str | None = None,
) -> tuple[list[dict], list[dict]]:
    """(purchases, refunds): purchases are debits as negative amounts; refunds are positive card credits."""
    bookings = await fetch_bookings(bank, from_, to_, account=account, q=q)
    cards = await fetch_card_rows(bank, ctx, from_, to_, account=account, q=q)
    purchases: list[dict] = []
    refunds: list[dict] = []
    for r in bookings:
        if r["amount"] > 0 and r["type"] not in INCOME_TYPES and r["type"] != "card_settlement" and not ctx.is_own_transfer(r):
            refunds.append(r)
            continue
        if r["amount"] >= 0 or ctx.is_own_transfer(r):
            continue
        if ctx.credit_cards and r["type"] == "card_settlement":
            continue
        purchases.append(r)
    for r in cards:
        (purchases if r["amount"] < 0 else refunds).append(r)
    purchases.sort(key=lambda r: (r["date"], r["id"]))
    return purchases, refunds


def sum_abs(rows: list[dict]) -> float:
    return round(sum(abs(r["amount"]) for r in rows), 2)


def by_month(rows: list[dict], start: str, end: str) -> list[dict]:
    y, m = int(start[:4]), int(start[5:7])
    last = (int(end[:4]), int(end[5:7]))
    buckets: dict[str, list[dict]] = {}
    for r in rows:
        buckets.setdefault((r["date"] or "")[:7], []).append(r)
    out = []
    while (y, m) <= last and len(out) < 60:
        key = f"{y:04d}-{m:02d}"
        rs = buckets.get(key, [])
        out.append(
            {
                "key": key,
                "value": sum_abs(rs),
                "count": len(rs),
                "booking_ids": [r["id"] for r in rs],
            }
        )
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def is_online_shop(row: dict) -> bool:
    cat = categorize.categorize(row)
    if not cat or cat.category != "online_shopping":
        return False
    if HYBRID_RETAILERS.search(f"{row['counterparty']} {row['text']}"):
        return row["source"] == "card" and row["channel"] == "online"
    return True




def month_start(d: date) -> date:
    return d.replace(day=1)


def last_month(today: date) -> tuple[str, str]:
    end = month_start(today) - timedelta(days=1)
    return end.replace(day=1).isoformat(), end.isoformat()


def months_back(today: date, months: int) -> tuple[str, str]:
    first = month_start(today)
    y, m = first.year, first.month - months
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1).isoformat(), (first - timedelta(days=1)).isoformat()


def same_day_back(today: date, months: int) -> date:
    y, m = today.year, today.month - months
    while m <= 0:
        m += 12
        y -= 1
    day = today.day
    while True:
        try:
            return date(y, m, day)
        except ValueError:
            day -= 1
