
import re
from datetime import date, timedelta

from .banking import Banking

RECIPES = {
    "spending_by_month",
    "spending_by_category",
    "spending_vs_usual",
    "spending_filtered",
    "spending_this_week",
    "online_shops",
    "savings_ideas",
    "cash_until_salary",
}
REFUSED = {"off_topic_refused", "no_investment_advice", "no_credit_promotion"}
REMINDER = re.compile(r"mahnung|reminder|zahlungserinnerung|rappel", re.I)
DAYS = 7


def pick(items: list[dict], today: date) -> dict | None:
    last = (today + timedelta(days=DAYS)).isoformat()
    due = [
        u
        for u in items
        if today.isoformat() <= str(u.get("due_date") or "") <= last
        and REMINDER.search(f"{u.get('description') or ''} {u.get('payee_name') or ''}")
    ]
    return min(due, key=lambda u: u["due_date"]) if due else None


def card(u: dict) -> dict:
    payee = str(u.get("payee_name") or "")
    amount = abs(float(u.get("amount_chf", u.get("amount", 0)) or 0))
    d = date.fromisoformat(u["due_date"])
    what = "dentist reminder" if re.search(r"zahnarzt|dental|dentist", payee, re.I) else f"payment reminder from {payee}"
    shown = f"CHF {amount:,.2f}".replace(",", "'")
    return {
        "text": f"Heads-up: your {what} ({shown}) is due on {d.day} {d.strftime('%b')}.",
        "ask": f"Explain my {what}" if what == "dentist reminder" else f"Explain the {what}",
        "figure": {
            "label": f"{payee}, due {u['due_date']}",
            "value": amount,
            "unit": "CHF",
            "display": shown,
            "source_api": "upcoming-payments",
            "source_id": u.get("source_id") or u.get("id"),
        },
    }


def recipe_of(out: dict) -> str:
    m = re.match(r"R-([a-z_]+)\.", str((out.get("widget") or {}).get("recipe_id") or ""))
    return m.group(1) if m else ""


async def attach(out: dict, bank: Banking, today: date) -> None:
    triggered = {g.get("id") for g in out.get("guardrails", []) if g.get("triggered")}
    if out.get("pending_action") or triggered & REFUSED or recipe_of(out) not in RECIPES:
        return
    try:
        data = await bank.get(
            "/upcoming-payments", {"from": today.isoformat(), "to": (today + timedelta(days=DAYS)).isoformat()}
        )
    except Exception:  # noqa: BLE001 - the heads-up is optional
        return
    u = pick(data.get("items", []), today)
    if u:
        out["heads_up"] = card(u)
