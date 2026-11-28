
from __future__ import annotations

import asyncio
import copy
import json
import re
from typing import Awaitable, Callable

from . import amounts, analysis, categorize, freeform, recipes, uispec, visitor
from .ledger import Ledger
from .recipes import Run, ph

MODEL_SECONDS = 8.0
TYPES = ("bar", "line", "donut", "stacked")
NUM_WORDS = {
    "three": 3,
    "six": 6,
    "twelve": 12,
    "drei": 3,
    "sechs": 6,
    "zwölf": 12,
    "zwoelf": 12,
}
TYPE_WORDS = {
    "bar": ("a bar chart", "Balkendiagramm"),
    "line": ("a line chart", "Liniendiagramm"),
    "donut": ("a donut chart", "Ringdiagramm"),
    "stacked": ("stacked bars", "gestapelte Balken"),
}
MONTH_WORDS = {3: ("three", "drei"), 6: ("six", "sechs"), 12: ("twelve", "zwölf")}

REFINE = re.compile(
    r"^\W*(refine|adjust|change|filter|narrow|switch|turn|verfeinere|ändere)\b.{0,40}\b(chart|graph|diagram|grafik|diagramm|widget|it|this|es|das)\b"
    r"|\bmake\s+(it|this|that)\b"
    r"|\b(another|different|other|new|andere\w*|neue\w*)\s+(chart\s+|graph\s+)?(format|type|kind|style|view|chart|graph|diagramm|darstellung)\b",
    re.I,
)
SHORT_REFINE = re.compile(
    r"\b(as|into|als)\s+(a|an|ein\w*)?\s*(line|bar|pie|donut|ring|stacked|linien|balken|kreis|torten)\w*\s*(chart|graph|diagramm)?\b"
    r"|\bonly\b.{0,30}\b(restaurants?|groceries|transport|travel|subscriptions?|food)\b",
    re.I,
)
TYPE_RX = (
    ("stacked", re.compile(r"\bstack\w*|gestapelt", re.I)),
    ("donut", re.compile(r"\b(pie|donut|doughnut|ring|kreis\w*|torte\w*)\b", re.I)),
    ("line", re.compile(r"\b(line|linie\w*|trend|kurve)\b", re.I)),
    ("bar", re.compile(r"\b(bars?|columns?|balken\w*|säulen\w*)\b", re.I)),
)
ANOTHER = re.compile(
    r"\b(another|different|other|new|andere\w*|neue\w*)\s+(chart\s+|graph\s+)?(format|type|kind|style|view|chart|graph|diagramm|darstellung)\b",
    re.I,
)
PERIOD = re.compile(
    r"\b(\d{1,2}|three|six|twelve|drei|sechs|zwölf)\s*(full\s+)?(months?|monate?n?)\b",
    re.I,
)
LAST_YEAR = re.compile(
    r"\b(last|previous|prior)\s+year\b|\bvorjahr\w*|\bletzte[sn]?\s+jahr", re.I
)
REMOVE = re.compile(
    r"\b(without|remove|drop|hide|exclude|ohne|entferne\w*)\b\s+(.{2,60})", re.I
)
ADD = re.compile(r"\b(add|include|also show|plus|füge|dazu)\b\s+(.{2,60})", re.I)
ONLY = re.compile(r"\b(only|just|nur)\b\s+(.{2,60})", re.I)

TOOL = {
    "type": "function",
    "function": {
        "name": "refine_chart",
        "description": "Change the chart the customer is looking at. Fill only what the customer asked for.",
        "parameters": {
            "type": "object",
            "properties": {
                "chart_type": {
                    "type": "string",
                    "enum": ["bar", "line", "donut", "stacked", "another"],
                    "description": "new chart type; 'another' when they only ask for a different format; pie = donut",
                },
                "months": {
                    "type": "integer",
                    "enum": [3, 6, 12],
                    "description": "new period in full months",
                },
                "only": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "show only these spending categories",
                },
                "remove": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "leave these categories out",
                },
                "add": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "add these categories back",
                },
                "compare_last_year": {
                    "type": "boolean",
                    "description": "compare with the same period last year",
                },
                "what_if": {
                    "type": "array",
                    "description": "what-if values the customer typed, e.g. make food 2000 = [{category: food, amount: 2000}]",
                    "items": {
                        "type": "object",
                        "properties": {
                            "category": {"type": "string"},
                            "amount": {"type": "number"},
                        },
                    },
                },
            },
        },
    },
}




def _topic(word: str) -> str | None:
    """'food' -> food topic (groceries), 'restaurants' -> eating out, a category name -> its own key."""
    w = (word or "").strip()
    if not w:
        return None
    key = amounts.topic_key(w)
    if key and amounts.topic_categories(key):
        return key
    cat, _ = freeform.category_of(w)
    return cat


def _cats(key: str) -> list[str]:
    return amounts.topic_categories(key) if key in amounts.TOPICS else [key]


def topic_name(key: str, lang: str = "en") -> str:
    if key in amounts.TOPICS:
        return amounts.topic_label(key, lang)
    return categorize.category_label(key)


def _list(seg: str) -> list[str]:
    out = []
    for part in re.split(r",|\band\b|\bund\b|&|/", seg):
        part = re.split(r"[.!?;:]|\b(for|in|over|from|im|über)\b", part)[0]
        k = _topic(part)
        if k and k not in out:
            out.append(k)
    return out


def _months(text: str) -> int | None:
    m = PERIOD.search(text or "")
    if not m:
        return None
    g = m.group(1).lower()
    n = NUM_WORDS.get(g) or (int(g) if g.isdigit() else None)
    return (
        n
        if n in (3, 6, 12)
        else (min((3, 6, 12), key=lambda x: abs(x - n)) if n else None)
    )


def parse(text: str) -> dict:
    t = re.sub(
        r"^\W*(refine|adjust|change)\s+(the\s+)?(chart|graph|diagram)\s*:?",
        "",
        text or "",
        flags=re.I,
    )
    ops: dict = {}
    items, _ = amounts.parse_items(t)
    what_if = []
    for it in items:
        k = _topic(it.label) or (it.key if it.key in amounts.TOPICS else None)
        if k and it.amount > 0:
            what_if.append({"category": k, "amount": float(it.amount)})
    if not what_if:
        for a in amounts.find_amounts(t):
            k = _topic(t[max(0, a.start - 30) : a.start])
            if k and a.value > 0:
                what_if.append({"category": k, "amount": float(a.value)})
    if what_if:
        ops["what_if"] = what_if[:3]
    for name, rx in TYPE_RX:
        if rx.search(t):
            ops["chart_type"] = name
            break
    else:
        if ANOTHER.search(t):
            ops["chart_type"] = "another"
    n = _months(t)
    if n and not what_if:
        ops["months"] = n
    elif n:
        ops["months"] = n
    if LAST_YEAR.search(t):
        ops["compare_last_year"] = True
    for key, rx in (("remove", REMOVE), ("add", ADD), ("only", ONLY)):
        m = rx.search(t)
        if m:
            cats = _list(m.group(2))
            if cats:
                ops[key] = cats
    return ops


def checked(model: dict | None, text: str) -> dict:
    """Arguments from Apertus that the customer's words support; the code reading fills the rest."""
    own = parse(text)
    if not isinstance(model, dict):
        return own
    ops: dict = {}
    typed = {round(a.value, 2) for a in amounts.find_amounts(text)}
    wf = []
    for w in model.get("what_if") or []:
        if not isinstance(w, dict):
            continue
        k = _topic(str(w.get("category", "")))
        try:
            amt = round(float(w.get("amount")), 2)
        except (TypeError, ValueError):
            continue
        if (
            k
            and amt in typed
            and amt > 0
            and re.search(re.escape(str(w.get("category", ""))[:12]), text, re.I)
        ):
            wf.append({"category": k, "amount": amt})
    if wf:
        ops["what_if"] = wf[:3]
    ct = model.get("chart_type")
    if ct in TYPES and any(n == ct and rx.search(text) for n, rx in TYPE_RX):
        ops["chart_type"] = ct
    elif ct == "another" and ANOTHER.search(text):
        ops["chart_type"] = "another"
    if model.get("months") in (3, 6, 12) and _months(text) == model["months"]:
        ops["months"] = model["months"]
    if model.get("compare_last_year") and LAST_YEAR.search(text):
        ops["compare_last_year"] = True
    for key in ("only", "remove", "add"):
        cats = [
            k
            for c in (model.get(key) or [])
            if isinstance(c, str)
            and re.search(re.escape(c[:10]), text, re.I)
            and (k := _topic(c))
        ]
        if cats:
            ops[key] = list(dict.fromkeys(cats))
    return {**own, **ops} if ops else own


async def plan(
    text: str, chart: dict, chat: Callable[..., Awaitable[dict]] | None
) -> tuple[dict, str]:
    if chat is not None:
        labels = ", ".join(chart.get("labels", [])[:12])
        msgs = [
            {
                "role": "system",
                "content": "The customer is looking at a chart in their e-banking and asks to change it. "
                f"Chart: '{chart.get('title', '')}', type {chart.get('type', 'bar')}, labels: {labels}. "
                "Call refine_chart with only what they asked for. Amounts only as they typed them.",
            },
            {"role": "user", "content": text[:400]},
        ]
        try:
            msg = await asyncio.wait_for(chat(msgs, [TOOL], tool_choice="required"), MODEL_SECONDS)
            for call in msg.get("tool_calls") or []:
                fn = call.get("function", {})
                if fn.get("name") == "refine_chart":
                    args = json.loads(fn.get("arguments") or "{}")
                    ops = checked(args, text)
                    if ops:
                        return ops, "apertus"
        except Exception:  # noqa: BLE001 - the code reading answers when the model does not
            pass
    return parse(text), "code"


def wants_refine(text: str) -> bool:
    t = text or ""
    if REFINE.search(t):
        return True
    if len(t) < 60 and SHORT_REFINE.search(t):
        return True
    return (
        len(t) < 80
        and bool(re.search(r"^\W*(please\s+)?(make|set|put|mach\w*|setze?)\b", t, re.I))
        and bool(parse(t).get("what_if"))
    )




def primary_chart(spec: dict | None) -> dict | None:
    for n in uispec.walk(spec or {}):
        if n.get("type") in ("bar", "line", "donut", "flow"):
            return n
    return None


def describe(spec: dict | None) -> dict:
    node = primary_chart(spec) or {}
    pts = node.get("groups") or node.get("series") or node.get("sinks") or []
    return {
        "title": node.get("title", ""),
        "type": node.get("type", ""),
        "labels": [str(p.get("label", "")) for p in pts],
    }


def _matches(label: str, keys: list[str]) -> bool:
    lab = (label or "").lower()
    for k in keys:
        names = {topic_name(k, "en").lower(), topic_name(k, "de").lower()} | {
            categorize.category_label(c).lower() for c in _cats(k)
        }
        if any(n and (n in lab or lab in n) for n in names):
            return True
        if _topic(label) == k or (categorize.match_category(label) in _cats(k)):
            return True
    return False


def _as_series(node: dict) -> dict:
    if node.get("type") != "flow":
        return node
    return {
        "type": "bar",
        "title": node.get("title", ""),
        "series": [
            {
                "label": s["label"],
                "fig": s["fig"],
                "booking_ids": list(s.get("booking_ids", [])),
            }
            for s in node.get("sinks", [])
        ],
    }


def _next_type(node: dict) -> str:
    if node.get("groups"):
        view = "stacked" if node.get("stacked") else node.get("view") or node["type"]
        return {"bar": "line", "line": "stacked", "stacked": "bar"}.get(view, "bar")
    cur = node.get("view") or node["type"]
    return {"bar": "line", "line": "donut", "donut": "bar", "flow": "bar"}.get(
        cur, "bar"
    )


def _set_type(node: dict, want: str, figs: dict) -> tuple[dict, str]:
    """Returns (node, type actually shown)."""
    if want == "another":
        want = _next_type(node)
    node = _as_series(node)
    if node.get("groups"):
        node.pop("stacked", None)
        node.pop("view", None)
        if want == "stacked":
            node["stacked"] = True
            return node, "stacked"
        if want == "line" and len(node["groups"]) >= 3:
            node["view"] = "line"
            return node, "line"
        node["type"] = "bar"
        return node, "bar"
    pts = node.get("series", [])
    vals = [figs.get(p.get("fig"), {}).get("value") for p in pts]
    if want == "donut" and not (
        2 <= len(pts) <= 8 and all(v is not None and v >= 0 for v in vals)
    ):
        want = "bar" if node["type"] != "bar" else "line"
    if want == "line" and len(pts) < 3:
        want = "bar"
    if want == "stacked":
        want = "bar"
    node["type"] = want
    node.pop("view", None)
    return node, want


def _filter(node: dict, only: list[str], remove: list[str]) -> bool:
    node.update(_as_series(node))
    key = "groups" if node.get("groups") else "series"
    items = node.get(key) or []
    kept = [
        p
        for p in items
        if (not only or _matches(p.get("label", ""), only))
        and not _matches(p.get("label", ""), remove)
    ]
    if not kept or len(kept) == len(items):
        return False
    node[key] = kept
    if key == "groups":
        node["series"] = [
            s
            for s in node.get("series", [])
            if any(s["fig"] == b["fig"] for g in kept for b in g["bars"])
        ]
    return True


def _window(run: Run, months: int) -> tuple[str, str]:
    return analysis.months_back(run.today, months)


async def _base(
    run: Run, base: str, params: dict, ops: dict
) -> tuple[str, dict, list[str]]:
    notes: list[str] = []
    p = {k: v for k, v in (params or {}).items() if k != "name"}
    months = ops.get("months")
    if ops.get("compare_last_year"):
        cats = (ops.get("only") or [])[:1]
        cat = p.get("category") or (_cats(cats[0])[0] if cats else None)
        return (
            "spending_year_over_year",
            ({"category": cat} if cat in categorize.CATEGORIES else {}),
            notes,
        )
    if months:
        accepted = recipes.RECIPE_PARAMS.get(base, set())
        if "months" in accepted or base in (
            "income_vs_spending",
            "money_diagram",
            "topics_and_goals",
            "spending_by_month",
        ):
            p["months"] = months
        elif "period" in accepted or base == "spending_by_category":
            p["from"], p["to"] = _window(run, months)
            p.pop("period", None)
        else:
            notes.append("period")
    if (
        ops.get("only")
        and base == "spending_by_month"
        and not ops.get("what_if")
    ):
        cats = _cats(ops["only"][0])
        if cats and cats[0] in categorize.CATEGORIES:
            p["category"] = cats[0]
    return base, p, notes


async def _what_if(
    run: Run, led: Ledger, what_if: list[dict], months: int
) -> tuple[dict, list[dict], str, list[dict]]:
    from . import lifeplan

    flow = await lifeplan.money_flow(run, months)
    span = f"{flow['start'][:7]} {run.t('to', 'bis')} {flow['end'][:7]}"
    filed = categorize.file_rows(flow["purchases"], run.ctx.customer_id)["groups"]
    inc_rows, out_rows = list(flow["money_in"]), flow["purchases"]
    income = round(analysis.sum_abs(inc_rows) / months, 2)
    spend = round(analysis.sum_abs(out_rows) / months, 2)
    ids = lambda rows: [r["id"] for r in rows if r.get("id")]  # noqa: E731
    f_inc = led.add_figure(
        run.t(
            f"Money in per month (average {span})",
            f"Einnahmen pro Monat (Durchschnitt {span})",
        ),
        income,
        "CHF",
        ids(inc_rows),
    )
    f_sp = led.add_figure(
        run.t(
            f"Spending per month (average {span})",
            f"Ausgaben pro Monat (Durchschnitt {span})",
        ),
        spend,
        "CHF",
        ids(out_rows),
    )
    left = round(income - spend, 2)
    left_ids = ids(inc_rows) + ids(out_rows)
    groups, rows, scen_spend = [], [], spend
    first = None
    for w in what_if:
        key, amt = w["category"], float(w["amount"])
        name = topic_name(key, run.lang)
        cat_rows = [r for c in _cats(key) for r in filed.get(c, [])]
        actual = round(analysis.sum_abs(cat_rows) / months, 2)
        f_a = led.add_figure(
            run.t(
                f"{name} per month (average {span})",
                f"{name} pro Monat (Durchschnitt {span})",
            ),
            actual,
            "CHF",
            ids(cat_rows),
        )
        f_y = led.add_figure(
            run.t(
                f"Your assumption: {name} per month", f"Ihre Annahme: {name} pro Monat"
            ),
            amt,
            "CHF",
        )
        scen_spend = round(scen_spend - actual + amt, 2)
        groups.append(
            {
                "label": name,
                "bars": [
                    {
                        "label": run.t("Actual", "Tatsächlich"),
                        "fig": f_a,
                        "booking_ids": ids(cat_rows),
                    },
                    {
                        "label": run.t("Your assumption", "Ihre Annahme"),
                        "fig": f_y,
                        "scenario": True,
                    },
                ],
            }
        )
        rows.append(
            {
                "cells": [uispec.cell(name), {"fig": f_a}, {"fig": f_y}],
                "booking_ids": ids(cat_rows)[:50],
            }
        )
        first = first or (name, f_a, f_y)
    scen_left = round(income - scen_spend, 2)
    f_ss = led.add_figure(
        run.t(
            "Spending per month with your assumption",
            "Ausgaben pro Monat mit Ihrer Annahme",
        ),
        scen_spend,
        "CHF",
    )
    short = left < 0 and scen_left < 0

    def _left_fig(v: float, en: str, de: str, src: list[str] | None = None) -> str:
        if short:
            en, de = en.replace("Left", "Short"), de.replace("Übrig", "Es fehlen")
        return led.add_figure(run.t(en, de), abs(v) if short else v, "CHF", src)

    f_left = _left_fig(left, f"Left per month (average {span})", f"Übrig pro Monat (Durchschnitt {span})", left_ids)
    f_sl = _left_fig(scen_left, "Left per month with your assumption", "Übrig pro Monat mit Ihrer Annahme")
    t_left = led.add_figure(led.figures[int(f_left[1:]) - 1]["label"], abs(left), "CHF", left_ids)
    t_sl = led.add_figure(led.figures[int(f_sl[1:]) - 1]["label"], abs(scen_left), "CHF")
    left_group = run.t("Short per month", "Es fehlen pro Monat") if short else run.t("Left per month", "Übrig pro Monat")
    groups.append(
        {
            "label": run.t("Spending per month", "Ausgaben pro Monat"),
            "bars": [
                {
                    "label": run.t("Actual", "Tatsächlich"),
                    "fig": f_sp,
                    "booking_ids": ids(out_rows),
                },
                {
                    "label": run.t("Your assumption", "Ihre Annahme"),
                    "fig": f_ss,
                    "scenario": True,
                },
            ],
        }
    )
    groups.append(
        {
            "label": left_group,
            "bars": [
                {"label": run.t("Actual", "Tatsächlich"), "fig": f_left, "booking_ids": left_ids},
                {
                    "label": run.t("Your assumption", "Ihre Annahme"),
                    "fig": f_sl,
                    "scenario": True,
                },
            ],
        }
    )
    rows.append(
        {
            "cells": [
                uispec.cell(left_group),
                {"fig": f_left},
                {"fig": f_sl},
            ]
        }
    )
    chart = uispec.grouped_bar(
        run.t(
            "What if: actual and your assumption",
            "Was wäre wenn: tatsächlich und Ihre Annahme",
        ),
        [
            {
                "label": g["label"],
                "bars": [
                    {**b, "flat": f"{g['label']} {b['label']}"} for b in g["bars"]
                ],
            }
            for g in groups
        ],
        [run.t("Actual", "Tatsächlich"), run.t("Your assumption", "Ihre Annahme")],
    )
    for g, src in zip(chart["groups"], groups):
        for b, sb in zip(g["bars"], src["bars"]):
            if sb.get("scenario"):
                b["scenario"] = True
    for s in chart["series"]:
        if s["fig"] in {
            b["fig"] for g in groups for b in g["bars"] if b.get("scenario")
        }:
            s["scenario"] = True
    chart["note"] = run.t(
        "Bars marked as your assumption are not booked data; the actual bars are averages of your bookings.",
        "Balken mit Ihrer Annahme sind keine gebuchten Daten; die tatsächlichen Balken sind Durchschnitte Ihrer Buchungen.",
    )
    name, f_a, f_y = first
    def said(v: float, fid: str) -> tuple[str, str]:
        return (f"{ph(fid)} left", f"{ph(fid)} übrig") if v >= 0 else (f"{ph(fid)} short", f"{ph(fid)} zu wenig")

    now_en, now_de = said(left, t_left)
    new_en, new_de = said(scen_left, t_sl)
    text = run.t(
        f"With {name.lower()} at {ph(f_y)} a month (your assumption) instead of your usual {ph(f_a)}, you would be about {new_en} per month instead of {now_en}.",
        f"Mit {name} bei {ph(f_y)} pro Monat (Ihre Annahme) statt üblich {ph(f_a)} wären Sie pro Monat etwa {new_de} statt {now_de}.",
    )
    nodes = [
        uispec.callout(
            "info",
            run.t(
                f"Scenario: {name} at your own amount. This is your assumption, not booked data.",
                f"Szenario: {name} mit Ihrem eigenen Betrag. Das ist Ihre Annahme, keine gebuchten Daten.",
            ),
        ),
        chart,
        uispec.table(
            [
                run.t("Per month", "Pro Monat"),
                run.t("Actual", "Tatsächlich"),
                run.t("Your assumption", "Ihre Annahme"),
            ],
            rows,
        ),
    ]
    return chart, nodes, text, inc_rows + out_rows


async def refined_chart(run: Run, params: dict) -> Ledger:
    base = str(params.get("base") or "")
    if base not in recipes.RECIPES or base == "refined_chart":
        raise recipes.RecipeError("unknown base recipe")
    ops = params.get("ops") if isinstance(params.get("ops"), dict) else {}
    name, p, notes = await _base(run, base, params.get("base_params") or {}, ops)
    led = await recipes.RECIPES[name](run, p)
    spec = copy.deepcopy(led.spec) or {}
    figs = {f["id"]: f for f in led.figures}
    node = primary_chart(spec)
    parts: list[str] = []
    rows_extra: list[dict] = []
    if ops.get("what_if"):
        months = int(
            ops.get("months")
            or p.get("months")
            or (params.get("base_params") or {}).get("months")
            or 6
        )
        months = min((3, 6, 12), key=lambda m: abs(m - months))
        chart, nodes, text, rows_extra = await _what_if(
            run, led, ops["what_if"], months
        )
        figs = {f["id"]: f for f in led.figures}
        latest = params.get("latest") if isinstance(params.get("latest"), dict) else ops
        led.summary = text
        if ops.get("chart_type"):
            _, got = _set_type(chart, ops["chart_type"], figs)
            if latest.get("chart_type") and not latest.get("what_if"):
                led.summary = run.t(
                    f"Here is the same what-if as {TYPE_WORDS[got][0]}; the bars marked as your assumption are not booked data.",
                    f"Hier ist dasselbe Was-wäre-wenn als {TYPE_WORDS[got][1]}; die Balken mit Ihrer Annahme sind keine gebuchten Daten.",
                )
        spec = uispec.stack(*nodes)
    elif node is not None:
        shown = node
        if ops.get("only") or ops.get("remove"):
            if _filter(shown, ops.get("only") or [], ops.get("remove") or []):
                names = ", ".join(
                    topic_name(k, run.lang)
                    for k in (ops.get("only") or ops.get("remove"))
                )
                parts.append(
                    run.t(
                        f"now {'only ' if ops.get('only') else 'without '}{names}",
                        f"jetzt {'nur ' if ops.get('only') else 'ohne '}{names}",
                    )
                )
            elif p.get("category"):
                parts.append(
                    run.t(
                        f"now only {categorize.category_label(p['category']).lower()}",
                        f"jetzt nur {categorize.category_label(p['category'])}",
                    )
                )
            else:
                parts.append(
                    run.t(
                        "that category is not in this chart",
                        "diese Kategorie ist nicht in diesem Diagramm",
                    )
                )
        if ops.get("chart_type"):
            new, got = _set_type(shown, ops["chart_type"], figs)
            if new is not shown:
                shown.clear()
                shown.update(new)
            word = {
                "bar": run.t("a bar chart", "ein Balkendiagramm"),
                "line": run.t("a line chart", "ein Liniendiagramm"),
                "donut": run.t("a donut chart", "ein Ringdiagramm"),
                "stacked": run.t("stacked bars", "gestapelte Balken"),
            }[got]
            parts.insert(0, run.t(f"as {word}", f"als {word}"))
        if name == "spending_year_over_year":
            pass
        elif ops.get("months") and "period" not in notes:
            en, de = MONTH_WORDS.get(
                ops["months"], (str(ops["months"]), str(ops["months"]))
            )
            parts.append(
                run.t(
                    f"for the last {en} full months",
                    f"für die letzten {de} vollen Monate",
                )
            )
        elif "period" in notes:
            parts.append(
                run.t(
                    "this chart has a fixed period",
                    "dieses Diagramm hat einen festen Zeitraum",
                )
            )
        if name == "spending_year_over_year":
            parts.append(
                run.t("this year against last year", "dieses Jahr gegen letztes Jahr")
            )
        kids = [shown] + [
            n
            for n in (spec.get("children") or [])
            if n is not shown
            and n.get("type") in ("table", "callout", "kpi")
            and n.get("tone") == "quiet"
        ]
        spec = uispec.stack(*kids) if spec.get("type") == "stack" else shown
        what = run.t("Here is the chart ", "Hier ist das Diagramm ")
        led.summary = (
            (what + ", ".join(parts) + ".").replace("chart that", "chart; that").replace("Diagramm diese", "Diagramm; diese")
            if parts
            else run.t(
                "Here is the chart again; I could not tell what to change.",
                "Hier ist das Diagramm noch einmal; ich habe nicht erkannt, was sich ändern soll.",
            )
        )
    else:
        led.summary = run.t(
            "This answer has no chart I could change.",
            "Diese Antwort hat kein Diagramm, das ich ändern könnte.",
        )
    led.fixed_text = True
    led.spec = spec
    keep = {
        "base": base,
        "base_params": params.get("base_params") or {},
        "ops": ops,
    }
    led.recipe = {
        "name": "refined_chart",
        "params": keep,
        "id": recipes.make_id(run.ctx.customer_id, "refined_chart", keep),
    }
    for r in rows_extra:
        if r.get("id"):
            led.booking_ids.add(r["id"])
    led.widget = uispec.to_legacy(spec, led.figures)
    led.widget_figs = sorted(uispec.fig_refs(spec))
    return led


def merge_ops(prev: dict, new: dict) -> dict:
    out = {**prev}
    if new.get("what_if") and not new.get("chart_type"):
        out.pop("chart_type", None)
    for k in ("chart_type", "months", "compare_last_year", "what_if"):
        if new.get(k):
            out[k] = new[k]
    if new.get("only"):
        out["only"], out["remove"] = new["only"], []
    if new.get("remove"):
        out["remove"] = list(dict.fromkeys((out.get("remove") or []) + new["remove"]))
        out["only"] = [k for k in out.get("only") or [] if k not in new["remove"]]
    if new.get("add"):
        out["remove"] = [k for k in out.get("remove") or [] if k not in new["add"]]
        if out.get("only"):
            out["only"] = list(dict.fromkeys(out["only"] + new["add"]))
    return {k: v for k, v in out.items() if v not in (None, [], {}, False)}


LAST_CHART: dict[str, str] = {}


def remember(led: Ledger) -> None:
    if (
        led.customer_id
        and led.recipe
        and led.recipe.get("id")
        and primary_chart(led.spec)
    ):
        LAST_CHART[visitor.scope(led.customer_id)] = led.recipe["id"]


async def run(
    bank, ctx, today, lang: str, recipe_id: str, text: str, chat=None
) -> Ledger:
    name, params = recipes.parse_id(recipe_id, ctx.customer_id)
    if name == "refined_chart":
        base, base_params, prev = (
            params.get("base"),
            params.get("base_params") or {},
            params.get("ops") or {},
        )
    else:
        base, base_params, prev = name, params, {}
    r = Run(bank, ctx, today, lang)
    probe = await recipes.RECIPES[str(base)](
        Run(bank, ctx, today, lang), dict(base_params)
    )
    ops, by = await plan(text, describe(probe.spec), chat)
    led = await refined_chart(
        r,
        {"base": base, "base_params": base_params, "ops": merge_ops(prev, ops), "latest": ops},
    )
    led.steps.append(
        {
            "by": by,
            "what": f"refine the current chart ({base}): "
            + (", ".join(f"{k}={v}" for k, v in ops.items()) or "nothing recognised"),
        }
    )
    return led


recipes.RECIPES["refined_chart"] = refined_chart
recipes.TITLES["refined_chart"] = "Refined chart"
