"""Deterministic recipes: the same question, always the same answer, no LLM.

A recipe is a name plus parameters. Running it fills a Ledger with figures, a UI spec, the booking
evidence and a short answer text (numbers as {{F1}} placeholders). The recipe id is stateless and
signed, so a pinned widget can refresh itself later: `R-<name>.<params>.<signature>`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import date, timedelta
from urllib.parse import quote

from . import analysis, categorize, memory, payday, uispec, visitor
from . import demo
from .ledger import Ledger

_SECRET = (
    os.environ.get("RECIPE_SECRET")
    or (
        hashlib.sha256(("trustroom:" + os.environ["LLM_API_KEY"]).encode()).hexdigest()
        if os.environ.get("LLM_API_KEY")
        else ""
    )
    or secrets.token_hex(16)
)
PUBLIC_BASE = os.environ.get(
    "PUBLIC_BASE_URL", "https://trustli-room.apertool.ch"
).rstrip("/")


class RecipeError(Exception):
    pass


def ph(fid: str) -> str:
    return "{{" + fid + "}}"




def _sig(customer_id: str, name: str, payload: str) -> str:
    return hmac.new(
        _SECRET.encode(), f"{customer_id}|{name}|{payload}".encode(), hashlib.sha256
    ).hexdigest()[:12]


def make_id(customer_id: str, name: str, params: dict) -> str:
    payload = (
        base64.urlsafe_b64encode(
            json.dumps(params, sort_keys=True, separators=(",", ":")).encode()
        )
        .decode()
        .rstrip("=")
    )
    return f"R-{name}.{payload}.{_sig(customer_id, name, payload)}"


def parse_id(recipe_id: str, customer_id: str) -> tuple[str, dict]:
    m = re.fullmatch(r"R-([a-z_]+)\.([A-Za-z0-9_-]*)\.([0-9a-f]{12})", recipe_id or "")
    if not m or name_unknown(m.group(1)):
        raise RecipeError("unknown recipe")
    name, payload, sig = m.groups()
    if not hmac.compare_digest(sig, _sig(customer_id, name, payload)):
        raise RecipeError("recipe does not belong to this customer")
    try:
        params = json.loads(
            base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)) or b"{}"
        )
    except ValueError as exc:
        raise RecipeError("bad recipe parameters") from exc
    return name, params if isinstance(params, dict) else {}


def alerts_sig(customer_id: str, visitor_id: str) -> str:
    return hmac.new(
        _SECRET.encode(), f"{customer_id}|{visitor_id}|alerts".encode(), hashlib.sha256
    ).hexdigest()[:16]


def alerts_url(customer_id: str) -> str:
    """The alerts widget pinned in e-banking reads the alerts of the visitor who pinned it (signed with the customer)."""
    v = visitor.current() or visitor.new()
    return f"{PUBLIC_BASE}/api/widgets/alerts?customer={quote(customer_id)}&v={quote(v)}&t={alerts_sig(customer_id, v)}"


def widget_url(recipe_id: str, customer_id: str) -> str:
    return f"{PUBLIC_BASE}/api/widgets/{quote(recipe_id)}?customer={quote(customer_id)}"




class Run:
    def __init__(self, bank, ctx: analysis.Context, today: date, lang: str = "en"):
        self.bank, self.ctx, self.today, self.lang = bank, ctx, today, lang
        self.ledger = Ledger()

    def t(self, en: str, de: str) -> str:
        return de if self.lang == "de" else en

    def finish(
        self,
        name: str,
        params: dict,
        summary: str,
        spec: dict,
        rows: list[dict],
        count: int | None = None,
    ) -> Ledger:
        led = self.ledger
        led.summary = summary
        led.customer_id = led.customer_id or self.ctx.customer_id
        led.spec = spec
        led.recipe = {
            "name": name,
            "params": params,
            "id": make_id(self.ctx.customer_id, name, params),
        }
        ids = list(dict.fromkeys(r["id"] for r in rows if r.get("id")))
        bk = [i for i in ids if i.startswith("BK-")]
        led.based_on = {
            "count": len(ids) if count is None else count,
            "booking_ids": ids,
            "movements_path": "/movements?ids=" + ",".join(bk[:100]) if bk else None,
        }
        led.booking_ids.update(ids)
        led.widget = uispec.to_legacy(spec, led.figures)
        led.widget_figs = sorted(uispec.fig_refs(spec))
        return led


def _window(
    params: dict, today: date, default_period: str = "last_month"
) -> tuple[str, str]:
    if params.get("from") and params.get("to"):
        return str(params["from"]), str(params["to"])
    period = params.get("period", default_period)
    if period == "this_month":
        return today.replace(day=1).isoformat(), today.isoformat()
    return analysis.last_month(today)


def _int(v, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default




async def online_shops(run: Run, params: dict) -> Ledger:
    start, end = _window(params, run.today)
    purchases, refunds = await analysis.spending_rows(run.bank, run.ctx, start, end)
    shop = [r for r in purchases if analysis.is_online_shop(r)]
    back = [r for r in refunds if analysis.is_online_shop(r)]
    led = run.ledger
    total = led.add_figure(
        f"Online shops {start} to {end}",
        analysis.sum_abs(shop),
        "CHF",
        [r["id"] for r in shop],
    )
    cnt = led.add_figure(
        "Number of online purchases", float(len(shop)), "count", [r["id"] for r in shop]
    )
    groups: dict[str, list[dict]] = {}
    for r in shop:
        groups.setdefault(r["counterparty"] or r["text"][:30], []).append(r)
    top = sorted(groups.items(), key=lambda kv: -analysis.sum_abs(kv[1]))[:8]
    points = []
    for name, rs in top:
        fid = led.add_figure(
            f"Online shops: {name}", analysis.sum_abs(rs), "CHF", [r["id"] for r in rs]
        )
        points.append({"label": name, "fig": fid, "booking_ids": [r["id"] for r in rs]})
    children = [uispec.kpi(run.t("Online shops", "Online-Shops"), total)]
    if points:
        children.append(uispec.chart("donut", run.t("By shop", "Nach Shop"), points))
    summary = run.t(
        f"You spent {ph(total)} in online shops between {start} and {end} ({ph(cnt)} purchases).",
        f"Sie haben zwischen {start} und {end} {ph(total)} in Online-Shops ausgegeben ({ph(cnt)} Käufe).",
    )
    if not shop:
        summary = run.t(
            f"No online shop purchases found between {start} and {end} ({ph(total)}).",
            f"Keine Online-Shop-Käufe zwischen {start} und {end} gefunden ({ph(total)}).",
        )
    if back:
        rf = led.add_figure(
            "Refunds from online shops",
            analysis.sum_abs(back),
            "CHF",
            [r["id"] for r in back],
        )
        summary += run.t(
            f" Refunds of {ph(rf)} are not deducted.",
            f" Gutschriften von {ph(rf)} sind nicht abgezogen.",
        )
        children.append(
            uispec.callout(
                "info",
                run.t(
                    "Refunds are not netted against purchases.",
                    "Gutschriften werden nicht von den Käufen abgezogen.",
                ),
            )
        )
    params = (
        {"from": start, "to": end}
        if params.get("from")
        else {"period": params.get("period", "last_month")}
    )
    return run.finish(
        "online_shops", params, summary, uispec.stack(*children), shop + back
    )


async def spending_by_month(run: Run, params: dict) -> Ledger:
    months = _int(params.get("months"), 6, 1, 24)
    start, end = analysis.months_back(run.today, months)
    # "this month": the full months for comparison plus the current month up to today, marked "so far".
    to_date = bool(params.get("to_date"))
    if to_date:
        end = run.today.isoformat()
    account = params.get("account") or None
    purchases, refunds = await analysis.spending_rows(
        run.bank, run.ctx, start, end, account=account
    )
    category = (
        params.get("category")
        if params.get("category") in categorize.CATEGORIES
        else None
    )
    every = purchases
    if category:
        purchases = [
            r
            for r in purchases
            if (c := categorize.categorize(r, run.ctx.customer_id))
            and c.category == category
        ]
    groups = analysis.by_month(purchases, start, end)
    led = run.ledger
    what = categorize.category_label(category) if category else ""
    points = []
    for g in groups:
        fid = led.add_figure(
            f"Spending {what + ' ' if what else ''}{g['key']}",
            g["value"],
            "CHF",
            g["booking_ids"],
        )
        label = g["key"] + (run.t(" (so far)", " (bisher)") if to_date and g["key"] == end[:7] else "")
        points.append({"label": label, "fig": fid, "booking_ids": g["booking_ids"]})
    total = led.add_figure(
        f"Spending {what + ' ' if what else ''}{start[:7]} to {end[:7]}",
        analysis.sum_abs(purchases),
        "CHF",
        [r["id"] for r in purchases],
    )
    top = max(groups, key=lambda g: g["value"]) if groups else None
    if to_date and groups:
        now = points[-1]["fig"]
        full = groups[:-1]
        avg = led.add_figure(
            f"Average per full month {start[:7]} to {full[-1]['key'] if full else start[:7]}",
            round(sum(g["value"] for g in full) / len(full), 2) if full else 0.0,
            "CHF",
            [b for g in full for b in g["booking_ids"]],
        )
        day = f"{run.today.day} {run.today.strftime('%B')} {run.today.year}"
        summary = run.t(
            f"So far this month (1 {run.today.strftime('%B')} to {day}) you spent {ph(now)}. In the full months before, it was {ph(avg)} a month on average.",
            f"Diesen Monat haben Sie bisher (1. {run.today.strftime('%B')} bis {day}) {ph(now)} ausgegeben. In den vollen Monaten davor waren es durchschnittlich {ph(avg)} pro Monat.",
        )
        top = None
    else:
        summary = run.t(
            f"Your spending over the full months {start[:7]} to {end[:7]} is {ph(total)}.",
            f"Ihre Ausgaben der vollen Monate {start[:7]} bis {end[:7]} betragen {ph(total)}.",
        )
    if category and not to_date:
        summary = run.t(
            f"Your spending in the category {what} over the full months {start[:7]} to {end[:7]} is {ph(total)}.",
            f"Ihre Ausgaben in der Kategorie {what} der vollen Monate {start[:7]} bis {end[:7]} betragen {ph(total)}.",
        )
    if top and top["value"] > 0:
        tf = next(p["fig"] for p in points if p["label"] == top["key"])
        summary += run.t(
            f" The highest month is {top['key']} with {ph(tf)}.",
            f" Der höchste Monat ist {top['key']} mit {ph(tf)}.",
        )
    spec = uispec.stack(
        uispec.chart(
            "bar",
            (what + ": " if what else "")
            + run.t("Spending per month", "Ausgaben pro Monat"),
            points,
        ),
        uispec.slider(run.t("Months", "Monate"), "months", 3, 12, 1, months),
        uispec.quiet(
            run.t(
                "Transfers between your own accounts and credit card settlements are not counted as spending.",
                "Überträge zwischen eigenen Konten und Kreditkartenabrechnungen zählen nicht als Ausgaben.",
            ),
            [],
        ),
    )
    if category:
        filed = categorize.file_rows(every, run.ctx.customer_id)
        unfiled = led.add_figure(
            f"Not filed in a category {start[:7]} to {end[:7]}",
            analysis.sum_abs(filed["unfiled"]),
            "CHF",
            [r["id"] for r in filed["unfiled"]],
        )
        src = categorize.source_note(filed["reasons"].get(category, set()), run.lang)
        spec["children"].append(
            uispec.quiet(
                run.t(
                    f"{what}: {src}. Not filed in a category:"
                    if src
                    else "Not filed in a category:",
                    f"{what}: {src}. In keiner Kategorie abgelegt:"
                    if src
                    else "In keiner Kategorie abgelegt:",
                ),
                [
                    {
                        "label": "",
                        "fig": unfiled,
                        "booking_ids": [r["id"] for r in filed["unfiled"]],
                    }
                ],
            )
        )
    keep = {
        "months": months,
        **({"to_date": True} if to_date else {}),
        **({"account": account} if account else {}),
        **({"category": category} if category else {}),
    }
    return run.finish("spending_by_month", keep, summary, spec, purchases)


async def upcoming(run: Run, params: dict) -> Ledger:
    days = _int(params.get("days"), 30, 1, 120)
    start = run.today.isoformat()
    end = (run.today + timedelta(days=days)).isoformat()
    data = await run.bank.get("/upcoming-payments", {"from": start, "to": end})
    items = sorted(
        data.get("items", []),
        key=lambda p: (p.get("due_date") or "", p.get("payee_name") or ""),
    )
    led = run.ledger
    rows = []
    for p in items:
        amt = float(p.get("amount_chf", p.get("amount", 0)))
        fid = led.add_figure(
            f"{p.get('payee_name')} due {p.get('due_date')}",
            amt,
            "CHF",
            source_api="upcoming-payments",
        )
        rows.append(
            {
                "cells": [p.get("due_date"), p.get("payee_name"), {"fig": fid}],
                "booking_ids": [],
            }
        )
    total = led.add_figure(
        f"Upcoming payments {start} to {end}",
        round(sum(float(p.get("amount_chf", p.get("amount", 0))) for p in items), 2),
        "CHF",
        source_api="upcoming-payments",
    )
    n = led.add_figure(
        "Number of upcoming payments",
        float(len(items)),
        "count",
        source_api="upcoming-payments",
    )
    summary = run.t(
        f"{ph(n)} payments are due between {start} and {end}, together {ph(total)}.",
        f"Zwischen {start} und {end} sind {ph(n)} Zahlungen fällig, zusammen {ph(total)}.",
    )
    if any(p.get("provisional") for p in items):
        summary += run.t(
            " Credit card statements and variable interest are provisional.",
            " Kreditkartenabrechnungen und variable Zinsen sind provisorisch.",
        )
    spec = uispec.stack(
        uispec.table(
            [run.t("Due", "Fällig"), run.t("Payee", "Empfänger"), "CHF"], rows
        ),
        uispec.kpi(run.t("Total due", "Total fällig"), total),
        uispec.slider(run.t("Days", "Tage"), "days", 7, 90, 1, days),
    )
    out = run.finish("upcoming", {"days": days}, summary, spec, [], count=len(items))
    out.based_on["movements_path"] = "/payments?tab=pending"
    return out


async def rent_check(run: Run, params: dict) -> Ledger:
    months = _int(params.get("months"), 3, 1, 24)
    start_d = analysis.same_day_back(run.today, months)
    start, end = start_d.isoformat(), (run.today - timedelta(days=1)).isoformat()
    orders = (await run.bank.get("/standing-orders")).get("items", [])
    rent_orders = [
        o for o in orders if re.search(r"miete|rent", o.get("message") or "", re.I)
    ]
    order_ids = {o["standing_order_id"] for o in rent_orders}
    payees = {o["payee_id"] for o in rent_orders if o.get("payee_id")}
    rows = await analysis.fetch_bookings(run.bank, start, end, direction="debit")
    rent = [
        r
        for r in rows
        if r["amount"] < 0
        and (r["standing_order_id"] in order_ids or _payee(r, payees))
    ]
    if not rent_orders:
        rent = [
            r
            for r in rows
            if r["amount"] < 0 and re.search(r"\bmiete\b|\brent\b", r["text"], re.I)
        ]
    rent.sort(key=lambda r: r["date"])
    led = run.ledger
    if not rent and not rent_orders:
        zero = led.add_figure("Rent paid", 0.0, "CHF", source_api="standing-orders")
        summary = run.t(
            f"No rent payments or rent standing order found for {start} to {end} ({ph(zero)}). A mortgage is not counted as rent.",
            f"Keine Mietzahlungen und kein Dauerauftrag für Miete zwischen {start} und {end} gefunden ({ph(zero)}). Eine Hypothek zählt nicht als Miete.",
        )
        return run.finish(
            "rent_check",
            {"months": months},
            summary,
            uispec.stack(uispec.kpi(run.t("Rent paid", "Bezahlte Miete"), zero)),
            [],
        )
    expected = _expected_dates(rent_orders, start_d, run.today - timedelta(days=1)) or [
        date.fromisoformat(r["date"]) for r in rent
    ]
    used: set[str] = set()
    items = []
    for d in expected:
        hit = next(
            (
                r
                for r in rent
                if r["id"] not in used
                and abs((date.fromisoformat(r["date"]) - d).days) <= 6
            ),
            None,
        )
        label = d.strftime("%Y-%m-%d")
        if hit:
            used.add(hit["id"])
            fid = led.add_figure(
                f"Rent {hit['date']}", abs(hit["amount"]), "CHF", [hit["id"]]
            )
            items.append(
                {
                    "label": f"{hit['date']}",
                    "ok": True,
                    "fig": fid,
                    "booking_ids": [hit["id"]],
                }
            )
        else:
            items.append({"label": label, "ok": False, "fig": None, "booking_ids": []})
    extra = [r for r in rent if r["id"] not in used]
    for r in extra:
        fid = led.add_figure(f"Rent {r['date']}", abs(r["amount"]), "CHF", [r["id"]])
        items.append(
            {"label": r["date"], "ok": True, "fig": fid, "booking_ids": [r["id"]]}
        )
    paid = [r for r in rent]
    total = led.add_figure(
        f"Rent paid {start} to {end}",
        analysis.sum_abs(paid),
        "CHF",
        [r["id"] for r in paid],
    )
    cnt = led.add_figure(
        "Number of rent payments", float(len(paid)), "count", [r["id"] for r in paid]
    )
    missing = [i["label"] for i in items if not i["ok"]]
    summary = run.t(
        f"You paid {ph(total)} rent between {start} and {end} ({ph(cnt)} payments).",
        f"Sie haben zwischen {start} und {end} {ph(total)} Miete bezahlt ({ph(cnt)} Zahlungen).",
    )
    summary += (
        run.t(
            f" No payment found for: {', '.join(missing)}.",
            f" Keine Zahlung gefunden für: {', '.join(missing)}.",
        )
        if missing
        else run.t(
            " Every expected month is paid.", " Jeder erwartete Monat ist bezahlt."
        )
    )
    spec = uispec.stack(
        uispec.checklist(items),
        uispec.kpi(run.t("Rent paid", "Bezahlte Miete"), total),
        uispec.slider(run.t("Months", "Monate"), "months", 1, 12, 1, months),
    )
    return run.finish("rent_check", {"months": months}, summary, spec, paid)


def _payee(row: dict, payees: set[str]) -> bool:
    return bool(row.get("payee_id")) and row["payee_id"] in payees


def _expected_dates(orders: list[dict], start: date, end: date) -> list[date]:
    out: list[date] = []
    for o in orders:
        day = int(o.get("day") or 28)
        y, m = start.year, start.month
        while (y, m) <= (end.year, end.month):
            d = date(y, m, min(day, 28))
            if start <= d <= end and (
                not o.get("start_date") or d >= date.fromisoformat(o["start_date"])
            ):
                out.append(d)
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return sorted(set(out))


async def spending_by_category(run: Run, params: dict) -> Ledger:
    start, end = _window(params, run.today)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    filed = categorize.file_rows(purchases, run.ctx.customer_id)
    groups = filed["groups"]
    led = run.ledger
    points = []
    table_rows = []
    for cat, rs in sorted(groups.items(), key=lambda kv: -analysis.sum_abs(kv[1]))[:10]:
        fid = led.add_figure(
            f"Spending {cat}", analysis.sum_abs(rs), "CHF", [r["id"] for r in rs]
        )
        points.append(
            {
                "label": categorize.category_label(cat),
                "fig": fid,
                "booking_ids": [r["id"] for r in rs],
            }
        )
        note = (
            ""
            if cat == "other"
            else categorize.source_note(filed["reasons"].get(cat, set()), run.lang)
        )
        table_rows.append(
            {
                "cells": [
                    uispec.cell(categorize.category_label(cat), note),
                    {"fig": fid},
                ],
                "booking_ids": [r["id"] for r in rs],
            }
        )
    unfiled = led.add_figure(
        f"Not filed in a category {start} to {end}",
        analysis.sum_abs(filed["unfiled"]),
        "CHF",
        [r["id"] for r in filed["unfiled"]],
    )
    total = led.add_figure(
        f"Spending {start} to {end}",
        analysis.sum_abs(purchases),
        "CHF",
        [r["id"] for r in purchases],
    )
    summary = run.t(
        f"Your spending between {start} and {end} is {ph(total)}, split by category.",
        f"Ihre Ausgaben zwischen {start} und {end} betragen {ph(total)}, nach Kategorie aufgeteilt.",
    )
    spec = uispec.stack(
        uispec.kpi(run.t("Spending", "Ausgaben"), total),
        uispec.chart("donut", run.t("By category", "Nach Kategorie"), points),
        uispec.table([run.t("Category", "Kategorie"), "CHF"], table_rows),
        uispec.quiet(
            run.t("Not filed in a category:", "In keiner Kategorie abgelegt:"),
            [
                {
                    "label": "",
                    "fig": unfiled,
                    "booking_ids": [r["id"] for r in filed["unfiled"]],
                }
            ],
        ),
    )
    keep = (
        {"from": start, "to": end}
        if params.get("from")
        else {"period": params.get("period", "last_month")}
    )
    return run.finish("spending_by_category", keep, summary, spec, purchases)


CREDIT_TERMS = {
    "child_support": (
        "Unterhalt|Alimente|Kinderunterhalt",
        "Child support",
        "Unterhalt",
    ),
    "salary": ("Lohn|Gehalt", "Salary", "Lohn"),
}


async def credit_check(run: Run, params: dict) -> Ledger:
    key = params.get("kind") if params.get("kind") in CREDIT_TERMS else "child_support"
    q, label_en, label_de = CREDIT_TERMS[key]
    month_start = run.today.replace(day=1)
    first_back = analysis.months_back(run.today, 3)[0]
    rows = []
    for term in q.split("|"):
        rows += await analysis.fetch_bookings(
            run.bank, first_back, run.today.isoformat(), q=term, direction="credit"
        )
    rows = sorted({r["id"]: r for r in rows}.values(), key=lambda r: r["date"])
    led = run.ledger
    items = []
    y, m = int(first_back[:4]), int(first_back[5:7])
    while (y, m) <= (run.today.year, run.today.month):
        key_m = f"{y:04d}-{m:02d}"
        got = [r for r in rows if r["date"][:7] == key_m]
        total = round(sum(r["amount"] for r in got), 2)
        fid = (
            led.add_figure(f"{label_en} {key_m}", total, "CHF", [r["id"] for r in got])
            if got
            else None
        )
        items.append(
            {
                "label": key_m,
                "ok": bool(got),
                "fig": fid,
                "booking_ids": [r["id"] for r in got],
            }
        )
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    now = items[-1]
    prev_days = [
        int(r["date"][8:10]) for r in rows if r["date"] < month_start.isoformat()
    ]
    if now["ok"]:
        last = [r for r in rows if r["date"][:7] == now["label"]][-1]
        summary = run.t(
            f"Yes, {label_en.lower()} arrived on {last['date']}: {ph(now['fig'])}.",
            f"Ja, {label_de} ist am {last['date']} eingegangen: {ph(now['fig'])}.",
        )
    else:
        zero = led.add_figure(f"{label_en} this month", 0.0, "CHF")
        before = [r for r in rows if r["date"] < month_start.isoformat()]
        usual = f" The previous one arrived on {before[-1]['date']}." if before else ""
        usual_de = f" Das letzte kam am {before[-1]['date']}." if before else ""
        summary = run.t(
            f"No, no {label_en.lower()} has arrived this month so far ({ph(zero)}).{usual}",
            f"Nein, diesen Monat ist noch kein {label_de} eingegangen ({ph(zero)}).{usual_de}",
        )
        items[-1]["fig"] = zero
    spec = uispec.stack(
        uispec.checklist(items),
        uispec.callout(
            "info",
            run.t(
                "I can alert you when it is late.",
                "Ich kann Sie warnen, wenn es sich verspätet.",
            ),
        ),
    )
    return run.finish("credit_check", {"kind": key}, summary, spec, rows)


async def loan_interest(run: Run, params: dict) -> Ledger:
    year = _int(params.get("year"), run.today.year - 1, 2015, run.today.year)
    data = await run.bank.get(
        "/loan-transactions",
        {
            "type": "interest",
            "from": f"{year}-01-01",
            "to": f"{year}-12-31",
            "limit": 1000,
        },
    )
    items = [
        t
        for t in data.get("items", [])
        if (t.get("value_date") or "").startswith(str(year))
    ]
    led = run.ledger
    ids = [t["booking_id"] for t in items if t.get("booking_id")]
    total = led.add_figure(
        f"Mortgage interest {year}",
        round(sum(float(t["amount"]) for t in items), 2),
        "CHF",
        ids,
        source_api="loan-transactions",
    )
    by_loan: dict[str, float] = {}
    loan_ids: dict[str, list[str]] = {}
    for t in items:
        by_loan[t["loan_id"]] = by_loan.get(t["loan_id"], 0.0) + float(t["amount"])
        if t.get("booking_id"):
            loan_ids.setdefault(t["loan_id"], []).append(t["booking_id"])
    points = [
        {
            "label": lid,
            "fig": led.add_figure(
                f"Interest {lid} {year}",
                round(v, 2),
                "CHF",
                loan_ids.get(lid, []),
                source_api="loan-transactions",
            ),
            "booking_ids": loan_ids.get(lid, []),
        }
        for lid, v in sorted(by_loan.items())
    ]
    summary = run.t(
        f"You paid {ph(total)} mortgage interest in {year}, across {len(points) and ph(led.add_figure('Number of tranches', float(len(points)), 'count'))} tranches.",
        f"Sie haben {year} {ph(total)} Hypothekarzinsen bezahlt, verteilt auf {len(points) and ph(led.add_figure('Number of tranches', float(len(points)), 'count'))} Tranchen.",
    )
    if not items:
        summary = run.t(
            f"No mortgage interest is booked for {year}.",
            f"Für {year} sind keine Hypothekarzinsen gebucht.",
        )
    spec = uispec.stack(
        uispec.kpi(run.t("Mortgage interest", "Hypothekarzins"), total),
        *(
            [uispec.chart("bar", run.t("By tranche", "Nach Tranche"), points)]
            if points
            else []
        ),
    )
    rows = [{"id": b} for b in ids]
    return run.finish("loan_interest", {"year": year}, summary, spec, rows)


async def loans_overview(run: Run, params: dict) -> Ledger:
    data = await run.bank.get("/loans")
    loans = sorted(
        data.get("items", []), key=lambda ln: ln.get("maturity_date") or "9999"
    )
    led = run.ledger
    if not loans:
        zero = led.add_figure("Mortgage balance", 0.0, "CHF", source_api="loans")
        return run.finish(
            "loans_overview",
            {},
            run.t(
                f"No loans found ({ph(zero)}).", f"Keine Kredite gefunden ({ph(zero)})."
            ),
            uispec.stack(uispec.kpi("Loans", zero)),
            [],
            count=0,
        )
    rows = []
    for ln in loans:
        bal = led.add_figure(
            f"{ln['loan_id']} balance", float(ln["balance"]), "CHF", source_api="loans"
        )
        rate = (
            led.add_figure(
                f"{ln['loan_id']} rate",
                float(ln["interest_rate"]),
                "%",
                source_api="loans",
            )
            if ln.get("interest_rate") is not None
            else None
        )
        rows.append(
            {
                "cells": [
                    ln.get("facility_name", ln["loan_id"])[:40],
                    ln.get("maturity_date") or "",
                    {"fig": rate} if rate else "",
                    {"fig": bal},
                ],
                "booking_ids": [],
            }
        )
    nxt = next(
        (
            ln
            for ln in loans
            if (ln.get("maturity_date") or "") >= run.today.isoformat()
        ),
        loans[0],
    )
    nxt_bal = next(
        f["id"] for f in led.figures if f["label"] == f"{nxt['loan_id']} balance"
    )
    nxt_rate = next(
        (f["id"] for f in led.figures if f["label"] == f"{nxt['loan_id']} rate"), None
    )
    tname = " ".join(
        x
        for x in (
            nxt.get("product") or nxt.get("facility_name") or "",
            f"({nxt.get('number') or nxt['loan_id']})",
        )
        if x
    ).strip()
    try:
        md = date.fromisoformat(str(nxt.get("maturity_date")))
        day_en = f"{payday.day_label(md)} {md.year}"
        day_de = f"{payday.day_label(md, 'de')} {md.year}"
    except ValueError:
        day_en = day_de = str(nxt.get("maturity_date") or "")
    rate_en = f" at {ph(nxt_rate)} %" if nxt_rate else ""
    rate_de = f" zu {ph(nxt_rate)} %" if nxt_rate else ""
    led.doc_tokens.add(tname)
    led.must_use = [nxt_bal]
    led.fixed_text = True
    summary = run.t(
        f"Next to mature is {tname}: {ph(nxt_bal)}{rate_en}, on {day_en}. "
        "The bank sends an offer before; I cannot recommend an option.",
        f"Als Nächstes läuft {tname} aus: {ph(nxt_bal)}{rate_de}, am {day_de}. "
        "Die Bank schickt vorher eine Offerte; eine Empfehlung kann ich nicht geben.",
    )
    spec = uispec.stack(
        uispec.table(
            [
                run.t("Tranche", "Tranche"),
                run.t("Maturity", "Fälligkeit"),
                run.t("Rate", "Zins"),
                "CHF",
            ],
            rows,
        )
    )
    return run.finish("loans_overview", {}, summary, spec, [], count=len(loans))


async def rate_scenario(run: Run, params: dict) -> Ledger:
    """What-if, not a forecast: the reference rate moves by `delta` percentage points, the variable tranches follow."""
    try:
        delta = max(0.0, min(5.0, float(params.get("delta", 1.0))))
    except (TypeError, ValueError):
        delta = 1.0
    loans = (await run.bank.get("/loans")).get("items", [])
    variable = [
        ln
        for ln in loans
        if str(ln.get("rate_type", "")).lower() in ("saron", "variable", "floating")
    ]
    led = run.ledger
    if not variable:
        zero = led.add_figure(
            "Variable-rate mortgage balance", 0.0, "CHF", source_api="loans"
        )
        summary = run.t(
            f"None of your loans follows a variable rate ({ph(zero)}), so a rate move would not change your interest before the fixed terms end.",
            f"Keiner Ihrer Kredite hat einen variablen Zins ({ph(zero)}); eine Zinsänderung würde Ihre Zinsen vor Ablauf der Festlaufzeiten nicht ändern.",
        )
        return run.finish(
            "rate_scenario",
            {"delta": delta},
            summary,
            uispec.stack(
                uispec.kpi(run.t("Variable balance", "Variabler Saldo"), zero)
            ),
            [],
            count=0,
        )
    bal = sum(float(ln["balance"]) for ln in variable)
    now_interest = sum(
        float(ln["balance"]) * float(ln.get("interest_rate") or 0) / 100
        for ln in variable
    )
    f_bal = led.add_figure(
        "Variable-rate (SARON) balance", round(bal, 2), "CHF", source_api="loans"
    )
    f_d = led.add_figure("Assumed rate change", delta, "%", source_api="scenario")
    f_now = led.add_figure(
        "Yearly interest on variable tranches today",
        round(now_interest, 2),
        "CHF",
        source_api="loans",
    )
    f_new = led.add_figure(
        "Yearly interest after the change",
        round(now_interest + bal * delta / 100, 2),
        "CHF",
        source_api="scenario",
    )
    f_extra = led.add_figure(
        "Extra interest per year",
        round(bal * delta / 100, 2),
        "CHF",
        source_api="scenario",
    )
    f_month = led.add_figure(
        "Extra interest per month",
        round(bal * delta / 100 / 12, 2),
        "CHF",
        source_api="scenario",
    )
    fixed = [ln for ln in loans if ln not in variable]
    summary = (
        run.t(
            f"This is a calculation, not a forecast. If the SARON rate rose by {ph(f_d)}, the interest on your SARON tranche (balance {ph(f_bal)}) would rise from {ph(f_now)} to {ph(f_new)} per year, "
            f"that is {ph(f_extra)} more per year or {ph(f_month)} per month. Your fixed-rate tranches are not affected until they mature.",
            f"Das ist eine Rechnung, keine Prognose. Stiege der SARON um {ph(f_d)}, würden die Zinsen auf Ihrer SARON-Tranche (Saldo {ph(f_bal)}) von {ph(f_now)} auf {ph(f_new)} pro Jahr steigen, "
            f"also {ph(f_extra)} mehr pro Jahr oder {ph(f_month)} pro Monat. Ihre Festhypotheken sind bis zum Ablauf nicht betroffen.",
        )
        if fixed
        else run.t(
            f"This is a calculation, not a forecast. If the rate rose by {ph(f_d)}, your yearly interest would rise from {ph(f_now)} to {ph(f_new)} ({ph(f_extra)} more, {ph(f_month)} per month).",
            f"Das ist eine Rechnung, keine Prognose. Stiege der Zins um {ph(f_d)}, würden Ihre Jahreszinsen von {ph(f_now)} auf {ph(f_new)} steigen ({ph(f_extra)} mehr, {ph(f_month)} pro Monat).",
        )
    )
    summary += run.t(
        " Assumption: only the reference rate changes; the balance and the other terms stay as they are.",
        " Annahme: nur der Referenzzins ändert sich; Saldo und übrige Bedingungen bleiben wie sie sind.",
    )
    spec = uispec.stack(
        {"type": "compare", "before_fig": f_now, "after_fig": f_new},
        uispec.kpi(run.t("Extra interest per year", "Mehrzins pro Jahr"), f_extra),
        uispec.slider(
            run.t("Rate change (percentage points)", "Zinsänderung (Prozentpunkte)"),
            "delta",
            0,
            3,
            0.25,
            delta,
        ),
        uispec.callout(
            "info",
            run.t(
                "Assumption: only the reference rate changes; balance and other terms stay as they are. A calculation, not a forecast.",
                "Annahme: nur der Referenzzins ändert sich; Saldo und übrige Bedingungen bleiben wie sie sind. Eine Rechnung, keine Prognose.",
            ),
        ),
    )
    return run.finish(
        "rate_scenario", {"delta": delta}, summary, spec, [], count=len(variable)
    )


async def price_increases(run: Run, params: dict) -> Ledger:
    start = analysis.same_day_back(run.today, 30).isoformat()
    rows = await analysis.fetch_bookings(
        run.bank, start, run.today.isoformat(), direction="debit"
    )
    rows = [
        r
        for r in rows
        if r["amount"] < 0
        and not run.ctx.is_own_transfer(r)
        and r["type"] != "card_settlement"
    ]
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["counterparty"] or r["text"][:30]).strip(), []).append(r)
    found = []
    for name, rs in groups.items():
        rs.sort(key=lambda r: r["date"])
        months = {r["date"][:7] for r in rs}
        amounts = [round(abs(r["amount"]), 2) for r in rs]
        if len(months) < 8 or len(rs) > len(months) * 1.3 or len(set(amounts)) > 4:
            continue
        first, last = amounts[0], amounts[-1]
        if last > first * 1.02:
            changed = next(r for r in rs if abs(r["amount"]) > first * 1.02)
            found.append((last - first, name, first, last, changed, rs))
    found.sort(key=lambda t: -t[0])
    led = run.ledger
    if not found:
        zero = led.add_figure("Subscriptions with a price increase", 0.0, "count")
        summary = run.t(
            f"I found no monthly payment whose amount went up over the last 30 months ({ph(zero)} increases).",
            f"Ich habe keine monatliche Zahlung gefunden, deren Betrag in den letzten 30 Monaten gestiegen ist ({ph(zero)} Erhöhungen).",
        )
        return run.finish(
            "price_increases",
            {},
            summary,
            uispec.stack(uispec.kpi(run.t("Price increases", "Preiserhöhungen"), zero)),
            [],
            count=0,
        )
    items = []
    rows_out = []
    parts = []
    for diff, name, first, last, changed, rs in found[:6]:
        f_old = led.add_figure(f"{name}: before", first, "CHF", [rs[0]["id"]])
        f_new = led.add_figure(f"{name}: now", last, "CHF", [rs[-1]["id"]])
        rows_out.append(
            {
                "cells": [
                    name[:40],
                    changed["date"][:7],
                    {"fig": f_old},
                    {"fig": f_new},
                ],
                "booking_ids": [rs[0]["id"], changed["id"], rs[-1]["id"]],
            }
        )
        parts.append(f"{name} ({ph(f_old)} → {ph(f_new)}, since {changed['date'][:7]})")
        items.append(rs[0])
        items.append(rs[-1])
    n = led.add_figure(
        "Subscriptions with a price increase", float(len(found)), "count"
    )
    summary = run.t(
        f"{ph(n)} recurring payments became more expensive: " + "; ".join(parts) + ".",
        f"{ph(n)} wiederkehrende Zahlungen sind teurer geworden: "
        + "; ".join(parts).replace("since", "seit")
        + ".",
    )
    spec = uispec.stack(
        uispec.table(
            [
                run.t("Payee", "Empfänger"),
                run.t("Since", "Seit"),
                run.t("Before", "Vorher"),
                run.t("Now", "Jetzt"),
            ],
            rows_out,
        )
    )
    return run.finish("price_increases", {}, summary, spec, items)


_next_salary_date = payday.next_salary_date


async def cash_until_salary(run: Run, params: dict) -> Ledger:
    st = await payday.state(run.bank, run.ctx, run.today)
    if not st:
        raise RecipeError("no account")
    main, until, points = st.main, st.until, st.points
    led = run.ledger
    detail = payday.wants_detail(run.ctx.customer_id)
    name = main.get("name")
    d_en, d_de = payday.day_label(until), payday.day_label(until, "de")
    f_now = led.add_figure(f"Balance {name}", st.now, "CHF", source_api="accounts")
    pay_rows = []
    parts = [{"label": f"Balance today, {name}", "value": st.now, "source": "accounts"}]
    for p in points:
        label = payday.point_label(p["description"])
        parts.append({"label": f"{p['date']} {label}", "value": -abs(float(p["amount"])), "source": "balance-preview"})
        fid = led.add_figure(
            f"{label} ({p['date']})",
            abs(float(p["amount"])),
            "CHF",
            source_api="balance-preview",
        )
        pay_rows.append({"cells": [p["date"], label, {"fig": fid}], "booking_ids": []})
    f_paid = led.add_figure(
        f"Scheduled payments until {until.isoformat()}",
        st.paid,
        "CHF",
        source_api="balance-preview",
    )
    f_end = led.add_figure(
        f"Left until payday ({until.isoformat()}): balance minus scheduled payments",
        st.end,
        "CHF",
        source_api="balance-preview",
        parts=parts,
    )
    f_short = (
        None
        if st.end >= 0
        else led.add_figure(
            f"Short until payday ({until.isoformat()})",
            abs(st.end),
            "CHF",
            source_api="balance-preview",
        )
    )
    salary_ids = [r["id"] for r in st.salary_rows]
    f_sal = f_after = None
    if st.salary_rows:
        f_sal = led.add_figure(
            f"Next salary (median of the last {len(st.salary_rows)} salary credits)",
            st.salary,
            "CHF",
            salary_ids,
        )
        f_after = led.add_figure(
            f"Balance after the salary on {until.isoformat()}",
            st.after_salary,
            "CHF",
            salary_ids,
            source_api="balance-preview",
        )
    afford = bool(params.get("afford"))
    ok = st.end >= 0
    if detail:
        lead = ""
        if afford:
            lead = run.t(
                "Yes: with the balance on your own account alone, all known payments until your next salary are covered. "
                if ok
                else "No: with the balance on your own account alone, the known payments until your next salary would take it below zero. ",
                "Ja: allein mit dem Guthaben auf Ihrem eigenen Konto sind alle bekannten Zahlungen bis zum nächsten Lohn gedeckt. "
                if ok
                else "Nein: allein mit dem Guthaben auf Ihrem eigenen Konto würden die bekannten Zahlungen bis zum nächsten Lohn es unter null bringen. ",
            )
        if ok:
            summary = lead + run.t(
                f"You have {ph(f_now)} on your {name} today. Until your salary on {d_en}, {ph(f_paid)} of scheduled payments are still due, so {ph(f_end)} is left until payday.",
                f"Sie haben heute {ph(f_now)} auf Ihrem {name}. Bis zum Lohn am {d_de} sind noch {ph(f_paid)} an geplanten Zahlungen fällig, bis zum Zahltag bleiben also {ph(f_end)}.",
            )
        else:
            summary = lead + run.t(
                f"You have {ph(f_now)} on your {name} today. Until your salary on {d_en}, {ph(f_paid)} of scheduled payments are still due, which is {ph(f_short)} more than the account holds.",
                f"Sie haben heute {ph(f_now)} auf Ihrem {name}. Bis zum Lohn am {d_de} sind noch {ph(f_paid)} an geplanten Zahlungen fällig, das sind {ph(f_short)} mehr als auf dem Konto ist.",
            )
        if f_sal:
            last = max(r["date"] for r in st.salary_rows)
            last_en, last_de = (
                payday.day_label(date.fromisoformat(last)),
                payday.day_label(date.fromisoformat(last), "de"),
            )
            summary += run.t(
                f" Your next salary of about {ph(f_sal)} is expected on {d_en}, like your last salaries (latest on {last_en}); after it you will have about {ph(f_after)}.",
                f" Ihr nächster Lohn von etwa {ph(f_sal)} wird am {d_de} erwartet, wie Ihre letzten Löhne (zuletzt am {last_de}); danach haben Sie etwa {ph(f_after)}.",
            )
    else:
        lead = ""
        if afford:
            lead = (
                run.t("Yes. ", "Ja. ")
                if ok
                else run.t(
                    "Not on this account alone. ", "Nicht allein mit diesem Konto. "
                )
            )
        if ok:
            summary = lead + run.t(
                f"You have {ph(f_end)} left until payday on {d_en}.",
                f"Bis zum Zahltag am {d_de} bleiben Ihnen {ph(f_end)}.",
            )
        else:
            summary = lead + run.t(
                f"Until payday on {d_en}, your scheduled payments are {ph(f_short)} more than your {name} holds.",
                f"Bis zum Zahltag am {d_de} sind Ihre geplanten Zahlungen {ph(f_short)} höher als das Guthaben auf Ihrem {name}.",
            )
        if f_sal:
            summary += run.t(
                f" After your salary of about {ph(f_sal)} you will have about {ph(f_after)}.",
                f" Nach Ihrem Lohn von etwa {ph(f_sal)} haben Sie etwa {ph(f_after)}.",
            )
    led.must_use = [f for f in (f_end, f_after) if f]
    led.fixed_text = True
    split = memory.rent_split()
    rent_pt = next(
        (p for p in points if re.search(r"miete|rent", p.get("description", ""), re.I)),
        None,
    )
    if split and rent_pt:
        other, entry = split
        back = round(abs(float(rent_pt["amount"])) * other, 2)
        f_back = led.add_figure(
            f"Rent part paid by someone else (from your memory: {entry['text'][:50]})",
            back,
            "CHF",
            source_api="balance-preview",
        )
        f_adj = led.add_figure(
            f"Projected balance on {until.isoformat()} if the rent is split (from your memory)",
            round(st.end + back, 2),
            "CHF",
            source_api="balance-preview",
        )
        summary += run.t(
            f" From your memory (“{entry['text']}”): if the rent is split like that, {ph(f_back)} of it is not yours and about {ph(f_adj)} would remain. This is a what-if from your note, not from your bookings.",
            f" Aus Ihrer Erinnerung (“{entry['text']}”): bei dieser Aufteilung der Miete sind {ph(f_back)} nicht Ihre und es blieben etwa {ph(f_adj)}. Das ist eine Annahme aus Ihrer Notiz, nicht aus Ihren Buchungen.",
        )
    overview = [
        {
            "cells": [
                run.t(f"Balance {name} today", f"Stand {name} heute"),
                {"fig": f_now},
            ],
            "booking_ids": [],
        },
        {
            "cells": [
                run.t(
                    f"Scheduled payments until {d_en}", f"Geplante Zahlungen bis {d_de}"
                ),
                {"fig": f_paid},
            ],
            "booking_ids": [],
        },
        {
            "cells": [
                run.t("Left until payday", "Bis zum Zahltag übrig")
                if ok
                else run.t("Short until payday", "Bis zum Zahltag zu wenig"),
                {"fig": f_end if ok else f_short},
            ],
            "booking_ids": [],
        },
    ]
    if f_sal:
        overview += [
            {
                "cells": [
                    run.t(
                        f"Next salary, {d_en} (median of your last {len(st.salary_rows)})",
                        f"Nächster Lohn, {d_de} (Median Ihrer letzten {len(st.salary_rows)})",
                    ),
                    {"fig": f_sal},
                ],
                "booking_ids": salary_ids,
            },
            {
                "cells": [run.t("After the salary", "Nach dem Lohn"), {"fig": f_after}],
                "booking_ids": salary_ids,
            },
        ]
    notes = [
        run.t(
            "Groceries and other everyday spending are not included.",
            "Einkäufe und andere Alltagsausgaben sind nicht eingerechnet.",
        )
    ]
    if st.thirteenth:
        notes.append(
            run.t(
                "A 13th-month payment in December is not counted.",
                "Ein 13. Monatslohn im Dezember ist nicht eingerechnet.",
            )
        )
    children = [
        uispec.kpi(run.t("Left until payday", "Bis zum Zahltag übrig"), f_end),
        uispec.table([run.t("Until payday", "Bis zum Zahltag"), "CHF"], overview),
    ]
    if pay_rows:
        children.append(
            uispec.table(
                [
                    run.t("Due", "Fällig"),
                    run.t("Scheduled payment", "Geplante Zahlung"),
                    "CHF",
                ],
                pay_rows,
            )
        )
    if not ok:
        children.append(
            uispec.callout(
                "warn",
                run.t(
                    "The balance would go below zero.",
                    "Der Kontostand würde unter null fallen.",
                ),
            )
        )
    children.append(uispec.callout("info", " ".join(notes)))
    if detail:
        summary += " " + " ".join(notes)
    return run.finish(
        "cash_until_salary",
        {},
        summary,
        uispec.stack(*children),
        [],
        count=len(points) + len(salary_ids),
    )


FIXED_CATEGORIES = {
    "housing_rent",
    "insurance_health",
    "taxes",
    "savings_transfers",
    "loan_interest_amortisation",
    "utilities_telecom",
    "childcare_education",
    "income_salary",
    "income_other",
    "fees",
}
SAVINGS = re.compile(
    r"\b(save|saving|savings|sparen|einsparen|spare)\b.{0,60}\b(per month|a month|monthly|each month|pro monat|im monat|monatlich)\b|\b(where|wo|how|wie)\b.{0,30}\b(save|sparen|einsparen)\b",
    re.I,
)


async def savings_ideas(run: Run, params: dict) -> Ledger:
    months = 3
    target = float(_int(params.get("target"), 100, 10, 5000))
    bill_row = await story.open_bill(run) if params.get("bill") else None
    if bill_row:
        target = round(bill_row[1] / 3, 2)
    start, end = analysis.months_back(run.today, months)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    variable: dict[str, list[dict]] = {}
    subs: dict[str, list[dict]] = {}
    for r in purchases:
        res = categorize.categorize(r, run.ctx.customer_id)
        cat = res.category if res else "other"
        if cat in FIXED_CATEGORIES:
            continue
        variable.setdefault(cat, []).append(r)
        if cat == "subscriptions_media":
            subs.setdefault((r["counterparty"] or r["text"][:30]).strip(), []).append(r)
    led = run.ledger
    ranked = sorted(
        ((c, rs) for c, rs in variable.items() if c != "other"),
        key=lambda kv: -analysis.sum_abs(kv[1]),
    )
    points, cat_figs = [], []
    for cat, rs in ranked[:6]:
        fid = led.add_figure(
            f"Average per month, {categorize.category_label(cat)}",
            round(analysis.sum_abs(rs) / months, 2),
            "CHF",
            [r["id"] for r in rs],
        )
        cat_figs.append((cat, fid, analysis.sum_abs(rs) / months, rs))
        points.append(
            {
                "label": cat.replace("_", " "),
                "fig": fid,
                "booking_ids": [r["id"] for r in rs],
            }
        )
    all_var = [r for rs in variable.values() for r in rs]
    total = led.add_figure(
        f"Variable spending per month, {start[:7]} to {end[:7]}",
        round(analysis.sum_abs(all_var) / months, 2),
        "CHF",
        [r["id"] for r in all_var],
    )
    pct = _int(params.get("percent"), 0, 0, 90)
    if pct:
        target = float(max(10, round(analysis.sum_abs(all_var) / months * pct / 100)))
    goal = led.add_figure(
        "Open bill spread over three months, per month"
        if bill_row
        else "Monthly savings goal"
        if not pct
        else f"{pct} % of the usual variable spending per month",
        target,
        "CHF",
    )
    bill = None
    if bill_row:
        p, amt, payee = bill_row
        due = date.fromisoformat(p["date"])
        f_bill = led.add_figure(
            f"Open bill: {payday.point_label(p.get('description') or '', 60)}",
            amt,
            "CHF",
            source_api="balance-preview",
        )
        bill = (f_bill, amt, payee, payday.day_label(due, run.lang))
    if not cat_figs:
        summary = run.t(
            f"I found no variable spending between {start[:7]} and {end[:7]} ({ph(total)}).",
            f"Ich habe zwischen {start[:7]} und {end[:7]} keine variablen Ausgaben gefunden ({ph(total)}).",
        )
        return run.finish(
            "savings_ideas",
            {"target": int(target)},
            summary,
            uispec.stack(
                uispec.kpi(run.t("Variable spending", "Variable Ausgaben"), total)
            ),
            [],
            count=0,
        )
    options, rows_out, picked = [], [], []
    for cat, fid, avg, rs in [c for c in cat_figs if c[2] >= target][:3]:
        pct = round(min(100.0, target / avg * 100), 1) if avg else 0.0
        pf = led.add_figure(
            f"Cut needed in {categorize.category_label(cat)} for the goal",
            pct,
            "%",
            [r["id"] for r in rs],
        )
        label = categorize.category_label(cat)
        picked.append(label)
        options.append(
            run.t(
                f"Option {chr(65 + len(options))}, {label}: {ph(pf)} less (now {ph(fid)} a month)",
                f"Option {chr(65 + len(options))}, {label}: {ph(pf)} weniger (jetzt {ph(fid)} pro Monat)",
            )
        )
        rows_out.append(
            {
                "cells": [label, {"fig": fid}, {"fig": pf}],
                "booking_ids": [r["id"] for r in rs],
            }
        )

    def listed(items: list[str]) -> str:
        if len(items) >= 3:
            return "\n" + "\n".join("- " + i for i in items)
        return " " + run.t(" or ", " oder ").join(items) + "."

    sub_part = ""
    if subs:
        top_sub = sorted(subs.items(), key=lambda kv: -analysis.sum_abs(kv[1]))[:3]
        sub_figs = []
        for name, rs in top_sub:
            sf = led.add_figure(
                f"Subscription {name}, average per month",
                round(analysis.sum_abs(rs) / months, 2),
                "CHF",
                [r["id"] for r in rs],
            )
            sub_figs.append(f"{name}: {ph(sf)}")
        sub_part = "\n\n" + run.t("Subscriptions per month:", "Abos pro Monat:") + listed(sub_figs)
    if not options:
        opt_part = run.t(
            " No single category is large enough to free that amount alone; it would take several smaller items.",
            " Keine einzelne Kategorie ist gross genug, um diesen Betrag allein freizusetzen; es bräuchte mehrere kleinere Posten.",
        )
    else:
        opt_part = listed(options)
    biggest = categorize.category_label(cat_figs[0][0])
    bill_part = ""
    if bill:
        bill_part = run.t(
            f"The {bill[2]} bill is {ph(bill[0])}, due {bill[3]}; spread over three months that is {ph(goal)} a month. ",
            f"Die Rechnung von {bill[2]} beträgt {ph(bill[0])}, fällig am {bill[3]}; auf drei Monate verteilt sind das {ph(goal)} pro Monat. ",
        )
    # Bullets only for three or more items (see renderText in the frontend).
    summary = run.t(
        bill_part
        + f"From {start[:7]} to {end[:7]} your variable spending (without rent, insurance, taxes, utilities and transfers) was {ph(total)} a month.\n\n"
        + f"To free {ph(goal)} a month:"
        + opt_part
        + sub_part
        + "\n\nThese are calculations from your own bookings, not a recommendation; you decide. Pick one to look at, or talk to a bank advisor.",
        bill_part
        + f"In den letzten drei vollen Monaten ({start[:7]} bis {end[:7]}) betrugen Ihre variablen Ausgaben (ohne Miete, Versicherung, Steuern, Nebenkosten und Überträge) {ph(total)} pro Monat; der grösste Posten ist {biggest} mit {ph(cat_figs[0][1])}.\n\n"
        + f"So würden {ph(goal)} pro Monat frei:"
        + opt_part
        + sub_part
        + "\n\nDas sind Berechnungen aus Ihren eigenen Buchungen, keine Empfehlung; was Sie ändern, entscheiden Sie. Wählen Sie eine Option oder sprechen Sie mit einer Beraterin.",
    )
    chip_labels = picked or [categorize.category_label(c[0]) for c in cat_figs[:3]]
    led.follow_up = {
        "id": f"saveopt:{int(target)}",
        "text": run.t("Look at one option?", "Eine Option ansehen?"),
        "chips": [
            {"label": lab, "ask": run.t(f"Show me the {lab} option", f"Show me the {lab} option")}
            for lab in chip_labels[:3]
        ]
        + (
            []
            if demo.on()
            else [
                {
                    "label": run.t("Talk to a bank advisor", "Mit einer Beraterin sprechen"),
                    "ask": "Please bring in an advisor.",
                    "intent": "advisor_handoff",
                }
            ]
        ),
    }
    spec = uispec.stack(
        uispec.kpi(
            run.t("Variable spending per month", "Variable Ausgaben pro Monat"), total
        ),
        uispec.chart(
            "bar",
            run.t(
                "Average per month by category", "Durchschnitt pro Monat nach Kategorie"
            ),
            points,
        ),
        uispec.table(
            [
                run.t("Category", "Kategorie"),
                run.t("Per month", "Pro Monat"),
                run.t("Cut for goal", "Kürzung fürs Ziel"),
            ],
            rows_out,
        ),
    )
    if demo.on():
        led.advisor_reason = "Where to save is your decision; a bank advisor can talk it through with you"
    return run.finish("savings_ideas", {"target": int(target)}, summary, spec, all_var)


RECIPES = {
    "price_increases": price_increases,
    "rate_scenario": rate_scenario,
    "credit_check": credit_check,
    "loan_interest": loan_interest,
    "loans_overview": loans_overview,
    "cash_until_salary": cash_until_salary,
    "online_shops": online_shops,
    "spending_by_month": spending_by_month,
    "upcoming": upcoming,
    "rent_check": rent_check,
    "spending_by_category": spending_by_category,
    "savings_ideas": savings_ideas,
}
TITLES = {
    "online_shops": "Online shops",
    "spending_by_month": "Monthly spending",
    "upcoming": "Upcoming payments",
    "rent_check": "Rent check",
    "spending_by_category": "Spending by category",
    "savings_ideas": "Savings options",
    "cash_until_salary": "Cash until next salary",
    "credit_check": "Expected credit",
    "rate_scenario": "Rate what-if",
    "price_increases": "Price increases",
    "loan_interest": "Mortgage interest",
    "loans_overview": "Mortgage tranches",
}


def name_unknown(name: str) -> bool:
    return name not in RECIPES


async def run_recipe(
    name: str,
    params: dict,
    bank,
    today: date,
    lang: str = "en",
    ctx: analysis.Context | None = None,
) -> Ledger:
    if name not in RECIPES:
        raise RecipeError(f"unknown recipe {name}")
    ctx = ctx or await analysis.load_context(bank)
    run = Run(bank, ctx, today, lang)
    return await RECIPES[name](run, params or {})



TRANCHE_DUE = re.compile(
    r"tranche.{0,60}(matur|expire|due|fällig|ablauf|aus\b|\bend)|(matur|fällig|ausl[aä]uf).{0,40}(tranche|hypothek|mortgage)",
    re.I,
)
CASH = re.compile(
    r"\bcheck my month\b|"
    r"(left|remain\w*|enough|last|übrig|bleibt|reicht)\b.{0,60}\b(until|till|before|bis)\b.{0,25}\b(salary|payday|pay day|lohn|gehalt)|"
    r"(salary|lohn|gehalt)\b.{0,30}\b(left|remain|enough|übrig|reicht)"
    r"|\b(make it|get by|last|reach|reicht (es|das geld)|komme ich)\b.{0,25}\b(to|until|till|bis)( the| zum)? \d{1,2}(st|nd|rd|th|\.)",
    re.I,
)
CREDIT_ARRIVED = re.compile(
    r"(child support|unterhalt|alimente|maintenance|salary|lohn|gehalt).{0,60}\b(arriv\w*|receiv\w*|come in|came in|here|there|eingegangen|angekommen|eingetroffen|erhalten)\b"
    r"|\b(did|has|have|is|was)\b.{0,30}(child support|unterhalt|alimente|salary|lohn).{0,40}\b(arriv\w*|receiv\w*|come|here)",
    re.I,
)
SHOPS = re.compile(
    r"online[- ]?shop|online[- ]?(händler|haendler|einkäuf|einkauf)|webshop|shopping online|online (spend|purchase|shopp)|onlineshop",
    re.I,
)
PRICE_UP = re.compile(
    r"(subscriptions?|abos?|recurring|wiederkehrend\w*|fixed costs?).{0,60}(more expensive|increase\w*|went up|gone up|teurer|erhöh\w*|gestiegen)|price (increase|rise)s?|preiserhöhung",
    re.I,
)
AFFORD = re.compile(
    r"(can|could|may|kann|könnte)\s+(i|we|ich|wir)\s+(still\s+)?(pay|afford|bezahlen|zahlen).{0,80}(this month|diesen monat|until|bis)|"
    r"(can|could)\s+(i|we)\s+(pay|afford).{0,60}(bill|rent|dentist|reminder)",
    re.I,
)
WHERE_GOES = re.compile(
    r"where\s+(does|did|is)\s+(it|my money|the money)\s+(go|went|going)|run(ning)? out of money|wohin\s+(geht|ging|verschwindet)\s+(mein\s+)?(geld|es)",
    re.I,
)
RATE_WHATIF = re.compile(
    r"(saron|reference rate|referenzzins|interest rates?|zins\w*).{0,40}(up|rise|rises|rose|increase\w*|higher|steig\w*|erhöh\w*|go(es)? up|went up).{0,25}\d+(?:[.,]\d+)?\s?(%|percent|prozent|punkt|percentage)",
    re.I,
)
RENT = re.compile(r"\b(rent|miete)\b", re.I)
SIX = re.compile(r"(chart|diagram|grafik|graph|visual|monat)", re.I)
SPEND = re.compile(r"(spending|ausgaben|spent|ausgegeben)", re.I)
THIS_MONTH = re.compile(r"this month|diesen monat|aktuellen monat|so far this month", re.I)
UPCOMING = re.compile(r"(upcoming|due|fällig|faellig|bevorstehend|anstehend)", re.I)
PAY = re.compile(r"(payments?|zahlungen?|rechnungen|bills)", re.I)
WIDGET = re.compile(r"(widget|table|tabelle|list)", re.I)
DE = re.compile(
    r"\b(wie|was|welche|zeig\w*|meine?|ich|habe|mein|letzten|ausgaben|fällig|miete|monat\w*|zahlung\w*)\b",
    re.I,
)


def detect_language(text: str) -> str:
    return freeform.detect_language(text)


def route(question: str) -> tuple[str, dict] | None:
    q = question or ""
    if len(q) > 220 or "?" in q and q.count("?") > 1:
        return None
    if weekly.is_week_question(q):
        return "spending_this_week", {}
    told = story.route(q)
    if told:
        return told
    planned = planner.route(q)
    if planned:
        return planned
    if letters.wants(q):
        return "why_change", {"question": q}
    last = re.search(
        r"last\s+(\d+|three|six|twelve)\s+months|letzten?\s+(\d+|drei|sechs|zwölf)\s+monate",
        q,
        re.I,
    )
    words = {"three": 3, "six": 6, "twelve": 12, "drei": 3, "sechs": 6, "zwölf": 12}
    n = None
    if last:
        g = last.group(1) or last.group(2)
        n = words.get(g.lower()) or (int(g) if g.isdigit() else None)
    acct = docrecipes.route_account(q)
    if acct:
        return acct
    life = lifeplan.route(q)
    if life:
        return life
    if yearly.YOY.search(q):
        cat = categorize.match_category(q)
        return "spending_year_over_year", ({"category": cat} if cat else {})
    if yearly.PAID_3A.search(q):
        return "pillar3a_paid", {}
    if SAVINGS.search(q):
        amt = re.search(r"(\d{2,4})", q)
        return "savings_ideas", ({"target": int(amt.group(1))} if amt else {})
    if CASH.search(q):
        return "cash_until_salary", {}
    if moneycal.ASK.search(q) and moneycal.WANTS_RENT.search(q) or moneycal.WANTS_ALL.search(q):
        return "money_calendar", {"question": q}
    if CREDIT_ARRIVED.search(q):
        return "credit_check", {
            "kind": "salary"
            if re.search(r"salary|lohn|gehalt", q, re.I)
            else "child_support"
        }
    if re.search(
        r"(mortgage|hypothek\w*)\W+(\w+\W+){0,3}(interest|zins\w*)|(hypothekar)?zinsen?\b.{0,30}hypothek",
        q,
        re.I,
    ):
        year = re.search(r"\b(20[12]\d)\b", q)
        return "loan_interest", ({"year": int(year.group(1))} if year else {})
    if TRANCHE_DUE.search(q):
        return "loans_overview", {}
    if re.search(r"\bspen[dt]\b|spending|ausgegeben|ausgaben", q, re.I) and THIS_MONTH.search(q) and not SHOPS.search(q) and demo.on():
        return "spending_by_month", {"months": 6, "to_date": True}
    if SHOPS.search(q) and not re.search(r"spending of the last|chart", q, re.I):
        period = (
            "this_month"
            if re.search(r"this month|diesen monat|aktuellen monat", q, re.I)
            else "last_month"
        )
        return "online_shops", {"period": period}
    if PRICE_UP.search(q):
        return "price_increases", {}
    if AFFORD.search(q):
        if RENT.search(q):
            return "afford_payments", {}
        return "cash_until_salary", {"afford": True}
    if WHERE_GOES.search(q):
        return "spending_vs_usual", {}
    if RATE_WHATIF.search(q):
        d = re.search(
            r"(\d+(?:[.,]\d+)?)\s?(?:%|percent|prozent|punkt|percentage)", q, re.I
        )
        return "rate_scenario", {
            "delta": float(d.group(1).replace(",", ".")) if d else 1.0
        }
    if RENT.search(q) and not re.search(
        r"salary|lohn|share|anteil|cancel|kündig|can i|could i|kann ich|afford|bill|dentist|zahnarzt|reminder|mahnung",
        q,
        re.I,
    ):
        return "rent_check", {"months": n or 3}
    if UPCOMING.search(q) and PAY.search(q):
        d = re.search(r"next\s+(\d+)\s+days|nächsten?\s+(\d+)\s+tage", q, re.I)
        w = re.search(
            r"(?:next|nächsten?)\s+(\d+|one|two|three|four|ein|zwei|drei|vier)\s+(?:weeks?|wochen?)",
            q,
            re.I,
        )
        nums = {
            "one": 1,
            "two": 2,
            "three": 3,
            "four": 4,
            "ein": 1,
            "zwei": 2,
            "drei": 3,
            "vier": 4,
        }
        days = (
            int((d.group(1) or d.group(2)))
            if d
            else (
                7
                * (
                    int(w.group(1))
                    if w.group(1).isdigit()
                    else nums[w.group(1).lower()]
                )
                if w
                else 30
            )
        )
        return "upcoming", {"days": days}
    if SPEND.search(q) and SIX.search(q) and n:
        return "spending_by_month", {"months": n}
    return None


from . import docrecipes  # noqa: E402  (document recipes build on Run and ph above)

RECIPES.update(docrecipes.DOC_RECIPES)
RECIPES["rent_share"] = docrecipes.rent_share
from . import contract  # noqa: E402

RECIPES["contract_vs_reality"] = contract.contract_vs_reality
from . import lifeplan  # noqa: E402

RECIPES.update(lifeplan.RECIPES)
NEEDS_DOCUMENT = {n for n in RECIPES if n.startswith("doc_")} | {"contract_vs_reality"}
TITLES.update(lifeplan.TITLES)
TITLES.update(
    {
        "doc_match": "Document vs account",
        "doc_reminder_status": "Reminder",
        "doc_notice_period": "Notice period",
        "doc_child_allowance": "Child allowance",
        "doc_policy_benefit": "Policy benefit",
        "doc_offer_default": "Offer without reply",
        "doc_fields": "From the document",
        "rent_share": "Rent share of salary",
        "contract_vs_reality": "Contract vs. reality",
    }
)

# name -> (when to use it, parameters). Shown to the model as the catalogue of run_recipe.
CATALOG = {
    "online_shops": (
        "spending in online shops and marketplaces",
        "period=last_month|this_month",
    ),
    "rent_check": ("rent paid or missing per month", "months=1..24 (default 3)"),
    "spending_by_month": (
        "monthly spending as a chart, e.g. over the last 6 months; also for one category per month (restaurants, groceries, ...)",
        "months=1..24, category (optional), account (optional)",
    ),
    "spending_by_category": (
        "spending split by category",
        "period=last_month|this_month",
    ),
    "savings_ideas": (
        "where could I save an amount per month: variable spending per category over the last 3 months, biggest items, subscriptions, options as calculations",
        "target=CHF per month (default 100)",
    ),
    "upcoming": (
        "payments and bills due soon",
        "days=1..120 (two weeks = 14, default 30)",
    ),
    "cash_until_salary": (
        "check my month, will my money last until payday: balance now, scheduled payments until the next salary, the salary itself and what is left after it arrives",
        "",
    ),
    "credit_check": (
        "did a credit arrive (child support, salary)",
        "kind=child_support|salary",
    ),
    "loan_interest": ("mortgage interest paid in a year", "year=YYYY"),
    "loans_overview": ("mortgage tranches and when they mature", ""),
    "rate_scenario": (
        "what-if: reference rate (SARON) rises by x points",
        "delta=0..5",
    ),
    "price_increases": ("subscriptions and fixed costs that got more expensive", ""),
    "rent_share": ("share of salary that goes to rent", ""),
    "contract_vs_reality": (
        "compare the open contract, policy or offer (health insurance policy, rental contract, instalment contract, mortgage renewal offer) with what is actually paid, side by side per month or per option, no recommendation",
        "needs an open document",
    ),
    "doc_match": (
        "does the open document (payslip, interest statement, rental or instalment contract) match the account",
        "needs an open document",
    ),
    "doc_reminder_status": (
        "payment reminder: how much, by when, already paid",
        "needs an open document",
    ),
    "doc_child_allowance": (
        "payslip: is the child allowance (Kinderzulage) part of the payout and was it credited with the salary",
        "needs an open document",
    ),
    "doc_notice_period": (
        "rental contract: notice period and cancellation date",
        "needs an open document",
    ),
    "doc_policy_benefit": (
        "insurance policy: benefit such as gym or prevention",
        "needs an open document",
    ),
    "doc_offer_default": (
        "mortgage renewal offer: what happens if I do not answer, reply or decide by the deadline",
        "needs an open document",
    ),
    "doc_fields": (
        "open document: the amounts and dates it names (deposit, rest and due date, interest, amortisation, premium), why interest fell",
        "needs an open document",
    ),
}
CATALOG.update(lifeplan.CATALOG)
RECIPE_PARAMS = {
    **lifeplan.RECIPE_PARAMS,
    "online_shops": {"period"},
    "rent_check": {"months"},
    "spending_by_month": {"months", "category"},
    "spending_by_category": {"period"},
    "savings_ideas": {"target", "percent"},
    "upcoming": {"days"},
    "cash_until_salary": {"afford"},
    "doc_reminder_status": {"explain"},
    "credit_check": {"kind"},
    "loan_interest": {"year"},
    "rate_scenario": {"delta"},
}


from . import daily, yearly  # noqa: E402

RECIPES.update(yearly.RECIPES)
TITLES.update(yearly.TITLES)
CATALOG.update(yearly.CATALOG)
RECIPE_PARAMS.update(yearly.RECIPE_PARAMS)
RECIPES.update(daily.RECIPES)
TITLES.update(daily.TITLES)
CATALOG.update(daily.CATALOG)
RECIPE_PARAMS.update(daily.RECIPE_PARAMS)
from . import weekly  # noqa: E402

RECIPES.update(weekly.RECIPES)
TITLES.update(weekly.TITLES)
CATALOG.update(weekly.CATALOG)
OPTIONAL_DOCUMENT = {"afford_payments"}

from . import freeform  # noqa: E402

RECIPES.update(freeform.RECIPES)
TITLES.update(freeform.TITLES)
CATALOG.update(freeform.CATALOG)
RECIPE_PARAMS.update(freeform.RECIPE_PARAMS)

from . import planner  # noqa: E402

RECIPES.update(planner.RECIPES)
TITLES.update(planner.TITLES)
CATALOG.update(planner.CATALOG)
RECIPE_PARAMS.update(planner.RECIPE_PARAMS)
OPTIONAL_DOCUMENT |= set(planner.RECIPES)
from . import products  # noqa: E402

RECIPES.update(products.RECIPES)
TITLES.update(products.TITLES)
CATALOG.update(products.CATALOG_HINT)
RECIPE_PARAMS.update(products.RECIPE_PARAMS)
OPTIONAL_DOCUMENT |= set(products.RECIPES)
from . import search  # noqa: E402

RECIPES.update(search.RECIPES)
TITLES["booking_search"] = "Booking search"
CATALOG["booking_search"] = (
    "search all bookings, card purchases and standing orders for one payee, merchant, person, account or kind of booking (salary, cash, dividends, card bill, health insurance) in a period, money out or in; use it when no other recipe names that subject",
    "",
)
RECIPE_PARAMS["booking_search"] = set()
OPTIONAL_DOCUMENT |= {"booking_search"}

from . import moneycal  # noqa: E402

RECIPES["money_calendar"] = moneycal.money_calendar
TITLES["money_calendar"] = "Money calendar"
CATALOG["money_calendar"] = (
    "when is the rent due and how much, the customer's payday, fixed dates of the month (money calendar from the bookings and standing orders)",
    "",
)
RECIPE_PARAMS["money_calendar"] = set()
OPTIONAL_DOCUMENT |= {"money_calendar"}


from . import letters  # noqa: E402

RECIPES["doc_explain"] = letters.doc_explain
TITLES["doc_explain"] = "Explain this letter"
CATALOG["doc_explain"] = (
    "open letter (premium notice, invoice, rent notice): explain it plainly, amounts, what changed, deadline, what happens if I do nothing",
    "needs an open document",
)
RECIPE_PARAMS["doc_explain"] = set()
NEEDS_DOCUMENT |= {"doc_explain"}
RECIPES["why_change"] = letters.why_change
TITLES["why_change"] = "Why did it change"
CATALOG["why_change"] = (
    "why did a recurring payment (health insurance, rent, childcare, a payee) go up, down or change: the change from the bookings and the reason from a stored letter",
    "",
)
RECIPE_PARAMS["why_change"] = set()
OPTIONAL_DOCUMENT |= {"why_change"}

from . import nextmonth  # noqa: E402

RECIPES.update(nextmonth.RECIPES)
TITLES.update(nextmonth.TITLES)
CATALOG.update(nextmonth.CATALOG)
RECIPE_PARAMS.update(nextmonth.RECIPE_PARAMS)
from . import story  # noqa: E402

RECIPES.update(story.RECIPES)
TITLES.update(story.TITLES)
CATALOG.update(story.CATALOG)
RECIPE_PARAMS.update(story.RECIPE_PARAMS)
OPTIONAL_DOCUMENT |= set(story.RECIPES)
