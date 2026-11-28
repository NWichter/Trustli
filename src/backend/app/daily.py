
from __future__ import annotations

import re
from calendar import monthrange
from datetime import date
from statistics import median

from . import analysis, categorize, payday, uispec
from .ledger import Ledger
from .recipes import RecipeError, Run, ph

RENT_RX = re.compile(r"miete|rent\b", re.I)
BILL_RX = re.compile(r"mahnung|reminder|rechnung|invoice|bill", re.I)
KID_ACCOUNT_RX = re.compile(r"jugend|kinder|kids?\b|child", re.I)


def child_names(customer: dict, question: str = "") -> list[str]:
    names = re.findall(
        r"([A-ZÄÖÜ][\wäöüéèà-]+),\s*(?:geb\.?|born)",
        str(customer.get("children") or ""),
    )
    names += re.findall(
        r"\b([A-ZÄÖÜ][a-zäöüéèà]+)['’]s\s+(?:account|konto)", question or ""
    )
    return list(dict.fromkeys(names))


def kid_account(
    accounts: list[dict], customer: dict, question: str = ""
) -> dict | None:
    names = [n.lower() for n in child_names(customer, question)]
    others = [a for a in accounts if a.get("type") != "current"]
    for a in others:
        hay = f"{a.get('name', '')} {a.get('purpose', '')}".lower()
        if any(n in hay for n in names):
            return a
    return next(
        (
            a
            for a in others
            if KID_ACCOUNT_RX.search(f"{a.get('name', '')} {a.get('purpose', '')}")
        ),
        None,
    )


async def everyday_per_month(
    bank, ctx: analysis.Context, today: date
) -> tuple[float, list[dict]]:
    from .lifeplan import FIXED

    start, end = analysis.months_back(today, 3)
    purchases, _ = await analysis.spending_rows(bank, ctx, start, end)
    var = []
    for r in purchases:
        res = categorize.categorize(r, ctx.customer_id)
        cat = res.category if res else "other"
        if not (
            cat in FIXED or r.get("standing_order_id") or r["type"] == "direct_debit"
        ):
            var.append(r)
    return round(analysis.sum_abs(var) / 3, 2), var


def _ids(rows: list[dict]) -> list[str]:
    return [r["id"] for r in rows if r.get("id")]


async def _customer(bank) -> dict:
    try:
        return await bank.get("/customer")
    except Exception:  # noqa: BLE001
        return {}


async def afford_payments(run: Run, params: dict) -> Ledger:
    st = await payday.state(run.bank, run.ctx, run.today)
    if not st:
        raise RecipeError("no account")
    led = run.ledger
    main = st.main
    customer = await _customer(run.bank)
    lina = kid_account(run.ctx.accounts, customer, str(params.get("question") or ""))

    bill = None
    if params.get("document_id"):
        from . import docrecipes

        try:
            entry, result = await docrecipes._doc(run, params["document_id"])
            total = docrecipes._dec(docrecipes._typed(result, "total_due"))
            if total:
                pay_by = docrecipes._date(docrecipes._typed(result, "pay_by"))
                creditor = (
                    docrecipes._fields(result).get("creditor", {}).get("value") or ""
                )
                f = led.add_figure(
                    "Bill in the letter: total due",
                    total,
                    "CHF",
                    source_document=entry["filename"],
                )
                led.documents[entry["id"]] = entry["filename"]
                bill = {"fig": f, "amount": total, "by": pay_by, "creditor": creditor}
        except Exception:  # noqa: BLE001 - a document that is not a bill falls back to the scheduled payments
            bill = None
    if bill is None:
        pt = next(
            (
                p
                for p in st.points
                if BILL_RX.search(p.get("description", ""))
                and not RENT_RX.search(p.get("description", ""))
            ),
            None,
        )
        if pt:
            creditor = pt["description"].split(":")[0].strip()
            amount = abs(float(pt["amount"]))
            f = led.add_figure(
                f"Scheduled bill: {payday.point_label(pt['description'])}",
                amount,
                "CHF",
                source_api="balance-preview",
            )
            bill = {
                "fig": f,
                "amount": amount,
                "by": date.fromisoformat(pt["date"]),
                "creditor": creditor,
            }

    rent = None
    try:
        orders = (await run.bank.get("/standing-orders")).get("items", [])
    except Exception:  # noqa: BLE001
        orders = []
    so = next(
        (
            o
            for o in orders
            if o.get("debit_account_id") == main["account_id"]
            and o.get("status", "active") == "active"
            and RENT_RX.search(f"{o.get('message') or ''} {o.get('payee_name') or ''}")
        ),
        None,
    )
    rent_pt = next(
        (p for p in st.points if RENT_RX.search(p.get("description", ""))), None
    )
    if so or rent_pt:
        amount = float(so["amount"]) if so else abs(float(rent_pt["amount"]))
        due = (
            date.fromisoformat(rent_pt["date"])
            if rent_pt
            else date.fromisoformat(str(so["next_execution_date"]))
        )
        last = await analysis.fetch_bookings(
            run.bank,
            analysis.same_day_back(run.today, 4).isoformat(),
            run.today.isoformat(),
            account=main["account_id"],
            q="Miete",
        )
        last = sorted(
            [r for r in last if r["amount"] < 0], key=lambda r: r["date"], reverse=True
        )[:1]
        f = led.add_figure(
            "Rent (standing order)",
            amount,
            "CHF",
            _ids(last),
            source_api="standing-orders",
        )
        rent = {"fig": f, "amount": amount, "due": due}
    if not bill and not rent:
        raise RecipeError("no bill or rent found")

    f_now = led.add_figure(
        f"Balance {main.get('name')}", st.now, "CHF", source_api="accounts"
    )
    items = [x for x in (bill, rent) if x]
    need = round(sum(x["amount"] for x in items), 2)
    f_need = led.add_figure(
        "Bill and rent together", need, "CHF", source_api="calculation"
    )
    left = round(st.now - need, 2)
    ok = left >= 0
    f_left = led.add_figure(
        "Left on the account after the bill and the rent"
        if ok
        else "Short after the bill and the rent",
        abs(left),
        "CHF",
        source_api="calculation",
    )
    name = main.get("name")

    parts_en, parts_de = [], []
    if bill:
        who = f" from {bill['creditor']}" if bill["creditor"] else ""
        by = f", by {payday.day_label(bill['by'])}" if bill["by"] else ""
        wer = f" von {bill['creditor']}" if bill["creditor"] else ""
        bis = f", bis {payday.day_label(bill['by'], 'de')}" if bill["by"] else ""
        parts_en.append(f"the bill{who} ({ph(bill['fig'])}{by})")
        parts_de.append(f"die Rechnung{wer} ({ph(bill['fig'])}{bis})")
    if rent:
        parts_en.append(
            f"the rent ({ph(rent['fig'])}, due {payday.day_label(rent['due'])})"
        )
        parts_de.append(
            f"die Miete ({ph(rent['fig'])}, fällig am {payday.day_label(rent['due'], 'de')})"
        )
    what_en, what_de = " and ".join(parts_en), " und ".join(parts_de)
    if ok:
        summary = run.t(
            f"Yes, you can pay both from your {name}. It holds {ph(f_now)}; {what_en} come to {ph(f_need)}, which leaves {ph(f_left)} on the {name}.",
            f"Ja, Sie können beides von Ihrem {name} bezahlen. Darauf sind {ph(f_now)}; {what_de} ergeben zusammen {ph(f_need)}, es bleiben {ph(f_left)} auf dem {name}.",
        )
    else:
        summary = run.t(
            f"Not from your {name} alone: it holds {ph(f_now)}, and {what_en} come to {ph(f_need)}, which is {ph(f_left)} more than the account holds.",
            f"Nicht allein vom {name}: darauf sind {ph(f_now)}, und {what_de} ergeben zusammen {ph(f_need)}, das sind {ph(f_left)} mehr als auf dem Konto ist.",
        )
    must = [f_now, f_need, f_left]
    f_lina = f_end = f_short = None
    if lina:
        f_lina = led.add_figure(
            f"Balance {lina.get('name')}",
            payday.balance_of(lina),
            "CHF",
            source_api="accounts",
        )
        summary += run.t(
            f" {lina.get('name')} ({ph(f_lina)}) is not touched.",
            f" {lina.get('name')} ({ph(f_lina)}) bleibt unangetastet.",
        )
        must.append(f_lina)
    else:
        summary += run.t(
            f" Only your {name} is used.", f" Es wird nur Ihr {name} verwendet."
        )
    if st.end >= 0:
        f_end = led.add_figure(
            f"Left until payday ({st.until.isoformat()}): balance minus scheduled payments",
            st.end,
            "CHF",
            source_api="balance-preview",
        )
        summary += run.t(
            f" Counting everything else that is scheduled until your salary on {payday.day_label(st.until)}, {ph(f_end)} would be left.",
            f" Mit allem, was bis zum Lohn am {payday.day_label(st.until, 'de')} sonst geplant ist, blieben {ph(f_end)}.",
        )
    else:
        f_short = short = led.add_figure(
            f"Short until payday ({st.until.isoformat()})",
            abs(st.end),
            "CHF",
            source_api="balance-preview",
        )
        summary += run.t(
            f" Counting everything else that is scheduled until your salary on {payday.day_label(st.until)}, the account would be {ph(short)} short.",
            f" Mit allem, was bis zum Lohn am {payday.day_label(st.until, 'de')} sonst geplant ist, fehlten {ph(short)}.",
        )
    led.must_use = must
    led.fixed_text = True
    if not payday.wants_detail(run.ctx.customer_id):
        if ok:
            summary = run.t(
                f"Yes, you can pay both from your {name}: {ph(f_left)} stay on it.",
                f"Ja, Sie können beides von Ihrem {name} bezahlen: {ph(f_left)} bleiben darauf.",
            )
        else:
            summary = run.t(
                f"Not from your {name} alone: {ph(f_left)} would be missing.",
                f"Nicht allein vom {name}: es würden {ph(f_left)} fehlen.",
            )
        if f_lina:
            summary += run.t(
                f" {lina.get('name')} ({ph(f_lina)}) is not touched.",
                f" {lina.get('name')} ({ph(f_lina)}) bleibt unangetastet.",
            )
        else:
            summary += run.t(f" Only your {name} is used.", f" Es wird nur Ihr {name} verwendet.")
    if bill and params.get("document_id"):
        if payday.wants_detail(run.ctx.customer_id):
            summary += run.t(
                " I can prepare the payment for you to review; nothing is paid.",
                " Ich kann die Zahlung zur Kontrolle vorbereiten; es wird nichts bezahlt.",
            )
        led.follow_up = {
            "id": "prepare_payment",
            "text": run.t(
                "Shall I prepare the payment of the bill?",
                "Soll ich die Zahlung der Rechnung vorbereiten?",
            ),
            "chips": [
                {
                    "label": run.t("Prepare the payment", "Zahlung vorbereiten"),
                    "ask": "Prepare the payment",
                }
            ],
        }
    rows = [{"cells": [run.t(f"Balance {name}", f"Stand {name}"), {"fig": f_now}], "booking_ids": []}]
    for x, label in ((bill, run.t("Bill", "Rechnung")), (rent, run.t("Rent", "Miete"))):
        if x:
            rows.append({"cells": [label, {"fig": x["fig"]}], "booking_ids": []})
    rows.append(
        {"cells": [run.t("Together", "Zusammen"), {"fig": f_need}], "booking_ids": []}
    )
    left_label = (
        run.t(f"Left on {name}", f"Übrig auf {name}")
        if ok
        else run.t("Short", "Es fehlen")
    )
    rows.append({"cells": [left_label, {"fig": f_left}], "booking_ids": []})
    if f_lina:
        rows.append(
            {"cells": [run.t(f"{lina.get('name')} (not touched)", f"{lina.get('name')} (unangetastet)"), {"fig": f_lina}], "booking_ids": []}
        )
    rest = f_end or f_short
    if rest:
        rows.append(
            {
                "cells": [
                    run.t(f"Left until payday, {payday.day_label(st.until)}, with everything scheduled", f"Bis zum Zahltag, {payday.day_label(st.until, 'de')}, mit allem Geplanten übrig")
                    if f_end
                    else run.t(f"Short until payday, {payday.day_label(st.until)}, with everything scheduled", f"Bis zum Zahltag, {payday.day_label(st.until, 'de')}, mit allem Geplanten zu wenig"),
                    {"fig": rest},
                ],
                "booking_ids": [],
            }
        )
    spec = uispec.stack(uispec.table([run.t("Payment", "Zahlung"), "CHF"], rows))
    return run.finish("afford_payments", {}, summary, spec, [], count=len(items))


async def spending_vs_usual(run: Run, params: dict) -> Ledger:
    from .lifeplan import topic_of

    today = run.today
    first = today.replace(day=1)
    lo, _ = analysis.months_back(today, 6)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, lo, today.isoformat())
    cid = run.ctx.customer_id
    month_keys = []
    y, m = first.year, first.month
    for _ in range(6):
        m -= 1
        if m == 0:
            m, y = 12, y - 1
        month_keys.append(f"{y:04d}-{m:02d}")
    this_key = first.strftime("%Y-%m")
    cut = {k: min(today.day, monthrange(int(k[:4]), int(k[5:]))[1]) for k in month_keys}
    mine: dict[str, list[dict]] = {}
    past: dict[str, dict[str, list[dict]]] = {}
    labels: dict[str, str] = {}
    for r in purchases:
        k = (r["date"] or "")[:7]
        day = int((r["date"] or "0000-00-00")[8:10])
        key, label = topic_of(r, cid)
        labels[key] = label
        if k == this_key:
            mine.setdefault(key, []).append(r)
        elif k in cut and day <= cut[k]:
            past.setdefault(key, {}).setdefault(k, []).append(r)
    if not mine and not past:
        raise RecipeError("no spending found")
    keys = set(mine) | set(past)
    usual: dict[str, float] = {}
    usual_rows: dict[str, list[dict]] = {}
    for key in keys:
        per = [analysis.sum_abs(past.get(key, {}).get(k, [])) for k in month_keys]
        usual[key] = round(float(median(per)), 2)
        usual_rows[key] = [r for rs in past.get(key, {}).values() for r in rs]
    all_this = [r for rs in mine.values() for r in rs]
    all_past = [r for key in past for rs in past[key].values() for r in rs]
    tot_this = analysis.sum_abs(all_this)
    tot_usual = round(float(median([analysis.sum_abs([r for r in all_past if r["date"][:7] == k]) for k in month_keys])), 2)
    led = run.ledger
    mn, mn_de = payday.month_name(today), payday.month_name(today, "de")
    span_en = f"from 1 {mn} to {today.day} {mn}"
    span_de = f"vom 1. {mn_de} bis {today.day}. {mn_de}"
    window = f"{month_keys[-1]} to {month_keys[0]}"
    f_this = led.add_figure(f"Spending {this_key}-01 to {today.isoformat()}", tot_this, "CHF", _ids(all_this))
    f_usual = led.add_figure(f"Usual spending for the same days (median of {window})", tot_usual, "CHF", _ids(all_past))

    def topic_figs(key: str) -> tuple[str, str, str, str]:
        label = labels[key]
        this_v = analysis.sum_abs(mine.get(key, []))
        f_t = led.add_figure(f"{label} {this_key}, days 1 to {today.day}", this_v, "CHF", _ids(mine.get(key, [])))
        f_u = led.add_figure(f"{label}, usual for the same days (median of {window})", usual[key], "CHF", _ids(usual_rows.get(key, [])))
        f_d = led.add_figure(
            f"{label}: difference to usual",
            round(this_v - usual[key], 2),
            "CHF",
            _ids(mine.get(key, [])) + _ids(usual_rows.get(key, [])),
        )
        return label, f_t, f_u, f_d

    diffs = sorted(
        ((round(analysis.sum_abs(mine.get(key, [])) - usual[key], 2), key) for key in keys),
        key=lambda d: -abs(d[0]),
    )
    top = [key for diff, key in diffs if abs(diff) > 0.005][:3]
    must = [f_this, f_usual]
    lines_en, lines_de = [], []
    shown: dict[str, tuple] = {}
    for key in top:
        label, f_t, f_u, f_d = shown[key] = topic_figs(key)
        lines_en.append(f"{label} {ph(f_t)} instead of the usual {ph(f_u)}")
        lines_de.append(f"{label} {ph(f_t)} statt der üblichen {ph(f_u)}")
        must += [f_t, f_u]
    gap = round(tot_this - tot_usual, 2)
    if abs(gap) > 0.005:
        more = gap > 0
        f_gap = led.add_figure(
            "Spending so far above the usual" if more else "Spending so far below the usual",
            abs(gap),
            "CHF",
            _ids(all_this) + _ids(all_past),
        )
        head_en = (
            f"So far this month ({span_en}) you spent {ph(f_this)}, {ph(f_gap)} {'more' if more else 'less'} "
            f"than usual for these days ({ph(f_usual)}, the median of the last six months)."
        )
        head_de = (
            f"Bisher in diesem Monat ({span_de}) haben Sie {ph(f_this)} ausgegeben, {ph(f_gap)} {'mehr' if more else 'weniger'} "
            f"als üblich für diese Tage ({ph(f_usual)}, Median der letzten sechs Monate)."
        )
    else:
        head_en = f"So far this month ({span_en}) you spent {ph(f_this)}, the same as usual for these days ({ph(f_usual)}, the median of the last six months)."
        head_de = f"Bisher in diesem Monat ({span_de}) haben Sie {ph(f_this)} ausgegeben, gleich viel wie üblich für diese Tage ({ph(f_usual)}, Median der letzten sechs Monate)."
    if lines_en:
        summary = run.t(
            head_en + " The biggest differences: " + "; ".join(lines_en) + ".",
            head_de + " Die grössten Unterschiede: " + "; ".join(lines_de) + ".",
        )
    else:
        summary = run.t(head_en, head_de)
    led.must_use = must
    led.fixed_text = True
    if not payday.wants_detail(cid):
        names = [labels[k] for k in top]
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        listed_de = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " und " + names[-1]
        if abs(gap) > 0.005:
            summary = run.t(
                f"So far this month you spent {ph(f_this)}, {ph(f_gap)} {'more' if gap > 0 else 'less'} than usual for these days.",
                f"Bisher in diesem Monat haben Sie {ph(f_this)} ausgegeben, {ph(f_gap)} {'mehr' if gap > 0 else 'weniger'} als üblich für diese Tage.",
            )
        else:
            summary = run.t(
                f"So far this month you spent {ph(f_this)}, the same as usual for these days.",
                f"Bisher in diesem Monat haben Sie {ph(f_this)} ausgegeben, gleich viel wie üblich für diese Tage.",
            )
        if names:
            summary += run.t(
                f" The biggest differences are in {listed}.", f" Die grössten Unterschiede liegen bei {listed_de}."
            )
    f_totd = led.add_figure("Spending so far compared with the usual", gap, "CHF", _ids(all_this) + _ids(all_past))
    rows = [
        {
            "cells": [run.t("Total so far", "Total bisher"), {"fig": f_this}, {"fig": f_usual}, {"fig": f_totd}],
            "booking_ids": _ids(all_this),
        }
    ]
    for key in sorted(keys, key=lambda k: -analysis.sum_abs(mine.get(k, [])))[:6]:
        label, f_t, f_u, f_d = shown.get(key) or topic_figs(key)
        rows.append({"cells": [label, {"fig": f_t}, {"fig": f_u}, {"fig": f_d}], "booking_ids": _ids(mine.get(key, []))})
    spec = uispec.stack(
        uispec.table(
            [run.t("Topic", "Thema"), run.t("This month", "Dieser Monat"), run.t("Usual", "Üblich"), run.t("Difference", "Unterschied")],
            rows,
        )
    )
    return run.finish("spending_vs_usual", {}, summary, spec, all_this + all_past)


RECIPES = {"afford_payments": afford_payments, "spending_vs_usual": spending_vs_usual}
TITLES = {
    "afford_payments": "Bill and rent",
    "spending_vs_usual": "This month vs usual",
}
CATALOG = {
    "afford_payments": (
        "can I pay this bill / the letter / the reminder AND the rent from my own account, without touching another account (a child's, a partner's)",
        "",
    ),
    "spending_vs_usual": (
        "where does my money go, why do I run out of money before payday: this month so far against the customer's usual for the same days, the biggest differences per topic",
        "",
    ),
}
RECIPE_PARAMS: dict[str, set] = {}
