
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from . import analysis, guardrails, recipes, settings, uispec, watches
from .banking import Banking, BankingError

RULES = {
    "spending_by_month": "Sum of debits per calendar month, without transfers to your own accounts and card settlements.",
    "spending_by_category": "Sum of debits per category using fixed keyword rules, without own transfers and card settlements.",
    "online_shops": "Sum of purchases at known online shops and marketplaces in the period, minus refunds.",
    "upcoming": "Open payment orders, reminders and standing orders due in the period, sorted by due date.",
    "rent_check": "Rent standing orders matched to the debit bookings of each month; a month counts as paid when a matching booking exists.",
    "cash_until_salary": "Current balance minus the payments due before the next expected salary credit.",
    "credit_check": "Looks for a matching credit booking this month and compares it with the usual amount and day.",
    "loan_interest": "Sum of the interest bookings of the mortgage accounts in the chosen year.",
    "loans_overview": "Lists each mortgage tranche with amount, rate and maturity as stored by the bank.",
    "rate_scenario": "Interest per tranche recalculated with the reference rate raised by the chosen number of points.",
    "topics_and_goals": "Money in and spending per topic (fixed category rules) averaged over the chosen months, set against the goals on your savings accounts and in your memory.",
    "scenario_working_hours": "Net salary scaled to the chosen percentage, fixed costs and everyday spending from the last three months; taxes and social contributions are not recalculated.",
    "scenario_canton_move": "Your own tax payments per year from your bookings; no tax rates are estimated.",
    "price_increases": "Compares the latest amount of each recurring payment with the previous one and lists increases.",
}
ALERTS_RULE = "Each alert rule is a fixed condition checked against your latest bookings and balances, never a model's opinion."
REFRESH = (
    "Refreshes from your bookings without the model, every time the dashboard opens."
)


class ExplainError(Exception):
    pass


def _call(name: str, params: dict) -> str:
    args = ", ".join(f"{k}={v}" for k, v in sorted(params.items()))
    return f"run_recipe({name}{', ' + args if args else ''})"


def _plan_text(name: str, params: dict) -> str:
    title = recipes.TITLES.get(name, name).lower()
    bits = []
    if params.get("months"):
        bits.append(f"the last {params['months']} months")
    if params.get("days"):
        bits.append(f"the next {params['days']} days")
    if params.get("period"):
        bits.append(str(params["period"]).replace("_", " "))
    if params.get("year"):
        bits.append(str(params["year"]))
    return f"Apertus chose the ready-made '{title}' recipe" + (
        f" for {', '.join(bits)}." if bits else "."
    )


def _window(name: str, params: dict, today: date) -> tuple[str, str] | None:
    if name == "spending_by_month":
        return analysis.months_back(today, recipes._int(params.get("months"), 6, 1, 24))
    if name in ("online_shops", "spending_by_category"):
        return recipes._window(params, today)
    if name == "rent_check":
        months = recipes._int(params.get("months"), 3, 1, 24)
        return analysis.same_day_back(today, months).isoformat(), (
            today - timedelta(days=1)
        ).isoformat()
    if name == "upcoming":
        return today.isoformat(), (
            today + timedelta(days=recipes._int(params.get("days"), 30, 1, 120))
        ).isoformat()
    return None


def _fmt_day(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d.%m.%Y")


def _model() -> dict:
    return {
        "name": "Apertus 8B",
        "role": "Plans which recipe to run and words the answer. It never calculates and never sees more data than the recipe returns.",
    }


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _account_names(ctx: analysis.Context) -> list[str]:
    return [n for a in ctx.accounts if (n := a.get("name") or a.get("iban"))]


async def stored_widget_prompt(bank: Banking, marker: str) -> str | None:
    try:
        for d in (await bank.get("/dashboards")).get("items", []):
            ws = d.get("widgets")
            if ws is None:
                ws = (
                    await bank.get(
                        f"/dashboards/{d.get('dashboard_id') or d.get('id')}"
                    )
                ).get("widgets", [])
            for w in ws:
                c = w.get("custom") or {}
                if marker in str((c.get("refresh") or {}).get("url", "")) and c.get(
                    "prompt"
                ):
                    return str(c["prompt"])
    except BankingError:
        return None
    return None


def _result_text(spec: dict | None) -> str:
    node = uispec.primary(spec or {}) if spec else None
    kinds = {
        "bar": "bar chart",
        "line": "line chart",
        "donut": "donut chart",
        "table": "table",
        "checklist": "checklist",
        "kpi": "single figure",
    }
    shown = kinds.get((node or {}).get("type"), "widget")
    points = len(
        (node or {}).get("series")
        or (node or {}).get("rows")
        or (node or {}).get("items")
        or []
    )
    return (
        f"A {shown}"
        + (f" with {points} entries" if points else "")
        + ". Every number links back to its bookings."
    )


async def recipe_widget(
    bank: Banking, customer_id: str, recipe_id: str, today: date
) -> dict:
    try:
        name, params = recipes.parse_id(recipe_id, customer_id)
    except recipes.RecipeError as exc:
        raise ExplainError(str(exc)) from exc
    led = await recipes.run_recipe(name, params, bank, today)
    kept = (led.recipe or {}).get("params", params)
    ids = list((led.based_on or {}).get("booking_ids", []))
    bookings = [i for i in ids if str(i).startswith("BK-")]
    count = (led.based_on or {}).get("count", len(ids))
    win = _window(name, kept, today)
    ctx = await analysis.load_context(bank)
    return {
        "kind": "recipe",
        "title": recipes.TITLES.get(name, "TrustRoom widget"),
        "question": await stored_widget_prompt(bank, recipe_id),
        "planned": {"call": _call(name, kept), "text": _plan_text(name, kept)},
        "data": {
            "accounts": _account_names(ctx),
            "period": {
                "from": win[0],
                "to": win[1],
                "text": f"{_fmt_day(win[0])} to {_fmt_day(win[1])}",
            }
            if win
            else None,
            "bookings": count,
            "card_purchases": (len(ids) - len(bookings)) or None,
            "booking_ids": bookings[:200],
            "movements_path": (led.based_on or {}).get("movements_path"),
        },
        "rule": RULES.get(
            name, "Fixed rules in code compute every number from your bookings."
        ),
        "result": _result_text(led.spec),
        "model": _model(),
        "guardrails": [g["label"] for g in guardrails.ACTIVE],
        "updated_at": _now(),
        "data_as_of": today.isoformat(),
        "refresh": REFRESH,
    }


async def alerts_widget(bank: Banking, customer_id: str, today: date) -> dict:
    results = await watches.check_all(customer_id, bank, today)
    rules = list(dict.fromkeys(r["description"] for r in results))
    ctx = await analysis.load_context(bank)
    n = len(rules)
    return {
        "kind": "alerts",
        "title": watches.ALERTS_TITLE,
        "question": watches.ALERTS_PROMPT,
        "planned": {
            "call": "pin_alerts_widget()",
            "text": "Apertus recognised the request and prepared the alerts widget for you to confirm.",
        },
        "data": {
            "accounts": _account_names(ctx),
            "period": None,
            "bookings": None,
            "card_purchases": None,
            "booking_ids": [],
            "movements_path": None,
            "rules": rules,
        },
        "rule": ALERTS_RULE,
        "result": f"A table with {n} alert{'s' if n != 1 else ''}, triggered ones first."
        if n
        else "A table that stays empty until you set an alert.",
        "model": _model(),
        "guardrails": [g["label"] for g in guardrails.ACTIVE],
        "updated_at": _now(),
        "data_as_of": today.isoformat(),
        "refresh": REFRESH,
    }
