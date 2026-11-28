
from __future__ import annotations

import re
from datetime import date

from . import analysis, categorize, payday, uispec
from .ledger import Ledger
from .recipes import Run, ph

YOY = re.compile(
    r"\b(this year|dieses jahr|year[- ]over[- ]year|yoy)\b.{0,60}\b(vs\.?|versus|against|compared?( with| to)?|than|gegen|im vergleich|verglichen)\b.{0,30}\b(last year|previous year|letzt\w* jahr|vorjahr)\b"
    r"|\b(last year|previous year|letzt\w* jahr|vorjahr)\b.{0,60}\b(vs\.?|versus|against|compared?( with| to)?|than|gegen|im vergleich|verglichen)\b.{0,30}\b(this year|dieses jahr)\b"
    r"|\bcompar\w*\b.{0,40}\b(this year|dieses jahr)\b.{0,30}\b(last year|previous year|letzt\w* jahr|vorjahr)\b"
    r"|\b(vs\.?|versus|compared (with|to)|against)\s+(last year|the previous year|vorjahr|dem vorjahr)\b"
    r"|\b(year[- ]over[- ]year|yoy|jahresvergleich|vorjahresvergleich)\b",
    re.I,
)
PILLAR3A = re.compile(
    r"\b(3a|säule 3a|3\. säule|pillar 3a|pillar-3a|third pillar)\b", re.I
)
PAID_3A = re.compile(
    r"\b(paid|pay|payed|put|deposited?|contribut\w*|eingezahlt|einbezahlt|einzahl\w*|gezahlt|bezahlt)\b.{0,50}\b(3a|säule 3a|pillar 3a)\b"
    r"|\b(3a|säule 3a|pillar 3a)\b.{0,50}\b(this year|so far|until now|dieses jahr|bisher|seit januar)\b",
    re.I,
)
STANDING_3A = re.compile(
    r"\b(set up|setup|create|add|prepare|start|make|einricht\w*|erstell\w*|anleg\w*|eröffn\w*)\b.{0,40}\b(standing order|dauerauftrag)\b.{0,70}\b(3a|säule 3a|pillar 3a)\b"
    r"|\b(standing order|dauerauftrag)\b.{0,50}\b(3a|säule 3a|pillar 3a)\b.{0,30}\b(provider|anbieter|account|konto)\b"
    r"|\b(3a|säule 3a|pillar 3a)\b.{0,30}\b(provider|anbieter)\b.{0,50}\b(standing order|dauerauftrag)\b",
    re.I,
)


def _same_day(d: date, year: int) -> date:
    day = d.day
    while True:
        try:
            return date(year, d.month, day)
        except ValueError:
            day -= 1


def _span(run: Run, a: date, b: date) -> str:
    return run.t(
        f"{payday.day_label(a)} to {payday.day_label(b)}",
        f"{payday.day_label(a, 'de')} bis {payday.day_label(b, 'de')}",
    )


def _ids(rows: list[dict]) -> list[str]:
    return [r["id"] for r in rows if r.get("id")]


def _of_month(rows: list[dict], month: int) -> list[dict]:
    return [r for r in rows if int(r["date"][5:7]) == month]


async def spending_year_over_year(run: Run, params: dict) -> Ledger:
    today = run.today
    y1, y0 = today.year, today.year - 1
    cat = (
        params.get("category")
        if params.get("category") in categorize.CATEGORIES
        else None
    )
    cur_lo, prev_lo, prev_hi = date(y1, 1, 1), date(y0, 1, 1), _same_day(today, y0)
    cur, _ = await analysis.spending_rows(
        run.bank, run.ctx, cur_lo.isoformat(), today.isoformat()
    )
    prev, _ = await analysis.spending_rows(
        run.bank, run.ctx, prev_lo.isoformat(), prev_hi.isoformat()
    )
    cid = run.ctx.customer_id
    fc, fp = categorize.file_rows(cur, cid), categorize.file_rows(prev, cid)
    led = run.ledger
    span1, span0 = _span(run, cur_lo, today), _span(run, prev_lo, prev_hi)
    tag1, tag0 = (
        f"{y1}, {payday.day_label(cur_lo)} to {payday.day_label(today)}",
        f"{y0}, {payday.day_label(prev_lo)} to {payday.day_label(prev_hi)}",
    )

    def fig(label: str, rows: list[dict]) -> str:
        return led.add_figure(label, analysis.sum_abs(rows), "CHF", _ids(rows))

    u1 = fig(f"Not filed in a category, {tag1}", fc["unfiled"])
    u0 = fig(f"Not filed in a category, {tag0}", fp["unfiled"])
    quiet = uispec.quiet(
        run.t("Not filed in a category:", "In keiner Kategorie abgelegt:"),
        [
            {"label": str(y0), "fig": u0, "booking_ids": _ids(fp["unfiled"])},
            {"label": str(y1), "fig": u1, "booking_ids": _ids(fc["unfiled"])},
        ],
    )
    legend = [str(y0), str(y1)]
    if cat:
        rows1, rows0 = fc["groups"].get(cat, []), fp["groups"].get(cat, [])
        what = categorize.category_label(cat)
        t1 = fig(f"{what}, {tag1}", rows1)
        t0 = fig(f"{what}, {tag0}", rows0)
        diff = round(analysis.sum_abs(rows1) - analysis.sum_abs(rows0), 2)
        f_d = led.add_figure(
            f"{what}: difference to the same period last year",
            abs(diff),
            "CHF",
            _ids(rows1) + _ids(rows0),
        )
        groups = []
        for m in range(1, today.month + 1):
            m1, m0 = _of_month(rows1, m), _of_month(rows0, m)
            mn = payday.month_name(date(y1, m, 1))
            groups.append(
                {
                    "label": mn[:3],
                    "bars": [
                        {
                            "label": str(y0),
                            "flat": f"{mn[:3]} {y0}",
                            "fig": fig(f"{what} {y0}-{m:02d}", m0),
                            "booking_ids": _ids(m0),
                        },
                        {
                            "label": str(y1),
                            "flat": f"{mn[:3]} {y1}",
                            "fig": fig(f"{what} {y1}-{m:02d}", m1),
                            "booking_ids": _ids(m1),
                        },
                    ],
                }
            )
        more = diff > 0.005
        same = abs(diff) <= 0.005
        summary = run.t(
            f"{what}, {span1}: {ph(t1)} in {y1} against {ph(t0)} in the same period of {y0} ({span0}), "
            + (
                f"the same. "
                if same
                else f"{ph(f_d)} {'more' if more else 'less'} this year. "
            )
            + f"Not filed in a category in those periods: {ph(u1)} in {y1}, {ph(u0)} in {y0}.",
            f"{what}, {span1}: {ph(t1)} {y1} gegenüber {ph(t0)} im gleichen Zeitraum {y0} ({span0}), "
            + (
                f"gleich viel. "
                if same
                else f"{ph(f_d)} {'mehr' if more else 'weniger'} in diesem Jahr. "
            )
            + f"In keiner Kategorie abgelegt: {ph(u1)} in {y1}, {ph(u0)} in {y0}.",
        )
        led.must_use = [t1, t0, u1, u0]
        chart = uispec.grouped_bar(
            run.t(
                f"{what}: {span1}, {y1} against {y0}",
                f"{what}: {span1}, {y1} gegenüber {y0}",
            ),
            groups,
            legend,
        )
        note = categorize.source_note(
            fc["reasons"].get(cat, set()) | fp["reasons"].get(cat, set()), run.lang
        )
        table = uispec.table(
            [run.t("Category", "Kategorie"), str(y0), str(y1)],
            [
                {
                    "cells": [uispec.cell(what, note), {"fig": t0}, {"fig": t1}],
                    "booking_ids": _ids(rows1) + _ids(rows0),
                }
            ],
        )
        led.fixed_text = True
        spec = uispec.stack(chart, table, quiet)
        return run.finish(
            "spending_year_over_year", {"category": cat}, summary, spec, rows1 + rows0
        )

    cats = sorted(
        (c for c in set(fc["groups"]) | set(fp["groups"]) if c != "other"),
        key=lambda c: -(
            analysis.sum_abs(fc["groups"].get(c, []))
            + analysis.sum_abs(fp["groups"].get(c, []))
        ),
    )[:8]
    tot1, tot0 = fig(f"Spending, {tag1}", cur), fig(f"Spending, {tag0}", prev)
    diff = round(analysis.sum_abs(cur) - analysis.sum_abs(prev), 2)
    f_d = led.add_figure(
        "Spending: difference to the same period last year",
        abs(diff),
        "CHF",
        _ids(cur) + _ids(prev),
    )
    groups, rows = [], []
    for c in cats:
        r1, r0 = fc["groups"].get(c, []), fp["groups"].get(c, [])
        a1, a0 = (
            fig(f"{categorize.category_label(c)}, {tag1}", r1),
            fig(f"{categorize.category_label(c)}, {tag0}", r0),
        )
        label = categorize.category_label(c)
        groups.append(
            {
                "label": label,
                "bars": [
                    {
                        "label": str(y0),
                        "flat": f"{label} {y0}",
                        "fig": a0,
                        "booking_ids": _ids(r0),
                    },
                    {
                        "label": str(y1),
                        "flat": f"{label} {y1}",
                        "fig": a1,
                        "booking_ids": _ids(r1),
                    },
                ],
            }
        )
        note = categorize.source_note(
            fc["reasons"].get(c, set()) | fp["reasons"].get(c, set()), run.lang
        )
        rows.append(
            {
                "cells": [uispec.cell(label, note), {"fig": a0}, {"fig": a1}],
                "booking_ids": _ids(r1) + _ids(r0),
            }
        )
    rows.append(
        {
            "cells": [
                run.t("All spending", "Alle Ausgaben"),
                {"fig": tot0},
                {"fig": tot1},
            ],
            "booking_ids": _ids(cur) + _ids(prev),
        }
    )
    more = diff > 0.005
    same = abs(diff) <= 0.005
    biggest = None
    if cats:
        biggest = max(
            cats,
            key=lambda c: abs(
                analysis.sum_abs(fc["groups"].get(c, []))
                - analysis.sum_abs(fp["groups"].get(c, []))
            ),
        )
    summary = run.t(
        f"{span1}, you spent {ph(tot1)} in {y1}, against {ph(tot0)} in the same period of {y0} ({span0}), "
        + ("the same." if same else f"{ph(f_d)} {'more' if more else 'less'}."),
        f"{span1} haben Sie {y1} {ph(tot1)} ausgegeben, gegenüber {ph(tot0)} im gleichen Zeitraum {y0} ({span0}), "
        + ("gleich viel." if same else f"{ph(f_d)} {'mehr' if more else 'weniger'}."),
    )
    must = [tot1, tot0]
    if biggest:
        b1 = fig(
            f"{categorize.category_label(biggest)}, {tag1}",
            fc["groups"].get(biggest, []),
        )
        b0 = fig(
            f"{categorize.category_label(biggest)}, {tag0}",
            fp["groups"].get(biggest, []),
        )
        bl = categorize.category_label(biggest)
        summary += run.t(
            f" The biggest change is {bl}: {ph(b1)} against {ph(b0)}.",
            f" Die grösste Veränderung ist {bl}: {ph(b1)} gegenüber {ph(b0)}.",
        )
        must += [b1, b0]
    summary += run.t(
        f" Not filed in a category: {ph(u1)} in {y1}, {ph(u0)} in {y0}.",
        f" In keiner Kategorie abgelegt: {ph(u1)} in {y1}, {ph(u0)} in {y0}.",
    )
    led.must_use = must + [u1, u0]
    led.fixed_text = True
    chart = uispec.grouped_bar(
        run.t(
            f"Spending per category: {span1}, {y1} against {y0}",
            f"Ausgaben pro Kategorie: {span1}, {y1} gegenüber {y0}",
        ),
        groups,
        legend,
    )
    table = uispec.table([run.t("Category", "Kategorie"), str(y0), str(y1)], rows)
    spec = uispec.stack(chart, table, quiet)
    return run.finish("spending_year_over_year", {}, summary, spec, cur + prev)


async def pillar3a_paid(run: Run, params: dict) -> Ledger:
    """Payments into the customer's pillar 3a account this year, summed from the bookings (interest is not a payment)."""
    today = run.today
    start = date(today.year, 1, 1).isoformat()
    accs = [a for a in run.ctx.accounts if a.get("type") == "pillar3a"]
    led = run.ledger
    if not accs:
        summary = run.t(
            "I do not see a pillar 3a account at this bank, so there are no payments to add up.",
            "Ich sehe bei dieser Bank kein Säule-3a-Konto, deshalb gibt es keine Einzahlungen zum Zusammenzählen.",
        )
        led.fixed_text = True
        return run.finish(
            "pillar3a_paid",
            {},
            summary,
            uispec.stack(uispec.callout("info", summary)),
            [],
            count=0,
        )
    rows: list[dict] = []
    for a in accs:
        got = await analysis.fetch_bookings(
            run.bank, start, today.isoformat(), account=a["account_id"]
        )
        rows += [r for r in got if r["amount"] > 0 and r["type"] != "interest"]
    rows.sort(key=lambda r: (r["date"], r["id"]))
    total = led.add_figure(
        f"Paid into pillar 3a, {start} to {today.isoformat()}",
        round(sum(r["amount"] for r in rows), 2),
        "CHF",
        _ids(rows),
    )
    n = led.add_figure(
        "Number of payments into pillar 3a", float(len(rows)), "count", _ids(rows)
    )
    span = _span(run, date(today.year, 1, 1), today)
    summary = run.t(
        f"This year ({span}) you paid {ph(total)} into your pillar 3a account, in {ph(n)} payments.",
        f"In diesem Jahr ({span}) haben Sie {ph(total)} auf Ihr Säule-3a-Konto eingezahlt, in {ph(n)} Zahlungen.",
    )
    table_rows = []
    for r in rows[:14]:
        f = led.add_figure(
            f"Payment into pillar 3a on {r['date']}", r["amount"], "CHF", [r["id"]]
        )
        table_rows.append({"cells": [r["date"], {"fig": f}], "booking_ids": [r["id"]]})
    led.must_use = [total, n]
    led.fixed_text = True
    spec = uispec.stack(
        uispec.kpi(
            run.t(
                "Paid into pillar 3a this year", "Dieses Jahr in Säule 3a eingezahlt"
            ),
            total,
        ),
        uispec.table([run.t("Date", "Datum"), "CHF"], table_rows)
        if table_rows
        else None,
    )
    return run.finish("pillar3a_paid", {}, summary, spec, rows)


RECIPES = {
    "spending_year_over_year": spending_year_over_year,
    "pillar3a_paid": pillar3a_paid,
}
TITLES = {
    "spending_year_over_year": "This year vs last year",
    "pillar3a_paid": "Pillar 3a paid in",
}
CATALOG = {
    "spending_year_over_year": (
        "spending this year against the same period last year (1 January to today in both years), per category or for one category such as restaurants, as bars side by side",
        "category (optional)",
    ),
    "pillar3a_paid": (
        "how much the customer has paid into their pillar 3a account this year, summed from the bookings; only facts, never which provider, tax effects or investment advice",
        "",
    ),
}
RECIPE_PARAMS: dict[str, set] = {"spending_year_over_year": {"category"}}
