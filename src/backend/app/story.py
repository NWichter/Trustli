
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

from . import amounts, analysis, categorize, payday, uispec
from .ledger import Ledger
from .recipes import RecipeError, Run, ph


STORES = re.compile(
    r"\b(which|what|at which|in which|welche\w*|in welche\w*)\s+(?:[\w-]+\s+){0,2}?(stores?|shops?|supermarkets?|merchants?|places?|retailers?|läden|laden|geschäfte\w*|händler\w*|supermärkte\w*)\b"
    r"|\bwhere\b.{0,30}\b(shop(ped)?|buy|bought|get|einkauf\w*|eingekauft)\b"
    r"|\b(per|by|each|every|for each|pro)\s+(stores?|shops?|merchants?|supermarkets?|laden|geschäft|händler)\b"
    r"|\bhow much at each\b|\bwie viel\w*\s+(?:in|bei)\s+(?:jedem|welchem)\s+(laden|geschäft|supermarkt)\b",
    re.I,
)
SHOP_NOUN = re.compile(
    r"\b(stores?|shops?|supermarkets?|läden|laden|geschäfte?n?|supermärkte\w*|supermarkt)\b",
    re.I,
)


def store_category(q: str) -> str | None:
    """The category of a per-store question; a question about stores or shops without one means groceries."""
    cat = categorize.match_category(q or "")
    if (
        cat is None
        and SHOP_NOUN.search(q or "")
        and not re.search(r"\bonline\b", q or "", re.I)
    ):
        return "groceries"
    return cat


NEXT_MONTH = re.compile(
    r"\b(next month|coming month|nächsten monat|kommenden monat)\b", re.I
)
PROJECT = re.compile(
    r"\b(should|will|would|could|might|look|plan\w*|project\w*|expect\w*|forecast|aussehen|sollte|wird|erwart\w*)\b",
    re.I,
)
SPENDING_WORD = re.compile(
    r"\b(spend\w*|spent|ausgaben|budget|money|geld|costs?)\b", re.I
)
BILL_REF = re.compile(
    r"\b(pay|cover|afford|zahlen|bezahlen)\s+(for\s+)?(this|that|it|the bill|the dentist|the reminder|the invoice|das|die rechnung)\b",
    re.I,
)
SAVE_WORD = re.compile(r"\b(save|saving|sparen|einsparen|cut)\b", re.I)
SPENT = re.compile(r"(spen[dt]|spending|ausgegeben|ausgaben)", re.I)
THIS_MONTH = re.compile(
    r"\b(this month|diesen monat|im aktuellen monat|so far this month)\b", re.I
)
LAST_MONTH = re.compile(r"\b(last month|letzten monat|im vormonat)\b", re.I)
BILL_WORDS = re.compile(r"zahnarzt|dentist|mahnung|reminder|rechnung|invoice", re.I)
LABEL_TO_CAT = {v.lower(): k for k, v in categorize.CATEGORY_LABELS.items()}
LABEL_TO_CAT.update(
    {
        "restaurants": "restaurants_going_out",
        "food": "groceries",
        "shopping": "online_shopping",
    }
)
OPTION_PICK = re.compile(
    r"^\W*(?:(?:ok(?:ay)?|yes|then)\W+)?(?:show me|look at|let'?s look at|open|choose|pick|i(?:'ll| will)? (?:take|choose|pick)|i choose|i pick)?\s*"
    r"(?:the\s+)?(?:option\s+)?(?P<label>[a-z][a-z &]{2,40}?)(?:\s+option)?\s*[.!]?\s*$",
    re.I,
)


def wants_stores(q: str) -> bool:
    return (
        bool(STORES.search(q or "")) and store_category(q or "") is not None
    )


def wants_next_month(q: str) -> bool:
    t = q or ""
    return bool(
        NEXT_MONTH.search(t) and PROJECT.search(t) and SPENDING_WORD.search(t)
    ) and not re.search(r"\b(spent|ausgegeben)\b", t, re.I)


NEXT_MONTHS = re.compile(
    r"\b(next|coming)\s+(\d+\s+|few\s+)?months?\b|\b(nächsten|kommenden)\s+(\d+\s+|paar\s+)?monat(e|s)?\b",
    re.I,
)
FLOW_WORD = re.compile(
    r"\b(flow|sankey|fluss\w*|overview|übersicht|income and (spending|expenses|expenditures?)|einnahmen und ausgaben)\b",
    re.I,
)


def wants_next_month_flow(q: str) -> bool:
    t = q or ""
    return bool(NEXT_MONTHS.search(t) and FLOW_WORD.search(t)) and not re.search(
        r"\b(spent|ausgegeben)\b", t, re.I
    )


def option_category(q: str) -> str | None:
    m = OPTION_PICK.match(q or "")
    if not m:
        return None
    return LABEL_TO_CAT.get(m.group("label").strip().lower())


def route(q: str) -> tuple[str, dict] | None:
    t = q or ""
    if len(t) > 300:
        return None
    if wants_stores(t):
        period = (
            "this_month"
            if THIS_MONTH.search(t)
            else "last_month"
            if LAST_MONTH.search(t)
            else "last_3_months"
        )
        return "merchants_in_category", {
            "category": store_category(t),
            "period": period,
        }
    if (
        THIS_MONTH.search(t)
        and SPENT.search(t)
        and not re.search(r"online|shop|store|category|categor", t, re.I)
    ):
        return "spending_by_month", {"months": 6, "to_date": True}
    if wants_next_month_flow(t):
        many = re.search(r"\b(next|coming|nächsten|kommenden)\s+(\d+\s+|few\s+|paar\s+)?(months|monate)\b", t, re.I)
        return "month_plan", {"flow": True, **({"months": 3} if many else {})}
    if wants_next_month(t):
        return "month_plan", {}
    if BILL_REF.search(t) and SAVE_WORD.search(t):
        return "savings_ideas", {"bill": True}
    return None




def _period(params: dict, today: date) -> tuple[str, str, str]:
    p = params.get("period") or "last_3_months"
    if p == "this_month":
        return today.replace(day=1).isoformat(), today.isoformat(), "this_month"
    if p == "last_month":
        s, e = analysis.last_month(today)
        return s, e, "last_month"
    s, e = analysis.months_back(today, 3)
    return s, e, "last_3_months"


def _span(start: str, end: str) -> str:
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    if (s.year, s.month) == (e.year, e.month):
        return f"{payday.month_name(s)} {s.year}"
    return f"{payday.month_name(s)} to {payday.month_name(e)} {e.year}"


def store_name(row: dict) -> str:
    name = (row.get("counterparty") or "").strip()
    if not name:
        words = re.sub(
            r"(?i)kartenzahlung|debit|mastercard|visa|\d[\d.:/]*",
            " ",
            row.get("text") or "",
        ).split()
        name = " ".join(words[:2])
    name = re.sub(r"\s{2,}", " ", name)[:40] or "Unknown"
    return name.title() if name.isupper() else name


def _ids(rows: list[dict]) -> list[str]:
    return list(dict.fromkeys(r["id"] for r in rows if r.get("id")))


def _chf(v: float) -> str:
    return f"CHF {v:,.2f}".replace(",", "'")




async def merchants_in_category(run: Run, params: dict) -> Ledger:
    cat = (
        params.get("category")
        or categorize.match_category(str(params.get("question") or ""))
        or "groceries"
    )
    if cat not in categorize.CATEGORY_LABELS:
        raise RecipeError("unknown category")
    start, end, period = _period(params, run.today)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    rows = categorize.file_rows(purchases, run.ctx.customer_id)["groups"].get(cat, [])
    label = categorize.category_label(cat)
    span = _span(start, end)
    led = run.ledger
    if not rows:
        f0 = led.add_figure(f"{label}, {start} to {end}", 0.0, "CHF")
        return run.finish(
            "merchants_in_category",
            {"category": cat, "period": period},
            f"I found no {label.lower()} purchases in {span} ({ph(f0)}).",
            uispec.stack(uispec.kpi(label, f0)),
            [],
            count=0,
        )
    stores: dict[str, list[dict]] = defaultdict(list)
    names: dict[str, str] = {}
    for r in rows:
        n = store_name(r)
        stores[n.lower()].append(r)
        names.setdefault(n.lower(), n)
    ranked = sorted(stores.items(), key=lambda kv: -analysis.sum_abs(kv[1]))
    total = led.add_figure(
        f"{label}, {start} to {end}", analysis.sum_abs(rows), "CHF", _ids(rows)
    )
    f_n = led.add_figure(
        f"Stores with {label.lower()} purchases, {start} to {end}",
        len(ranked),
        "count",
        _ids(rows),
    )
    points, table_rows, top = [], [], []
    for key, rs in ranked[:12]:
        name = names[key]
        fid = led.add_figure(
            f"{label} at {name}, {start} to {end}",
            analysis.sum_abs(rs),
            "CHF",
            _ids(rs),
        )
        fc = led.add_figure(
            f"Purchases at {name}, {start} to {end}", len(rs), "count", _ids(rs)
        )
        points.append({"label": name, "fig": fid, "booking_ids": _ids(rs)})
        table_rows.append(
            {"cells": [name, {"fig": fc}, {"fig": fid}], "booking_ids": _ids(rs)}
        )
        top.append((name, fid, fc))
    rest = [r for _, rs in ranked[12:] for r in rs]
    if rest:
        fr = led.add_figure(
            f"{label} at other stores, {start} to {end}",
            analysis.sum_abs(rest),
            "CHF",
            _ids(rest),
        )
        points.append({"label": "Other stores", "fig": fr, "booking_ids": _ids(rest)})
    first = top[0]
    lead = f"In {span} you spent {ph(total)} on {label.lower()} at {ph(f_n)} stores; the most at {first[0]} with {ph(first[1])} ({ph(first[2])} purchases)."
    if len(top) >= 3:
        lead += " Next: " + ", ".join(f"{n} {ph(f)}" for n, f, _ in top[1:3]) + "."
    elif len(top) == 2:
        lead += f" Then {top[1][0]} with {ph(top[1][1])}."
    spec = uispec.stack(
        uispec.chart("bar", f"{label} per store, {span}", points),
        uispec.kpi(f"{label}, {span}", total),
        uispec.table(["Store", "Purchases", "CHF"], table_rows),
    )
    run.ledger.fixed_text = True
    return run.finish(
        "merchants_in_category", {"category": cat, "period": period}, lead, spec, rows
    )




def _active_goals(customer_id: str, today: date) -> list[dict]:
    from . import planner

    out = []
    for g in planner.stored_goals(customer_id):
        try:
            by = date.fromisoformat(str(g.get("by"))[:10])
            monthly = float(g.get("monthly") or 0)
            target = float(g.get("target") or 0)
        except (TypeError, ValueError):
            continue
        if by > today and monthly > 0:
            out.append(
                {
                    **g,
                    "by_date": by,
                    "monthly": round(monthly, 2),
                    "target": round(target, 2),
                }
            )
    return out


def _sched_row(p: dict, account: str) -> dict:
    payee, _, purpose = (p.get("description") or "").partition(": ")
    return {
        "id": "",
        "date": p["date"],
        "text": p.get("description") or "",
        "counterparty": payee,
        "amount": -abs(float(p["amount"])),
        "type": "standing_order",
        "account": account,
        "cp_iban": "",
        "standing_order_id": "",
        "source": "booking",
        "channel": "",
    }


async def next_month_plan(run: Run, params: dict) -> Ledger:
    from . import planner

    today = run.today
    first = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    mname = f"{payday.month_name(first)} {first.year}"
    months = 6
    start, end = analysis.months_back(today, months)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    cid = run.ctx.customer_id
    keys = []
    y, m = int(start[:4]), int(start[5:7])
    for _ in range(months):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    per: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    rows_of: dict[str, list[dict]] = defaultdict(list)
    for r in purchases:
        res = categorize.categorize(r, cid)
        cat = res.category if res else "other"
        if cat in ("income_salary", "income_other", "savings_transfers"):
            continue
        per[cat][r["date"][:7]] += abs(r["amount"])
        rows_of[cat].append(r)
    usual = {
        c: round(float(median([per[c].get(k, 0.0) for k in keys])), 2) for c in per
    }
    main = payday.main_account(run.ctx)
    if not main:
        raise RecipeError("no account")
    prev = await run.bank.get(
        f"/accounts/{main['account_id']}/balance-preview", {"to": last.isoformat()}
    )
    sched_pts = [
        p
        for p in prev.get("points", [])
        if first.isoformat() <= p["date"] <= last.isoformat() and float(p["amount"]) < 0
    ]
    sched: dict[str, list[dict]] = defaultdict(list)
    for p in sched_pts:
        res = categorize.categorize(_sched_row(p, main["account_id"]), cid)
        sched[res.category if res else "other"].append(p)
    saved = planner.stored_plan(cid) or {}
    plan_amounts: dict[str, float] = {}
    for it in (saved.get("params") or {}).get("items") or []:
        cats = amounts.topic_categories(str(it.get("key") or ""))
        if (
            len(cats) == 1
            and cats[0] in categorize.CATEGORY_LABELS
            and isinstance(it.get("amount"), (int, float))
        ):
            plan_amounts[cats[0]] = round(float(it["amount"]), 2)
    led = run.ledger
    span = f"{payday.month_name(date.fromisoformat(start))} to {payday.month_name(date.fromisoformat(end))} {end[:4]}"
    lines = []
    for cat in set(usual) | set(sched):
        u = usual.get(cat, 0.0)
        s = round(sum(abs(float(p["amount"])) for p in sched.get(cat, [])), 2)
        if cat in plan_amounts:
            nxt, how = plan_amounts[cat], "your saved plan"
        elif s and s >= u:
            nxt, how = s, "scheduled"
        elif s:
            nxt, how = round(u, 2), "usual month"
        else:
            nxt, how = u, "usual month"
        if u < 1 and nxt < 1:
            continue
        lines.append(
            {
                "cat": cat,
                "usual": u,
                "next": nxt,
                "how": how,
                "sched": sched.get(cat, []),
            }
        )
    lines.sort(key=lambda ln: -max(ln["next"], ln["usual"]))
    goals = _active_goals(cid, today)
    groups, table_rows = [], []
    legend = ["Usual month", f"{payday.month_name(first)[:3]} plan"]
    for ln in lines[:9]:
        lab = categorize.category_label(ln["cat"])
        fu = led.add_figure(
            f"Usual month, {lab}: median of {span}",
            ln["usual"],
            "CHF",
            _ids(rows_of.get(ln["cat"], [])),
        )
        if ln["how"] == "scheduled":
            fn = led.add_figure(
                f"{mname} plan, {lab}: payments scheduled ("
                + "; ".join(
                    payday.point_label(p.get("description") or "", 30)
                    for p in ln["sched"][:3]
                )
                + ")",
                ln["next"],
                "CHF",
                source_api="balance-preview",
            )
        elif ln["how"] == "your saved plan":
            fn = led.add_figure(
                f"{mname} plan, {lab}: from your saved plan", ln["next"], "CHF"
            )
        else:
            fn = led.add_figure(
                f"{mname} plan, {lab}: assumed like your usual month (median of {span})",
                ln["next"],
                "CHF",
                _ids(rows_of.get(ln["cat"], [])),
            )
        ln["fu"], ln["fn"] = fu, fn
        groups.append(
            {
                "label": lab,
                "bars": [
                    {
                        "label": legend[0],
                        "flat": f"{lab} usual",
                        "fig": fu,
                        "booking_ids": _ids(rows_of.get(ln["cat"], [])),
                    },
                    {
                        "label": legend[1],
                        "flat": f"{lab} {payday.month_name(first)}",
                        "fig": fn,
                        "booking_ids": [],
                    },
                ],
            }
        )
        note = {
            "scheduled": "scheduled",
            "your saved plan": "your plan",
            "usual month": "like a usual month",
        }[ln["how"]]
        table_rows.append(
            {
                "cells": [uispec.cell(lab, note), {"fig": fu}, {"fig": fn}],
                "booking_ids": _ids(rows_of.get(ln["cat"], [])),
            }
        )
    other = lines[9:]
    other_fn = None
    if other:
        ou, on = (
            round(sum(x["usual"] for x in other), 2),
            round(sum(x["next"] for x in other), 2),
        )
        fu = led.add_figure(
            f"Usual month, other categories: medians of {span}", ou, "CHF"
        )
        fn = led.add_figure(f"{mname} plan, other categories", on, "CHF")
        other_fn = fn
        table_rows.append(
            {
                "cells": [uispec.cell("Other categories"), {"fig": fu}, {"fig": fn}],
                "booking_ids": [],
            }
        )
    goal_figs = []
    for g in goals:
        name = str(g.get("name") or "Goal")[:40]
        fz = led.add_figure(f"Usual month, {name}: not saved before", 0.0, "CHF")
        fg = led.add_figure(
            f"{mname} plan, {name}: your goal {_chf(g['target'])} by {g['by_date'].isoformat()}, per month",
            g["monthly"],
            "CHF",
            source_api="your goal",
        )
        goal_figs.append((name, fg, g))
        groups.append(
            {
                "label": f"{name} (goal)",
                "bars": [
                    {
                        "label": legend[0],
                        "flat": f"{name} usual",
                        "fig": fz,
                        "booking_ids": [],
                    },
                    {
                        "label": legend[1],
                        "flat": f"{name} {payday.month_name(first)}",
                        "fig": fg,
                        "booking_ids": [],
                    },
                ],
            }
        )
        table_rows.append(
            {
                "cells": [
                    uispec.cell(f"{name}", "your goal"),
                    {"fig": fz},
                    {"fig": fg},
                ],
                "booking_ids": [],
            }
        )
    usual_total = round(sum(x["usual"] for x in lines), 2)
    next_total = round(
        sum(x["next"] for x in lines) + sum(g["monthly"] for g in goals), 2
    )
    all_rows = [r for rs in rows_of.values() for r in rs]
    f_ut = led.add_figure(
        f"Usual month: sum of the category medians, {span}",
        usual_total,
        "CHF",
        _ids(all_rows),
    )
    f_nt = led.add_figure(f"{mname} plan: going out, goals included", next_total, "CHF")
    diff = round(next_total - usual_total, 2)
    f_d = led.add_figure(
        f"{mname} plan {'above' if diff >= 0 else 'below'} the usual month",
        abs(diff),
        "CHF",
    )
    table_rows.append(
        {"cells": ["Total", {"fig": f_ut}, {"fig": f_nt}], "booking_ids": []}
    )
    base = await planner.baseline(run)
    inc_rows = [r for inc in base.income for r in inc["rows"]]
    f_in = led.add_figure(
        f"Expected money in, {mname}: "
        + " and ".join(i["label"].lower() for i in base.income)
        + f" (median of {base.start[:7]} to {base.end[:7]})",
        base.income_total,
        "CHF",
        _ids(inc_rows),
    )
    left = round(base.income_total - next_total, 2)
    f_l = led.add_figure(
        f"{mname} plan: {'left' if left >= 0 else 'short'} after the planned spending",
        abs(left),
        "CHF",
    )
    sources = []
    for inc in base.income:
        fi = led.add_figure(
            f"Expected {mname}: {inc['label']} (median of {base.start[:7]} to {base.end[:7]})",
            inc["avg"],
            "CHF",
            _ids(inc["rows"]),
        )
        sources.append({"label": inc["label"], "fig": fi, "booking_ids": _ids(inc["rows"]), "tone": "in"})
    sinks = [
        {
            "label": categorize.category_label(ln["cat"]),
            "fig": ln["fn"],
            "booking_ids": _ids(rows_of.get(ln["cat"], [])),
            "tone": "topic",
        }
        for ln in lines[:9]
        if ln["next"] > 0
    ]
    if other_fn:
        sinks.append({"label": "Other categories", "fig": other_fn, "booking_ids": [], "tone": "topic"})
    for n, fg, g in goal_figs:
        sinks.append({"label": f"Goal: {n}", "fig": fg, "booking_ids": [], "tone": "goal"})
    if left >= 0:
        sinks.append({"label": "Left over", "fig": f_l, "booking_ids": [], "tone": "goal"})
    else:
        sources.append({"label": "Missing", "fig": f_l, "booking_ids": [], "tone": "gap"})
    flow_node = {
        "type": "flow",
        "title": f"{mname}: expected money in and planned spending (a plan, not booked data)",
        "sources": sources,
        "sinks": sinks,
    }
    more = "more" if diff >= 0 else "less"
    summary = f"Plan for {mname} (a projection, not booked): about {ph(f_nt)} going out, {ph(f_d)} {more} than your usual month ({ph(f_ut)})."
    if goal_figs:
        summary += (
            " It includes "
            + " and ".join(f"{ph(fg)} for {n}" for n, fg, _ in goal_figs)
            + "."
        )
    summary += f" With about {ph(f_in)} expected in, {ph(f_l)} would be {'left' if left >= 0 else 'missing'}."
    want_flow = bool(params.get("flow"))
    if want_flow and params.get("months", 1) > 1:
        summary += " Shown for the next month only; the months after look the same unless a scheduled payment or goal changes."
    bar_node = uispec.grouped_bar(f"{mname}: plan vs your usual month", groups, legend)
    spec = uispec.stack(
        *([flow_node] if want_flow else [bar_node]),
        uispec.kpi(f"{mname} plan: going out", f_nt),
        uispec.table(
            ["Category", "Usual month", f"{payday.month_name(first)} (plan)"],
            table_rows,
        ),
        uispec.callout(
            "info",
            f"A plan, not booked data: scheduled payments and your goals for {mname}; everything else is assumed like your usual month (median of {span}).",
        ),
        *([] if want_flow else [flow_node]),
    )
    led.fixed_text = True
    return run.finish("month_plan", {"flow": True} if want_flow else {}, summary, spec, all_rows + inc_rows)



GOAL_AMOUNTS = (100, 200, 300)


async def goal_ask(run: Run, params: dict) -> Ledger:
    name = str(params.get("label") or "").strip()[:40] or "your goal"
    led = run.ledger
    led.follow_up = {
        "id": f"goalamount:{name}"[:80],
        "text": "How much?",
        "chips": [
            {
                "label": f"CHF {a}",
                "ask": f"Save CHF {a} for {name}",
                "intent": "goal_date",
            }
            for a in GOAL_AMOUNTS
        ],
    }
    led.fixed_text = True
    out = run.finish(
        "goal_ask",
        {"label": name},
        f"A goal for {name}: how much would you like to save? Pick an amount or type your own.",
        uispec.stack(),
        [],
        count=0,
    )
    out.widget = out.spec = None
    out.widget_figs = []
    return out




async def save_option(run: Run, params: dict) -> Ledger:
    cat = params.get("category")
    if cat not in categorize.CATEGORY_LABELS:
        raise RecipeError("unknown category")
    months = 3
    start, end = analysis.months_back(run.today, months)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    rows = [
        r
        for r in purchases
        if (res := categorize.categorize(r, run.ctx.customer_id))
        and res.category == cat
    ]
    if not rows:
        raise RecipeError("no rows")
    label = categorize.category_label(cat)
    led = run.ledger
    span = _span(start, end)
    avg = round(analysis.sum_abs(rows) / months, 2)
    f_avg = led.add_figure(
        f"Average per month, {label}, {span}", avg, "CHF", _ids(rows)
    )
    f_cnt = led.add_figure(f"{label} bookings, {span}", len(rows), "count", _ids(rows))
    target = params.get("target")
    points = []
    for b in analysis.by_month(rows, start, end):
        fid = led.add_figure(
            f"{label}, {b['key']}", b["value"], "CHF", b["booking_ids"]
        )
        points.append({"label": b["key"], "fig": fid, "booking_ids": b["booking_ids"]})
    summary = (
        f"{label}: on average {ph(f_avg)} a month in {span} ({ph(f_cnt)} bookings)."
    )
    if isinstance(target, (int, float)) and 0 < target < avg:
        f_t = led.add_figure("Amount to free per month", float(target), "CHF")
        f_p = led.add_figure(
            f"{label}: share of the monthly average",
            round(target / avg * 100, 1),
            "%",
            _ids(rows),
        )
        summary += f" Freeing {ph(f_t)} a month would mean {ph(f_p)} less."
    spec = uispec.stack(
        uispec.chart("bar", f"{label} per month", points),
        uispec.kpi(f"{label} per month", f_avg),
    )
    led.fixed_text = True
    return run.finish(
        "save_option",
        {"category": cat, **({"target": target} if target else {})},
        summary,
        spec,
        rows,
    )


async def open_bill(run: Run) -> tuple[dict, float, str] | None:
    st = await payday.state(run.bank, run.ctx, run.today)
    if not st:
        return None
    for p in st.points:
        if BILL_WORDS.search(p.get("description") or "") and float(p["amount"]) < 0:
            payee = (p.get("description") or "").split(":")[0].strip()
            return p, abs(float(p["amount"])), payee
    return None


RECIPES = {
    "merchants_in_category": merchants_in_category,
    "month_plan": next_month_plan,
    "goal_ask": goal_ask,
    "save_option": save_option,
}
TITLES = {
    "merchants_in_category": "Spending per store",
    "month_plan": "Next month: plan vs usual",
    "goal_ask": "New goal",
    "save_option": "Saving option",
}
CATALOG = {
    "merchants_in_category": (
        "at which stores, shops or merchants did I buy within one category (groceries, restaurants, ...) and how much at each: spending per store, bar chart",
        "category, period=this_month|last_month|last_3_months (default last_3_months)",
    ),
}
RECIPE_PARAMS = {
    "merchants_in_category": {"category", "period"},
    "month_plan": {"flow", "months"},
    "goal_ask": set(),
    "save_option": set(),
}


OFFERED = re.compile(r"\bto free\b|pick one to look at|so würden", re.I)


def target_of(text: str) -> float | None:
    m = re.search(r"\bto free (?:CHF\s*)?([\d'’]+(?:\.\d+)?)", text or "", re.I)
    if not m:
        return None
    try:
        return float(re.sub(r"['’]", "", m.group(1)))
    except ValueError:
        return None
