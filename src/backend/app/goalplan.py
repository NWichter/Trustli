
from __future__ import annotations

import re

from . import lifeplan, planner, recipes, uispec
from .ledger import Ledger
from .recipes import Run, ph


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if 0 <= f <= 10_000_000 else None


def _name(v, limit: int = 40) -> str:
    return re.sub(r"[^\w .,'&()+-]", "", str(v or ""))[:limit].strip()


def params(plan: dict) -> dict:
    goal, lines = None, []
    for ln in (plan.get("lines") or [])[:30]:
        v = _num(ln.get("amount"))
        if v is None:
            continue
        label = _name(ln.get("label")) or _name(ln.get("key"))
        if ln.get("kind") == "goal" or ln.get("key") == "goal":
            goal = {"name": label, "monthly": round(v, 2)}
        elif ln.get("kind") in ("planned", "usual"):
            lines.append({"label": label, "amount": round(v, 2)})
    return {"goal": goal, "lines": lines[:12]} if goal else {}


def how_text(p: dict) -> str:
    g = p.get("goal") or {}
    fmt = lambda v: f"CHF {v:,.0f}".replace(",", "'")  # noqa: E731
    parts = ", ".join(
        f"{ln['label']} {fmt(ln['amount'])}" for ln in (p.get("lines") or [])[:4]
    )
    return f"{fmt(g.get('monthly', 0))} a month for {g.get('name', 'the goal')}" + (
        f"; you plan {parts}" if parts else ""
    )


def store(customer_id: str, p: dict) -> None:
    g = p.get("goal")
    if not g:
        return
    old = next(
        (x for x in planner.stored_goals(customer_id) if x.get("name") == g["name"]), {}
    )
    planner.store_goal(
        customer_id,
        {
            "name": g["name"],
            "target": old.get("target") or 0.0,
            "by": old.get("by"),
            "monthly": g["monthly"],
            "account_id": old.get("account_id"),
            "plan": how_text(p)[:90],
        },
    )


async def goal_progress(run: Run, p: dict) -> Ledger:
    led = run.ledger
    g = p.get("goal") or {}
    name = _name(g.get("name")) or run.t("My goal", "Mein Ziel")
    monthly = _num(g.get("monthly")) or 0.0
    target, saved, saved_src = None, None, None
    try:
        goals, _ = await lifeplan.collect_goals(run)
    except Exception:  # noqa: BLE001 - the plan still shows
        goals = []
    low = name.lower()
    match = next(
        (
            x
            for x in goals
            if lifeplan.plain(x["name"]).lower() in low
            or low in lifeplan.plain(x["name"]).lower()
        ),
        None,
    )
    stored = next(
        (
            x
            for x in planner.stored_goals(run.ctx.customer_id)
            if x.get("name") == g.get("name")
        ),
        None,
    )
    if match:
        target = match["target"]
        if match["source"] == "account":
            saved, saved_src = match["balance"], match["account"]
    elif stored and stored.get("target"):
        target = float(stored["target"])
    if stored and stored.get("account_id") and saved is None:
        acct = next(
            (
                a
                for a in run.ctx.accounts
                if a.get("account_id") == stored["account_id"]
            ),
            None,
        )
        if acct:
            saved = float(
                acct.get("current_balance_chf", acct.get("current_balance", 0)) or 0
            )
            saved_src = acct.get("name")
    f_m = led.add_figure(
        run.t(f"Your plan: {name} per month", f"Ihr Plan: {name} pro Monat"),
        monthly,
        "CHF",
    )
    kids: list[dict] = []
    points: list[dict] = [
        {"label": run.t("Your plan per month", "Ihr Plan pro Monat"), "fig": f_m}
    ]
    if saved is not None:
        f_s = led.add_figure(
            run.t(f"Saved for {name}: {saved_src}", f"Gespart für {name}: {saved_src}"),
            saved,
            "CHF",
            source_api="accounts",
        )
        points.insert(0, {"label": run.t("Saved so far", "Bisher gespart"), "fig": f_s})
    f_t = None
    if target:
        f_t = led.add_figure(
            run.t(f"Goal {name}", f"Ziel {name}"),
            target,
            "CHF",
            source_api="accounts"
            if match and match["source"] == "account"
            else "memory",
        )
        if saved is not None:
            f_r = led.add_figure(
                run.t(f"Still to save for {name}", f"Noch zu sparen für {name}"),
                max(target - saved, 0.0),
                "CHF",
            )
            points.insert(
                1, {"label": run.t("Still to save", "Noch zu sparen"), "fig": f_r}
            )
            kids.append(
                {"type": "progress", "label": name, "fig_value": f_s, "fig_target": f_t}
            )
    rows = [
        {
            "cells": [
                uispec.cell(ln["label"]),
                {
                    "fig": led.add_figure(
                        run.t(f"Your plan: {ln['label']}", f"Ihr Plan: {ln['label']}"),
                        ln["amount"],
                        "CHF",
                    )
                },
            ]
        }
        for ln in (p.get("lines") or [])[:12]
        if _num(ln.get("amount")) is not None
    ]
    title = run.t(f"{name}: my plan", f"{name}: mein Plan")
    kids.insert(0, uispec.chart("bar", title, points))
    if rows:
        kids.append(
            uispec.table(
                [
                    run.t("How I want to save", "So will ich sparen"),
                    run.t("Per month", "Pro Monat"),
                ],
                rows,
            )
        )
    kids.append(
        uispec.callout(
            "info",
            run.t(
                "Your plan is your own choice; saved amounts come from your account and refresh on the dashboard.",
                "Ihr Plan ist Ihre eigene Wahl; gesparte Beträge kommen von Ihrem Konto und werden im Dashboard aktualisiert.",
            ),
        )
    )
    if saved is not None and f_t:
        summary = run.t(
            f"{name}: {ph(f_s)} saved of {ph(f_t)}, with your plan of {ph(f_m)} a month.",
            f"{name}: {ph(f_s)} von {ph(f_t)} gespart, mit Ihrem Plan von {ph(f_m)} pro Monat.",
        )
    else:
        summary = run.t(
            f"{name}: your plan is {ph(f_m)} a month.",
            f"{name}: Ihr Plan sind {ph(f_m)} pro Monat.",
        )
    led.fixed_text = True
    return run.finish("goal_progress", p, summary, uispec.stack(*kids), [])


recipes.RECIPES["goal_progress"] = goal_progress
recipes.TITLES["goal_progress"] = "Goal and plan"
