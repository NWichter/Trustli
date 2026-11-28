
from __future__ import annotations

import re
from datetime import date, timedelta

from . import analysis, categorize, planner, uispec
from .ledger import Ledger

ASK = re.compile(r"\bnext month\b|\bcoming month\b|\bnächste[nm]? monat\b|\bkommende[nm]? monat\b", re.I)
ABOUT = re.compile(r"spend|plan|look|budget|chart|diagram|ausgaben|aussehen|planen", re.I)
NOT_THIS = re.compile(r"\bsave\b|\bspar|\blast\b|\breicht\b|\buntil\b|\d{2,}", re.I)


def wants(q: str) -> bool:
    return bool(ASK.search(q or "") and ABOUT.search(q or "") and not NOT_THIS.search(q or ""))


def ph(fid: str) -> str:
    return "{{" + fid + "}}"


def month_after(d: date) -> tuple[date, date]:
    first = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
    return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)


async def next_month_plan(run, params: dict) -> Ledger:
    from .recipes import FIXED_CATEGORIES

    start, end = analysis.months_back(run.today, 3)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    led = run.ledger
    points = []
    for g in analysis.by_month(purchases, start, end):
        fid = led.add_figure(f"Spending {g['key']}", g["value"], "CHF", g["booking_ids"])
        points.append({"label": g["key"], "fig": fid, "booking_ids": g["booking_ids"]})
    f_avg = led.add_figure(
        f"Average spending per month, {start[:7]} to {end[:7]}",
        round(analysis.sum_abs(purchases) / 3, 2),
        "CHF",
        [r["id"] for r in purchases],
    )

    nm_start, nm_end = month_after(run.today)
    data = await run.bank.get("/upcoming-payments", {"from": nm_start.isoformat(), "to": nm_end.isoformat()})
    due = [p for p in data.get("items", []) if nm_start.isoformat() <= (p.get("due_date") or "") <= nm_end.isoformat()]
    due_sum = round(sum(abs(float(p.get("amount_chf", p.get("amount", 0)))) for p in due), 2)
    everyday = [r for r in purchases if (c := categorize.categorize(r, run.ctx.customer_id)) is None or c.category not in FIXED_CATEGORIES]
    every_avg = round(analysis.sum_abs(everyday) / 3, 2)
    goals = [g for g in planner.stored_goals(run.ctx.customer_id) if (g.get("monthly") or 0) > 0]

    f_due = led.add_figure(f"Payments already due {nm_start:%B %Y}", due_sum, "CHF", source_api="upcoming-payments")
    f_every = led.add_figure(
        f"Usual everyday spending per month (without rent, insurance, taxes, utilities), {start[:7]} to {end[:7]}",
        every_avg,
        "CHF",
        [r["id"] for r in everyday],
    )
    rows = [
        {"cells": [run.t("Payments already due", "Bereits fällige Zahlungen"), {"fig": f_due}], "booking_ids": []},
        {"cells": [run.t("Usual everyday spending", "Übliche Alltagsausgaben"), {"fig": f_every}], "booking_ids": [r["id"] for r in everyday]},
    ]
    goal_parts = []
    plan = due_sum + every_avg
    for g in goals:
        fg = led.add_figure(f"Saving for {g['name']} per month (your goal)", round(float(g["monthly"]), 2), "CHF", source_api="goals")
        plan += float(g["monthly"])
        rows.append({"cells": [run.t(f"Saving: {g['name']}", f"Sparen: {g['name']}"), {"fig": fg}], "booking_ids": []})
        goal_parts.append(run.t(f"{ph(fg)} for your goal {g['name']}", f"{ph(fg)} für Ihr Ziel {g['name']}"))
    plan = round(plan, 2)
    label = run.t(f"{nm_start:%B} (plan)", f"{nm_start:%m.%Y} (Plan)")
    f_plan = led.add_figure(f"Plan for {nm_start:%B %Y}: payments due, usual everyday spending and goal savings", plan, "CHF", source_api="plan")
    avg = round(analysis.sum_abs(purchases) / 3, 2)
    f_diff = led.add_figure(f"Plan {nm_start:%B %Y} against the 3-month average", round(abs(plan - avg), 2), "CHF", source_api="plan")
    points.append({"label": label, "fig": f_plan, "booking_ids": []})

    chart = uispec.chart("bar", run.t("Spending per month and your plan", "Ausgaben pro Monat und Ihr Plan"), points)
    chart["series"][-1]["scenario"] = True
    rows.append({"cells": [run.t("Total plan", "Plan gesamt"), {"fig": f_plan}], "booking_ids": []})
    spec = uispec.stack(chart, uispec.table([run.t("Next month", "Nächster Monat"), run.t("Amount", "Betrag")], rows))

    more = plan >= avg
    goals_en = (" and " + ", ".join(goal_parts)) if goal_parts else ""
    summary = run.t(
        f"Your plan for {nm_start:%B} comes to {ph(f_plan)}: {ph(f_due)} in payments already due, about {ph(f_every)} for everyday spending{goals_en}. "
        f"That is {ph(f_diff)} {'more' if more else 'less'} than your average of {ph(f_avg)} over {start[:7]} to {end[:7]}. "
        "This is your own plan from your own bookings, not a forecast.",
        f"Ihr Plan für {nm_start:%m.%Y} ergibt {ph(f_plan)}: {ph(f_due)} bereits fällige Zahlungen, etwa {ph(f_every)} für den Alltag"
        + ((" und " + ", ".join(goal_parts)) if goal_parts else "")
        + f". Das sind {ph(f_diff)} {'mehr' if more else 'weniger'} als Ihr Durchschnitt von {ph(f_avg)} ({start[:7]} bis {end[:7]}). "
        "Das ist Ihr eigener Plan aus Ihren Buchungen, keine Prognose.",
    )
    led.fixed_text = True
    led.must_use = [f_plan, f_due, f_every]
    return run.finish("next_month_plan", {}, summary, spec, purchases)


RECIPES = {"next_month_plan": next_month_plan}
TITLES = {"next_month_plan": "Next month plan"}
CATALOG = {
    "next_month_plan": (
        "how will my spending look next month, plan for next month: last 3 full months as spent plus next month from payments already due, usual everyday spending and the monthly savings of her goals",
        "",
    )
}
RECIPE_PARAMS = {"next_month_plan": set()}
