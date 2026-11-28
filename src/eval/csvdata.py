
from __future__ import annotations

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "starter" / "resources" / "Demodaten"
CSV_DIR = DEMO / "Daten_CSV"
DOC_DIR = DEMO / "Dokumente"
TODAY = "2026-11-27"

PERSONAS = {
    "lukas": "P1_Lukas_Meier",
    "jana": "P2_Jana_Widmer",
    "daniela": "P3_Daniela_Ruegg",
    "marco": "P4_Marco_Baumann",
}

_NUMERIC = {
    "amount",
    "balance_after",
    "original_amount",
    "amount_chf",
    "balance",
    "interest_rate",
    "base_balance",
    "current_balance",
    "opening_balance",
    "fx_rate",
    "fx_fee_chf",
    "total_chf",
}


def read_csv(persona: str, name: str) -> list[dict]:
    path = CSV_DIR / PERSONAS[persona] / f"{name}.csv"
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for r in rows:
        row: dict = {}
        for k, v in r.items():
            if v == "" or v is None:
                row[k] = None
            elif k in _NUMERIC:
                row[k] = float(v)
            else:
                row[k] = v
        out.append(row)
    return out


class FakeBanking:
    """Implements the subset of `app.banking.Banking` the modules use: `get` and `all_pages`."""

    def __init__(self, persona: str):
        self.persona = persona
        self._cache: dict[str, list[dict]] = {}

    def table(self, name: str) -> list[dict]:
        if name not in self._cache:
            self._cache[name] = read_csv(self.persona, name)
        return self._cache[name]

    @staticmethod
    def _date_filter(rows, key, params):
        lo, hi = params.get("from"), params.get("to")
        return [
            r for r in rows if (not lo or r[key] >= lo) and (not hi or r[key] <= hi)
        ]

    async def get(self, path: str, params: dict | None = None) -> dict:
        p = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        if path == "/system/info":
            return {"today": TODAY}
        if path == "/bookings":
            return self._bookings(self.table("bookings"), p)
        if path == "/loan-transactions":
            rows = self._date_filter(self.table("loan_transactions"), "value_date", p)
            if p.get("loan"):
                rows = [r for r in rows if r["loan_id"] == p["loan"]]
            if p.get("type"):
                rows = [r for r in rows if r["type"] == p["type"]]
            rows = sorted(rows, key=lambda r: r["value_date"], reverse=True)
            return {
                "items": rows,
                "total": len(rows),
                "sum_chf": round(sum(r["amount"] for r in rows), 2),
            }
        if path == "/loans":
            rows = self.table("loans")
            return {"items": rows, "total_balance_chf": sum(r["balance"] for r in rows)}
        if path == "/accounts":
            return {"items": self.table("accounts")}
        if path == "/standing-orders":
            return {"items": self.table("standing_orders")}
        if path == "/payees":
            return {"items": self.table("payees")}
        if path == "/documents":
            return {"items": list(getattr(self, "documents", []))}
        if path == "/payments":
            rows = self.table("payments")
            if p.get("status"):
                rows = [r for r in rows if r.get("status") == p["status"]]
            return {"items": rows, "total": len(rows)}
        if path == "/upcoming-payments":
            rows = self._date_filter(self.table("upcoming_payments"), "due_date", p)
            return {"items": rows}
        m = re.fullmatch(r"/accounts/([^/]+)/balance-preview", path)
        if m:
            acc = next(a for a in self.table("accounts") if a["account_id"] == m.group(1))
            bal = acc["current_balance"]
            points = []
            for u in sorted(self.table("upcoming_payments"), key=lambda r: r["due_date"]):
                if u["debit_account_id"] != m.group(1) or (p.get("to") and u["due_date"] > p["to"]):
                    continue
                bal = round(bal - u["amount"], 2)
                points.append({"date": u["due_date"], "amount": -u["amount"], "balance": bal, "description": f"{u['payee_name']}: {u.get('description') or ''}"})
            return {"account_id": m.group(1), "current_balance": acc["current_balance"], "points": points}
        if path == "/customer":
            return self.table("customer")[0]
        if path == "/portfolio":
            vals = self.table("portfolio_valuation")
            pos = self.table("portfolio_positions")
            if not vals or not pos:
                return {"depot_id": "", "depot_name": "", "total_value_chf": 0.0, "as_of": TODAY, "allocation": {"asset_class": [], "currency": [], "region": []}}
            return {"depot_id": pos[0]["depot_id"], "depot_name": pos[0]["depot_name"], "total_value_chf": float(vals[-1]["portfolio_value_chf"]), "as_of": vals[-1]["date"], "allocation": {"asset_class": [{}], "currency": [], "region": []}}
        if path == "/cards":
            return {"items": self.table("cards")}
        m = re.fullmatch(r"/cards/([^/]+)/transactions", path)
        if m:
            rows = [
                r for r in self.table("card_transactions") if r["card_id"] == m.group(1)
            ]
            rows = self._date_filter(rows, "transaction_date", p)
            return {"items": rows, "total": len(rows)}
        raise KeyError(path)

    @staticmethod
    def _bookings(rows: list[dict], p: dict) -> dict:
        lo, hi = p.get("from"), p.get("to")
        rows = [
            r
            for r in rows
            if (not lo or r["booking_date"] >= lo)
            and (not hi or r["booking_date"] <= hi)
        ]
        if p.get("account"):
            rows = [r for r in rows if r["account_id"] == p["account"]]
        if p.get("direction") == "credit":
            rows = [r for r in rows if r["amount"] > 0]
        elif p.get("direction") == "debit":
            rows = [r for r in rows if r["amount"] < 0]
        if p.get("transaction_type"):
            rows = [r for r in rows if r["transaction_type"] == p["transaction_type"]]
        if p.get("q"):
            q = str(p["q"]).lower()
            rows = [
                r
                for r in rows
                if q
                in " ".join(
                    str(r.get(k) or "")
                    for k in (
                        "booking_text",
                        "counterparty_name",
                        "counterparty_iban",
                        "reference",
                    )
                ).lower()
            ]
        if p.get("amount_min") is not None:
            rows = [r for r in rows if abs(r["amount"]) >= float(p["amount_min"])]
        if p.get("amount_max") is not None:
            rows = [r for r in rows if abs(r["amount"]) <= float(p["amount_max"])]
        rows = sorted(
            rows, key=lambda r: (r["booking_date"], r["booking_id"]), reverse=True
        )
        total = len(rows)
        off, lim = int(p.get("offset", 0)), int(p.get("limit", 100))
        return {
            "items": rows[off : off + lim],
            "total": total,
            "sum_credit": round(sum(r["amount"] for r in rows if r["amount"] > 0), 2),
            "sum_debit": round(sum(r["amount"] for r in rows if r["amount"] < 0), 2),
        }

    async def all_pages(
        self, path: str, params: dict | None = None, key: str = "items"
    ):
        items: list = []
        first: dict = {}
        offset = 0
        for _ in range(10):
            data = await self.get(
                path, {**(params or {}), "limit": 1000, "offset": offset}
            )
            first = first or data
            items += data.get(key, [])
            offset += 1000
            if offset >= data.get("total", len(items)) or not data.get(key):
                break
        return items, first
