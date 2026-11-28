"""Own alerts ("tell me when ..."): a plain-language request becomes a deterministic rule.

The model (or the parser below) only translates words into a rule; evaluating it is plain code on the
customer's own bookings. Rules are stored as confirmed `create_watch` actions.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from . import actions, analysis, categorize
from .banking import BankingError
from .ledger import display_value

TYPES = ("expected_credit", "balance_below", "payment_over", "spending_over")

SYNONYMS = {
    "child support": "Unterhalt|Alimente|Kinderunterhalt",
    "maintenance": "Unterhalt|Alimente",
    "alimony": "Unterhalt|Alimente",
    "salary": "Lohn|Gehalt",
    "unterhalt": "Unterhalt|Alimente|Kinderunterhalt",
    "lohn": "Lohn|Gehalt",
}

TRIGGER = re.compile(
    r"^\s*(please\s+)?(tell|let|warn|notify|alert|remind)\s+(me|us)\b|^\s*(sag|warne|melde|erinnere)\s+(mir|mich|uns)\b|\bwatch (for|if)\b|\bhinweis\b.{0,20}\b(wenn|falls)\b",
    re.I,
)
MISSING_BY = re.compile(
    r"(?:if|when|falls|wenn)\s+(?P<what>.+?)\s+(?:hasn'?t|has not|did not|didn'?t|isn'?t|is not|nicht)\s*(?:yet\s+)?(?:arrive[ds]?|come[s]?(?: in)?|here|there|eingegangen|angekommen|da|gekommen)\s*(?:by|until|bis)\s*(?:the\s+)?(?P<day>\d{1,2})(?:st|nd|rd|th|\.)?",
    re.I,
)
BALANCE_BELOW = re.compile(
    r"(?:balance|konto(?:stand)?)\b.{0,30}\b(?:below|under|drops? below|falls? below|unter)\s+(?:chf\s*)?(?P<amount>\d[\d']*(?:\.\d+)?)",
    re.I,
)
PAYMENT_OVER = re.compile(
    r"(?:payment|bill|rechnung|zahlung)s?\b.{0,30}\b(?:over|above|more than|larger than|über|ab)\s+(?:chf\s*)?(?P<amount>\d[\d']*(?:\.\d+)?)",
    re.I,
)
SPENDING_OVER = re.compile(
    r"(?:spend\w*|ausgaben)\b.{0,40}\b(?:over|above|more than|exceed\w*|über)\s+(?:chf\s*)?(?P<amount>\d[\d']*(?:\.\d+)?)",
    re.I,
)


WEEKLY = re.compile(
    r"\b(in a|per|each|every|a|one)\s+week\b|\bweekly\b|\bpro woche\b|\bwöchentlich",
    re.I,
)


def _amount(raw: str) -> float:
    return float(raw.replace("'", ""))


ALERTS_WIDGET = re.compile(
    r"\b(show|put|add|display|pin|zeig\w*)\b.{0,30}\b(alerts?|watch(es)?|hinweise?)\b.{0,30}\b(dashboard|startseite)\b",
    re.I,
)


def is_alerts_widget_request(text: str) -> bool:
    return bool(ALERTS_WIDGET.search(text or ""))


def is_watch_request(text: str) -> bool:
    return bool(TRIGGER.search(text or ""))


TIGHT = re.compile(
    r"\b(tight|knapp)\b|run(?:s|ning)? (out|short)\b|short of (money|cash)|out of (money|cash)|low on (money|cash)|(money|cash|account|balance)\b.{0,20}(low|short|empty|negative)|nicht mehr reicht|geld.{0,15}(aus|alle)\b",
    re.I,
)


def is_tight_request(text: str) -> bool:
    t = text or ""
    return bool(TRIGGER.search(t) and TIGHT.search(t) and not parse(t))


async def default_threshold(bank, ctx: analysis.Context, today: date) -> dict:
    """Default amount for the low-balance alert: two weeks of the customer's usual everyday spending, rounded to CHF 50."""
    from . import daily, payday

    monthly, rows = await daily.everyday_per_month(bank, ctx, today)
    amount = max(100, int(round(monthly * 14 / 30 / 50.0)) * 50)
    main = payday.main_account(ctx)
    why = (
        f"{display_value(amount)} is about two weeks of your usual everyday spending "
        f"(on average {display_value(monthly)} per month over the last three months), so you hear in time before payday gets hard to reach."
    )
    return {
        "amount": amount,
        "why": why,
        "monthly": monthly,
        "account": (main or {}).get("account_id", ""),
        "account_name": (main or {}).get("name", ""),
        "booking_ids": [r["id"] for r in rows if r.get("id")],
    }


def parse(text: str) -> dict | None:
    t = text or ""
    m = MISSING_BY.search(t)
    if m:
        what = re.sub(
            r"^(my|the|mein\w*|der|die|das)\s+", "", m.group("what").strip(), flags=re.I
        )
        key = what.lower().rstrip("?.! ")
        q = next((v for k, v in SYNONYMS.items() if k in key), None) or what
        return {
            "type": "expected_credit",
            "q": q[:80],
            "by_day": min(28, max(1, int(m.group("day")))),
            "label": what[:60],
        }
    m = BALANCE_BELOW.search(t)
    if m:
        return {
            "type": "balance_below",
            "amount": _amount(m.group("amount")),
            "label": "Balance",
        }
    m = PAYMENT_OVER.search(t)
    if m:
        return {
            "type": "payment_over",
            "amount": _amount(m.group("amount")),
            "days": 14,
            "label": "Large payment",
        }
    m = SPENDING_OVER.search(t)
    if m and WEEKLY.search(t):
        return {
            "type": "spending_over",
            "period": "week",
            "amount": _amount(m.group("amount")),
            "label": "Weekly spending check-in",
        }
    if m:
        return {
            "type": "spending_over",
            "amount": _amount(m.group("amount")),
            "label": "Monthly spending",
        }
    return None


def validate(rule: dict) -> dict:
    """Clean a rule coming from the model: known type, bounded values, no free text beyond a label and a search term."""
    if not isinstance(rule, dict) or rule.get("type") not in TYPES:
        raise ValueError("unsupported rule type")
    out: dict = {
        "type": rule["type"],
        "label": re.sub(r"[^\w .,'&-]", "", str(rule.get("label") or rule["type"]))[
            :60
        ],
    }
    if rule["type"] == "expected_credit":
        q = re.sub(r"[^\w |äöüÄÖÜ'-]", "", str(rule.get("q") or ""))[:80].strip()
        if not q:
            raise ValueError("expected_credit needs a search term")
        out["q"] = q
        out["by_day"] = min(28, max(1, int(rule.get("by_day") or 5)))
        if rule.get("min_amount"):
            out["min_amount"] = max(0.0, float(rule["min_amount"]))
        if rule.get("on_arrival"):
            out["on_arrival"] = True
    else:
        out["amount"] = float(rule["amount"])
        if out["amount"] <= 0:
            raise ValueError("amount must be positive")
        if rule["type"] == "spending_over" and rule.get("period") == "week":
            out["period"] = "week"
        if rule["type"] == "payment_over":
            out["days"] = min(60, max(1, int(rule.get("days") or 14)))
        if rule.get("account"):
            out["account"] = re.sub(r"[^A-Za-z0-9-]", "", str(rule["account"]))[:20]
    return out


def describe(rule: dict) -> str:
    t = rule["type"]
    if t == "expected_credit" and rule.get("on_arrival"):
        what = (rule.get("label") or rule["q"].split("|")[0]).strip().lower()
        return f"Tell me when {what} arrives"
    if t == "expected_credit":
        what = (rule.get("label") or rule["q"].split("|")[0]).strip().lower()
        return f"Tell me if {what} has not arrived by day {rule['by_day']} of the month"
    if t == "balance_below":
        return f"Tell me if the balance falls below {display_value(rule['amount'])}"
    if t == "payment_over":
        return f"Tell me about payments of {display_value(rule['amount'])} or more due in the next {rule.get('days', 14)} days"
    if rule.get("period") == "week":
        return f"Tell me if my everyday spending in a week exceeds {display_value(rule['amount'])}"
    return f"Tell me if this month's spending exceeds {display_value(rule['amount'])}"


async def evaluate(rule: dict, bank, ctx: analysis.Context, today: date) -> dict:
    """{status: ok|triggered, message, booking_ids}. Numbers are formatted by code from the data."""
    t = rule["type"]
    if t == "expected_credit":
        start = today.replace(day=1).isoformat()
        rows = []
        for term in rule["q"].split("|"):
            rows += await analysis.fetch_bookings(
                bank, start, today.isoformat(), q=term.strip(), direction="credit"
            )
        rows = [r for r in rows if r["amount"] >= rule.get("min_amount", 0)]
        if rows and rule.get("on_arrival"):
            r = max(rows, key=lambda r: r["date"])
            return {
                "status": "triggered",
                "message": f"Arrived on {r['date']}: {display_value(r['amount'])}",
                "booking_ids": [r["id"]],
            }
        if rule.get("on_arrival"):
            return {
                "status": "ok",
                "message": "Not arrived yet this month",
                "booking_ids": [],
            }
        if rows:
            r = max(rows, key=lambda r: r["date"])
            return {
                "status": "ok",
                "message": f"Arrived on {r['date']}: {display_value(r['amount'])}",
                "booking_ids": [r["id"]],
            }
        if today.day >= rule["by_day"]:
            return {
                "status": "triggered",
                "message": f"Not arrived yet: no credit matching '{rule['q']}' this month (due by day {rule['by_day']})",
                "booking_ids": [],
            }
        return {
            "status": "ok",
            "message": f"Not arrived yet, due by day {rule['by_day']}",
            "booking_ids": [],
        }
    if t == "balance_below":
        accounts = [
            a
            for a in ctx.accounts
            if not rule.get("account") or a["account_id"] == rule["account"]
        ]
        main = next(
            (a for a in accounts if a.get("type") == "current"),
            accounts[0] if accounts else None,
        )
        if not main:
            return {"status": "ok", "message": "No account found", "booking_ids": []}
        bal = float(main.get("current_balance_chf", main.get("current_balance", 0)))
        low = bal
        try:
            prev = await bank.get(
                f"/accounts/{main['account_id']}/balance-preview",
                {"to": (today + timedelta(days=30)).isoformat()},
            )
            low = min([bal, *[float(p["balance"]) for p in prev.get("points", [])]])
        except Exception:
            pass
        if low < rule["amount"]:
            return {
                "status": "triggered",
                "message": f"{main.get('name')}: lowest projected balance in 30 days {display_value(low)}, below {display_value(rule['amount'])}",
                "booking_ids": [],
            }
        return {
            "status": "ok",
            "message": f"{main.get('name')}: lowest projected balance in 30 days {display_value(low)}",
            "booking_ids": [],
        }
    if t == "payment_over":
        days = rule.get("days", 14)
        data = await bank.get(
            "/upcoming-payments",
            {
                "from": today.isoformat(),
                "to": (today + timedelta(days=days)).isoformat(),
            },
        )
        big = [
            p
            for p in data.get("items", [])
            if float(p.get("amount_chf", p.get("amount", 0))) >= rule["amount"]
        ]
        if big:
            names = ", ".join(
                f"{p['payee_name'][:28]} {display_value(float(p.get('amount_chf', p.get('amount', 0))))}"
                for p in big[:3]
            )
            return {
                "status": "triggered",
                "message": f"Due soon: {names}",
                "booking_ids": [],
            }
        return {
            "status": "ok",
            "message": f"No payment of {display_value(rule['amount'])} or more in the next {days} days",
            "booking_ids": [],
        }
    week = rule.get("period") == "week"
    start = (
        (today - timedelta(days=6)).isoformat()
        if week
        else today.replace(day=1).isoformat()
    )
    purchases, _ = await analysis.spending_rows(bank, ctx, start, today.isoformat())
    if week:
        from .insights import (
            FIXED,
        )

        kept = []
        for r in purchases:
            cat = categorize.categorize(r, ctx.customer_id)
            if (cat.category if cat else "other") not in FIXED:
                kept.append(r)
        purchases = kept
    total = analysis.sum_abs(purchases)
    ids = [r["id"] for r in purchases][:200]
    if total > rule["amount"]:
        return {
            "status": "triggered",
            "message": f"Spending {'in the last 7 days' if week else 'this month'} {display_value(total)} exceeds {display_value(rule['amount'])}",
            "booking_ids": ids,
        }
    return {
        "status": "ok",
        "message": f"Spending {'in the last 7 days' if week else 'this month'} {display_value(total)}",
        "booking_ids": ids,
    }


ALERTS_TITLE = "TrustRoom · Alerts"
ALERTS_PROMPT = "Show my TrustRoom alerts on the dashboard"
EMPTY_TEXT = "No alerts set. Ask the TrustRoom: 'Tell me if …'"


def short_title(rule: dict) -> str:
    t = rule["type"]
    if t == "expected_credit" and rule.get("on_arrival"):
        what = (rule.get("label") or rule["q"].split("|")[0]).strip()
        return f"{what[:1].upper()}{what[1:]} arrives"
    if t == "expected_credit":
        what = (rule.get("label") or rule["q"].split("|")[0]).strip()
        return f"{what[:1].upper()}{what[1:]} by day {rule['by_day']}"
    if t == "balance_below":
        return f"Balance below {display_value(rule['amount'])}"
    if t == "payment_over":
        return f"Payment of {display_value(rule['amount'])} or more"
    if rule.get("period") == "week":
        return f"Weekly everyday spending over {display_value(rule['amount'])}"
    return f"Monthly spending over {display_value(rule['amount'])}"


def _when(rule: dict, res: dict, today: date) -> str:
    t = rule["type"]
    if t == "expected_credit" and rule.get("on_arrival"):
        return "this month"
    if t == "expected_credit":
        due = today.replace(day=min(rule["by_day"], 28))
        if res["status"] == "triggered":
            return f"overdue since {due.strftime('%d.%m.%Y')}"
        if res["message"].startswith("Arrived on "):
            return "arrived " + res["message"].split()[2].rstrip(":")
        return f"due {due.strftime('%d.%m.%Y')}"
    if t == "balance_below":
        return "next 30 days"
    if t == "payment_over":
        return f"next {rule.get('days', 14)} days"
    return "last 7 days" if rule.get("period") == "week" else "this month"


def alerts_custom(results: list[dict], today: date) -> dict:
    if not results:
        spec = {
            "type": "table",
            "columns": [{"key": "alert", "label": "Alerts"}],
            "rows": [{"alert": EMPTY_TEXT}],
        }
        return {"format": "declarative", "spec": spec}
    seen, unique = set(), []
    for r in results:
        key = repr(sorted(r["rule"].items()))
        if key not in seen:
            seen.add(key)
            unique.append(r)
    results = unique
    ordered = sorted(results, key=lambda r: r.get("status") != "triggered")
    rows = []
    for r in ordered:
        row = {
            "status": "Triggered"
            if r.get("status") == "triggered"
            else "Error"
            if r.get("status") == "error"
            else "OK",
            "alert": short_title(r["rule"]),
            "when": _when(r["rule"], r, today),
        }
        ids = [b for b in r.get("booking_ids", []) if str(b).startswith("BK-")][:50]
        if ids:
            row["_booking_ids"] = ids
        rows.append(row)
    n = sum(1 for r in results if r.get("status") == "triggered")
    spec = {
        "type": "table",
        "subtitle": f"{n} of {len(results)} need attention"
        if n
        else f"All {len(results)} alerts are fine",
        "footnote": f"Checked {today.strftime('%d.%m.%Y')} from your own bookings",
        "columns": [
            {"key": "status", "label": "Status"},
            {"key": "alert", "label": "Alert"},
            {"key": "when", "label": "Since / due"},
        ],
        "rows": rows,
    }
    return {"format": "declarative", "spec": spec}


async def check_all(customer_id: str, bank, today: date) -> list[dict]:
    ctx = await analysis.load_context(bank)
    results = []
    for w in actions.confirmed_payloads(customer_id, "create_watch"):
        try:
            res = await evaluate(w["rule"], bank, ctx, today)
        except BankingError as exc:
            res = {"status": "error", "message": exc.detail, "booking_ids": []}
        results.append(
            {
                "id": w["id"],
                "title": w["title"],
                "rule": w["rule"],
                "description": describe(w["rule"]),
                **res,
            }
        )
    return results
