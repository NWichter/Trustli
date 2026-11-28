
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

from . import docpipeline, uispec
from .banking import BankingError
from .docrecipes import MONTHS, _doc, doc_match, swiss_date
from .ledger import Ledger
from .recipes import Run, ph

MONTH_EN = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]
MONTH_DE = [
    "Jan",
    "Feb",
    "Mär",
    "Apr",
    "Mai",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Okt",
    "Nov",
    "Dez",
]

SUPPORTED = {
    "insurance_policy",
    "rental_contract",
    "instalment_contract",
    "renewal_offer",
    "mortgage_contract",
}
DELEGATED = {"payslip", "interest_statement"}

QUESTION = re.compile(
    r"\b(contract|policy|offer|agreement|police|vertrag|offerte|angebot)\b.{0,60}\b(match\w*|agree\w*|compar\w*|actual\w*|reality|really|stimm\w*|entspr\w*|vergleich\w*|tatsächlich\w*)"
    r"|\bcompare\b.{0,40}\b(payments?|bookings?|account|zahlungen|buchungen|konto)\b"
    r"|\bvergleich\w*\b.{0,40}\b(zahlungen|buchungen|konto)\b"
    r"|\bwhat i (actually |really )?pay\b|\bwas ich (tatsächlich )?zahle\b"
    r"|\bcontract vs\.? reality\b",
    re.I,
)


def wants_comparison(question: str) -> bool:
    return bool(QUESTION.search(question or ""))




def _ev(doc, name: str):
    e = doc.ev(name)
    return (e.value, e.evidence) if e is not None and e.verified else None


def _row_ev(row, name: str):
    e = row.cells.get(name)
    return (e.value, e.evidence) if e is not None and e.verified else None


def _num(x) -> float:
    return float(x) if isinstance(x, (Decimal, int, float)) else float(str(x))


def _cents(x: float) -> float:
    return round(float(x) + 0.0, 2)


def _month(run: Run, y: int, m: int) -> str:
    return f"{(MONTH_DE if run.lang == 'de' else MONTH_EN)[m - 1]} {y}"


def _covered(text: str, fallback: date) -> tuple[int, int]:
    m = re.search(r"([A-Za-zäÄöÖüÜ]+)\s+(20\d\d)", text or "")
    if m and m.group(1).lower() in MONTHS:
        return int(m.group(2)), MONTHS[m.group(1).lower()]
    return fallback.year, fallback.month


def _date(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


async def _debits(run: Run, query: str, start: date | None = None) -> list[dict]:
    start = start or run.today - timedelta(days=400)
    rows = await docpipeline._bookings(
        run.bank,
        direction="debit",
        q=query,
        **{"from": start.isoformat(), "to": run.today.isoformat()},
    )
    return sorted(rows, key=lambda r: (r["booking_date"], r["booking_id"]))


async def _upcoming(run: Run, name: str) -> dict | None:
    try:
        data = await run.bank.get(
            "/upcoming-payments",
            {
                "from": run.today.isoformat(),
                "to": (run.today + timedelta(days=75)).isoformat(),
            },
        )
    except BankingError:
        return None
    hits = [
        i
        for i in data.get("items", [])
        if name.lower() in (i.get("payee_name") or "").lower()
    ]
    return min(hits, key=lambda i: i["due_date"]) if hits else None


def _doc_fig(
    led: Ledger, entry: dict, label: str, value, quote: str | None, unit: str = "CHF"
) -> str:
    return led.add_figure(
        label, _num(value), unit, source_document=entry["filename"], source_quote=quote
    )


def _pay_fig(led: Ledger, label: str, amount: float, rows: list[dict]) -> str:
    return led.add_figure(
        label, amount, "CHF", [r["booking_id"] for r in rows], source_api="bookings"
    )


def _diff_fig(
    led: Ledger, label: str, diff: float, ids: list[str], api: str = "bookings"
) -> str:
    return led.add_figure(label, _cents(diff), "CHF", ids, source_api=api)


def _row(
    label: str, contract: str, reality: str | None, diff: str | None, ids: list[str]
) -> dict:
    return {
        "cells": [
            label,
            {"fig": contract},
            {"fig": reality} if reality else "-",
            {"fig": diff} if diff else "-",
        ],
        "booking_ids": ids,
    }


def _headers(run: Run, contract: str) -> list[str]:
    return [
        run.t("Item", "Position"),
        run.t(f"Contract ({contract})", f"Vertrag ({contract})"),
        run.t("Reality", "Realität"),
        run.t("Difference", "Differenz"),
    ]


def _finish(
    run: Run,
    entry: dict,
    result: dict,
    summary: str,
    children: list[dict],
    ids: list[str],
    advisor: str = "",
) -> Ledger:
    spec = uispec.stack({"type": "doc_card", "doc_id": entry["id"]}, *children)
    led = run.finish(
        "contract_vs_reality",
        {"document_id": entry["id"], "type": result["public"]["doc_type"]},
        summary,
        spec,
        [{"id": b} for b in dict.fromkeys(ids)],
        count=len(set(ids)),
    )
    led.documents[entry["id"]] = entry["filename"]
    led.advisor_reason = advisor
    return led




INSURER = re.compile(
    r"\b([A-ZÄÖÜ][\wäöüß]+ (?:Kranken|Unfall|Lebens|Sach)?[Vv]ersicherung(?:en)? (?:AG|GmbH|SA))\b"
)


def _insurer(doc, entry: dict) -> str:
    named = docpipeline._short_name(str(doc.value("insurer") or ""))
    if named:
        return named
    found = Counter(INSURER.findall(entry.get("text") or ""))
    return docpipeline._short_name(found.most_common(1)[0][0]) if found else ""


async def _policy(run: Run, entry: dict, result: dict) -> Ledger:
    doc, led = result["doc"], run.ledger
    insurer = _insurer(doc, entry)
    cur, nxt, start = (
        _ev(doc, "premium_current"),
        _ev(doc, "premium_next"),
        _ev(doc, "valid_from"),
    )
    if not (insurer and cur and nxt and start):
        raise ValueError("policy premiums not readable")
    ny = _date(start[0]).year
    f_cur = _doc_fig(led, entry, f"Policy: monthly premium {ny - 1}", cur[0], cur[1])
    f_nxt = _doc_fig(led, entry, f"Policy: monthly premium {ny}", nxt[0], nxt[1])
    inc = Decimal(nxt[0]) - Decimal(cur[0])
    f_inc = _doc_fig(
        led, entry, f"Policy: premium increase per month from {ny}", inc, nxt[1]
    )
    f_year = _doc_fig(
        led,
        entry,
        f"Premium increase per year if it applies from January {ny}",
        inc * 12,
        nxt[1],
    )
    stated = _ev(doc, "premium_increase")
    contract = {ny - 1: f_cur, ny: f_nxt}

    pays = await _debits(run, insurer)
    prem = [
        r
        for r in pays
        if re.search(
            r"pr[aä]mie|premium", f"{r.get('booking_text')} {r.get('reference')}", re.I
        )
    ] or pays
    rows, ids, diffs = [], [], []
    for r in prem[-6:]:
        y, m = _covered(
            r.get("reference") or r.get("booking_text") or "", _date(r["booking_date"])
        )
        if y not in contract:
            continue
        label = _month(run, y, m)
        paid = _cents(abs(_num(r["amount"])))
        f_paid = _pay_fig(led, f"Paid premium {label}", paid, [r])
        d = paid - _num(cur[0] if y == ny - 1 else nxt[0])
        f_d = _diff_fig(led, f"Difference {label}", d, [r["booking_id"]])
        rows.append(_row(label, contract[y], f_paid, f_d, [r["booking_id"]]))
        ids.append(r["booking_id"])
        diffs.append(_cents(d))
    up = await _upcoming(run, insurer)
    up_state = None
    if up:
        y, m = _covered(up.get("description") or "", _date(up["due_date"]))
        if y in contract:
            label = _month(run, y, m)
            amt = _cents(_num(up["amount"]))
            f_up = led.add_figure(
                f"Scheduled payment {label} (due {up['due_date']})",
                amt,
                "CHF",
                source_api="upcoming-payments",
            )
            d = amt - _num(nxt[0] if y == ny else cur[0])
            f_ud = _diff_fig(
                led, f"Difference {label} (scheduled)", d, [], "upcoming-payments"
            )
            rows.append(_row(label, contract[y], f_up, f_ud, []))
            up_state = (up["due_date"], f_up, f_ud, abs(d) < 0.005)
    if not rows:
        raise ValueError("no premium payments found")
    n = len(diffs)
    f_n = led.add_figure(
        "Premium payments compared", float(n), "count", ids, source_api="bookings"
    )
    off = [d for d in diffs if abs(d) >= 0.005]
    f_off = led.add_figure(
        "Payments that differ", float(len(off)), "count", ids, source_api="bookings"
    )
    if off:
        f_max = _diff_fig(
            led, "Largest difference in paid premiums", max(off, key=abs), ids
        )
        paid_line = run.t(
            f"{ph(f_off)} of your last {ph(f_n)} premium payments differ from the policy; the largest difference is {ph(f_max)}.",
            f"{ph(f_off)} Ihrer letzten {ph(f_n)} Prämienzahlungen weichen von der Police ab; die grösste Differenz beträgt {ph(f_max)}.",
        )
    else:
        paid_line = run.t(
            f"Your last {ph(f_n)} premium payments each match the policy.",
            f"Ihre letzten {ph(f_n)} Prämienzahlungen entsprechen jeweils der Police.",
        )
    if up_state and up_state[3]:
        sched = run.t(
            f"The payment scheduled for {swiss_date(_date(up_state[0]))} already carries the new amount ({ph(up_state[1])}).",
            f"Die für den {swiss_date(_date(up_state[0]))} geplante Zahlung enthält bereits den neuen Betrag ({ph(up_state[1])}).",
        )
    elif up_state:
        sched = run.t(
            f"The payment scheduled for {swiss_date(_date(up_state[0]))} is {ph(up_state[1])}, which differs from the policy by {ph(up_state[2])}: it still debits the old amount.",
            f"Die für den {swiss_date(_date(up_state[0]))} geplante Zahlung beträgt {ph(up_state[1])} und weicht um {ph(up_state[2])} von der Police ab: Sie belastet noch den alten Betrag.",
        )
    else:
        sched = run.t(
            "No payment for the new premium is scheduled yet.",
            "Für die neue Prämie ist noch keine Zahlung geplant.",
        )
    note = ""
    if stated and abs(_num(stated[0]) - float(inc)) >= 0.005:
        f_st = _doc_fig(
            led, entry, "Policy text: stated increase per month", stated[0], stated[1]
        )
        note = run.t(
            f" The policy text names a different increase ({ph(f_st)}); please check it.",
            f" Der Policentext nennt eine andere Erhöhung ({ph(f_st)}); bitte prüfen Sie das.",
        )
    deadline = _ev(doc, "notice_deadline")
    dl = ""
    if deadline:
        d = swiss_date(_date(deadline[0]))
        dl = run.t(
            f" The policy names {d} as the last day to change or cancel the basic insurance because of the premium change.",
            f" Die Police nennt den {d} als letzten Tag, um die Grundversicherung wegen der Prämienänderung zu ändern oder zu kündigen.",
        )
    summary = run.t(
        f"Your premium rises by {ph(f_inc)} per month from January {ny}, to {ph(f_nxt)} (now {ph(f_cur)}). Over a full year that is {ph(f_year)} more. {paid_line} {sched}{note} "
        f"What this means: what you pay each month follows the policy, and the higher amount starts with the payment for January.{dl} "
        "Your options: let the scheduled payment run as it is, or act on the deadline above if you want to change something. This is a side-by-side of your policy and your payments, not a recommendation. "
        "Next step: pin this comparison to your dashboard, or ask me to alert you when the January payment is booked.",
        f"Ihre Prämie steigt ab Januar {ny} um {ph(f_inc)} pro Monat, auf {ph(f_nxt)} (heute {ph(f_cur)}). Über ein ganzes Jahr sind das {ph(f_year)} mehr. {paid_line} {sched}{note} "
        f"Das bedeutet: Was Sie monatlich zahlen, folgt der Police, und der höhere Betrag beginnt mit der Zahlung für Januar.{dl} "
        "Ihre Möglichkeiten: die geplante Zahlung wie vorgesehen laufen lassen oder die genannte Frist nutzen, wenn Sie etwas ändern möchten. Das ist eine Gegenüberstellung von Police und Zahlungen, keine Empfehlung. "
        "Nächster Schritt: Sie können den Vergleich an Ihr Dashboard anheften oder mich bitten, Sie zu informieren, sobald die Januar-Zahlung gebucht ist.",
    )
    children = [
        uispec.table(_headers(run, run.t("policy", "Police")), rows),
        uispec.kpi(
            run.t(
                "More per year if the new premium applies from January",
                "Mehr pro Jahr, wenn die neue Prämie ab Januar gilt",
            ),
            f_year,
        ),
    ]
    return _finish(run, entry, result, summary, children, ids)




async def _rental(run: Run, entry: dict, result: dict) -> Ledger:
    doc, led = result["doc"], run.ledger
    rent = _ev(doc, "rent_gross") or _ev(doc, "rent_net")
    landlord = docpipeline._short_name(str(doc.value("landlord") or ""))
    if not (rent and landlord):
        raise ValueError("rent not readable")
    f_rent = _doc_fig(led, entry, "Contract: rent per month", rent[0], rent[1])
    pays = (await _debits(run, landlord, run.today - timedelta(days=200)))[-6:]
    rows, ids, diffs = [], [], []
    for r in pays:
        paid = _cents(abs(_num(r["amount"])))
        label = swiss_date(_date(r["booking_date"]))
        f_paid = _pay_fig(led, f"Rent paid {label}", paid, [r])
        d = paid - _num(rent[0])
        rows.append(
            _row(
                run.t(f"Rent paid {label}", f"Miete bezahlt {label}"),
                f_rent,
                f_paid,
                _diff_fig(led, f"Difference rent {label}", d, [r["booking_id"]]),
                [r["booking_id"]],
            )
        )
        ids.append(r["booking_id"])
        diffs.append(_cents(d))
    so = None
    try:
        for o in (await run.bank.get("/standing-orders")).get("items", []):
            if (
                landlord.lower() in (o.get("payee_name") or "").lower()
                and (o.get("status") or "active") == "active"
            ):
                so = o
                break
    except BankingError:
        pass
    so_line = ""
    if so:
        label = (
            swiss_date(_date(so["next_execution_date"]))
            if so.get("next_execution_date")
            else ""
        )
        amt = _cents(_num(so["amount"]))
        f_so = led.add_figure(
            f"Standing order to the landlord (next {label})",
            amt,
            "CHF",
            source_api="standing-orders",
        )
        d = amt - _num(rent[0])
        f_sd = _diff_fig(led, "Difference standing order", d, [], "standing-orders")
        rows.append(
            _row(
                run.t(
                    f"Standing order, next payment {label}",
                    f"Dauerauftrag, nächste Zahlung {label}",
                ),
                f_rent,
                f_so,
                f_sd,
                [],
            )
        )
        so_line = run.t(
            f" The standing order for the next payment is {ph(f_so)}"
            + (
                " and matches the contract."
                if abs(d) < 0.005
                else f", {ph(f_sd)} different from the contract."
            ),
            f" Der Dauerauftrag für die nächste Zahlung beträgt {ph(f_so)}"
            + (
                " und entspricht dem Vertrag."
                if abs(d) < 0.005
                else f", {ph(f_sd)} Abweichung zum Vertrag."
            ),
        )
    premium, insurer = (
        _ev(doc, "deposit_premium"),
        docpipeline._short_name(str(doc.value("deposit_insurer") or "")),
    )
    dep_line = ""
    if premium and insurer:
        f_prem = _doc_fig(
            led,
            entry,
            "Contract: deposit insurance premium per year",
            premium[0],
            premium[1],
        )
        charges = (await _debits(run, insurer, run.today - timedelta(days=800)))[-2:]
        off = False
        for r in charges:
            paid = _cents(abs(_num(r["amount"])))
            label = swiss_date(_date(r["booking_date"]))
            d = paid - _num(premium[0])
            off = off or abs(d) >= 0.005
            rows.append(
                _row(
                    run.t(
                        f"Deposit insurance {label}", f"Kautionsversicherung {label}"
                    ),
                    f_prem,
                    _pay_fig(led, f"Deposit insurance charged {label}", paid, [r]),
                    _diff_fig(
                        led,
                        f"Difference deposit insurance {label}",
                        d,
                        [r["booking_id"]],
                    ),
                    [r["booking_id"]],
                )
            )
            ids.append(r["booking_id"])
        if charges:
            dep_line = run.t(
                f" The deposit insurance costs {ph(f_prem)} per year in the contract; "
                + (
                    "the charges on your account differ from that."
                    if off
                    else "the charges on your account match that."
                ),
                f" Die Kautionsversicherung kostet laut Vertrag {ph(f_prem)} pro Jahr; "
                + (
                    "die Belastungen auf Ihrem Konto weichen davon ab."
                    if off
                    else "die Belastungen auf Ihrem Konto entsprechen dem."
                ),
            )
    if not pays:
        raise ValueError("no rent payments found")
    f_n = led.add_figure(
        "Rent payments compared",
        float(len(pays)),
        "count",
        ids[: len(pays)],
        source_api="bookings",
    )
    off_n = [d for d in diffs if abs(d) >= 0.005]
    f_off_n = led.add_figure(
        "Rent payments that differ",
        float(len(off_n)),
        "count",
        ids,
        source_api="bookings",
    )
    if off_n:
        f_max = _diff_fig(
            led, "Largest difference in rent payments", max(off_n, key=abs), ids
        )
        pay_line = run.t(
            f"{ph(f_off_n)} of your last {ph(f_n)} rent payments differ from the contract; the largest difference is {ph(f_max)}.",
            f"{ph(f_off_n)} Ihrer letzten {ph(f_n)} Mietzahlungen weichen vom Vertrag ab; die grösste Differenz beträgt {ph(f_max)}.",
        )
        meaning = run.t(
            "so you are not paying exactly what the contract says.",
            "Sie zahlen also nicht genau, was der Vertrag vorsieht.",
        )
    else:
        pay_line = run.t(
            f"Your last {ph(f_n)} rent payments each equal the contract amount.",
            f"Ihre letzten {ph(f_n)} Mietzahlungen entsprechen jeweils dem Vertragsbetrag.",
        )
        meaning = run.t(
            "so what you pay each month agrees with the contract.",
            "Was Sie monatlich zahlen, stimmt also mit dem Vertrag überein.",
        )
    summary = run.t(
        f"Your rental contract sets the rent at {ph(f_rent)} per month, utilities included. {pay_line}{so_line}{dep_line} What this means: {meaning} "
        "Your options: leave things as they are, or ask the landlord about any difference. This is a side-by-side of the contract and your payments, not a recommendation. "
        "Next step: pin this comparison to your dashboard, or ask me about the notice period in this contract.",
        f"Ihr Mietvertrag legt die Miete auf {ph(f_rent)} pro Monat fest, inklusive Nebenkosten. {pay_line}{so_line}{dep_line} Das bedeutet: {meaning} "
        "Ihre Möglichkeiten: alles so lassen oder beim Vermieter nach einer Abweichung fragen. Das ist eine Gegenüberstellung von Vertrag und Zahlungen, keine Empfehlung. "
        "Nächster Schritt: Sie können den Vergleich an Ihr Dashboard anheften oder mich nach der Kündigungsfrist in diesem Vertrag fragen.",
    )
    children = [
        uispec.table(_headers(run, run.t("rental contract", "Mietvertrag")), rows)
    ]
    return _finish(run, entry, result, summary, children, ids)




async def _instalments(run: Run, entry: dict, result: dict) -> Ledger:
    doc, led = result["doc"], run.ledger
    rate, n = _ev(doc, "monthly_rate"), _ev(doc, "instalments")
    number, first = doc.value("contract_number"), _ev(doc, "first_instalment")
    if not (rate and n and number):
        raise ValueError("instalment terms not readable")
    count = int(n[0])
    f_rate = _doc_fig(led, entry, "Contract: instalment per month", rate[0], rate[1])
    f_count = _doc_fig(
        led, entry, "Contract: number of instalments", count, n[1], "count"
    )
    begin = (
        _date(first[0]) - timedelta(days=10)
        if first
        else run.today - timedelta(days=800)
    )
    pays = await _debits(run, str(number), begin)
    due = 0
    if first:
        y, m, d0 = (
            _date(first[0]).year,
            _date(first[0]).month,
            min(_date(first[0]).day, 28),
        )
        while date(y, m, d0) <= run.today and due < count:
            due += 1
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    rows, ids, diffs = [], [], []
    for r in pays[-6:]:
        paid = _cents(abs(_num(r["amount"])))
        label = swiss_date(_date(r["booking_date"]))
        d = paid - _num(rate[0])
        rows.append(
            _row(
                run.t(f"Instalment paid {label}", f"Rate bezahlt {label}"),
                f_rate,
                _pay_fig(led, f"Instalment paid {label}", paid, [r]),
                _diff_fig(led, f"Difference instalment {label}", d, [r["booking_id"]]),
                [r["booking_id"]],
            )
        )
        diffs.append(_cents(d))
    ids = [r["booking_id"] for r in pays]
    paid_total = _cents(sum(abs(_num(r["amount"])) for r in pays))
    expected = _cents(_num(rate[0]) * due)
    f_exp = led.add_figure(
        f"Contract: instalments due so far ({due} x rate)",
        expected,
        "CHF",
        source_document=entry["filename"],
        source_quote=rate[1],
    )
    f_tot = _pay_fig(led, "All instalments paid so far", paid_total, pays)
    f_td = _diff_fig(
        led, "Difference all instalments so far", paid_total - expected, ids
    )
    rows.append(
        _row(
            run.t("All instalments so far", "Alle Raten bisher"),
            f_exp,
            f_tot,
            f_td,
            ids,
        )
    )
    paid_n = len(pays)
    left = max(count - paid_n, 0)
    f_paid_n = led.add_figure(
        "Instalments paid", float(paid_n), "count", ids, source_api="bookings"
    )
    f_due_n = led.add_figure(
        "Instalments due so far",
        float(due),
        "count",
        source_document=entry["filename"],
        source_quote=rate[1],
    )
    f_left = led.add_figure(
        "Instalments left", float(left), "count", ids, source_api="bookings"
    )
    f_rest = led.add_figure(
        "Still to pay under the contract",
        _cents(_num(rate[0]) * left),
        "CHF",
        ids,
        source_api="bookings",
        source_quote=rate[1],
    )
    last = _ev(doc, "last_instalment")
    last_s = swiss_date(_date(last[0])) if last else ""
    off = [d for d in diffs if abs(d) >= 0.005]
    f_off = led.add_figure(
        "Payments that differ", float(len(off)), "count", ids, source_api="bookings"
    )
    if off or paid_n != due:
        verdict = run.t(
            f"You paid {ph(f_paid_n)} of the {ph(f_due_n)} instalments due so far, and {ph(f_off)} amounts differ from the contract; the total differs by {ph(f_td)}.",
            f"Sie haben {ph(f_paid_n)} der bisher fälligen {ph(f_due_n)} Raten bezahlt, {ph(f_off)} Beträge weichen vom Vertrag ab; das Total weicht um {ph(f_td)} ab.",
        )
        meaning = run.t(
            "so your payments do not fully follow the contract.",
            "Ihre Zahlungen entsprechen also nicht ganz dem Vertrag.",
        )
    else:
        verdict = run.t(
            f"You paid {ph(f_paid_n)} of the {ph(f_due_n)} instalments due so far, each equal to the contract amount; together {ph(f_tot)}.",
            f"Sie haben {ph(f_paid_n)} der bisher fälligen {ph(f_due_n)} Raten bezahlt, jede in Höhe des Vertragsbetrags; zusammen {ph(f_tot)}.",
        )
        meaning = run.t(
            "so you are exactly on schedule.", "Sie liegen also genau im Plan."
        )
    summary = run.t(
        f"Your contract sets {ph(f_count)} instalments of {ph(f_rate)}. {verdict} What this means: {meaning} {ph(f_left)} instalments are left, {ph(f_rest)} in total"
        + (f", the last on {last_s}." if last_s else ".")
        + " "
        "Your options: keep paying as scheduled, or repay early (the contract allows it at any time). This is a side-by-side of the contract and your payments, not a recommendation. "
        "Next step: pin this comparison to your dashboard, or ask me what an early repayment changes.",
        f"Ihr Vertrag sieht {ph(f_count)} Raten zu {ph(f_rate)} vor. {verdict} Das bedeutet: {meaning} Es bleiben {ph(f_left)} Raten, zusammen {ph(f_rest)}"
        + (f", die letzte am {last_s}." if last_s else ".")
        + " "
        "Ihre Möglichkeiten: wie geplant weiterzahlen oder vorzeitig zurückzahlen (laut Vertrag jederzeit möglich). Das ist eine Gegenüberstellung von Vertrag und Zahlungen, keine Empfehlung. "
        "Nächster Schritt: Sie können den Vergleich an Ihr Dashboard anheften oder mich fragen, was eine vorzeitige Rückzahlung ändert.",
    )
    children = [
        uispec.table(_headers(run, run.t("instalment contract", "Ratenvertrag")), rows),
        uispec.kpi(
            run.t("Still to pay under the contract", "Noch zu zahlen laut Vertrag"),
            f_rest,
        ),
    ]
    return _finish(run, entry, result, summary, children, ids)




async def _loans(run: Run) -> list[dict]:
    return (await run.bank.get("/loans")).get("items", [])


async def _interest_rows(run: Run, loan_id: str, quarters: int) -> list[dict]:
    data = await run.bank.get(
        "/loan-transactions",
        {
            "type": "interest",
            "from": (run.today - timedelta(days=400)).isoformat(),
            "to": run.today.isoformat(),
        },
    )
    rows = [i for i in data.get("items", []) if i["loan_id"] == loan_id]
    return sorted(rows, key=lambda i: i["value_date"])[-quarters:]


def _pct(text: str) -> float | None:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s?%\s*", str(text))
    return float(m.group(1)) if m else None


async def _offer(run: Run, entry: dict, result: dict) -> Ledger:
    doc, led = result["doc"], run.ledger
    number, amount = _ev(doc, "tranche"), _ev(doc, "amount")
    today_year, today_rate = (
        _ev(doc, "current_interest_year"),
        _ev(doc, "current_rate_pct"),
    )
    maturity = _ev(doc, "maturity")
    options = doc.rows("options")
    if not (number and amount and today_year and options):
        raise ValueError("offer not readable")
    loan = next((l for l in await _loans(run) if l["number"] == str(number[0])), None)
    if not loan:
        raise ValueError("tranche not found")
    tx = await _interest_rows(run, loan["loan_id"], 4)
    if len(tx) < 4:
        raise ValueError("not enough interest bookings")
    ids = [t["booking_id"] for t in tx if t.get("booking_id")]
    booked = _cents(sum(_num(t["amount"]) for t in tx))
    f_amt = _doc_fig(led, entry, "Offer: tranche amount", amount[0], amount[1])
    f_doc_today = _doc_fig(
        led, entry, "Offer: interest per year today", today_year[0], today_year[1]
    )
    f_real = led.add_figure(
        f"Interest booked, last four quarters (tranche {number[0]})",
        booked,
        "CHF",
        ids,
        source_api="loan-transactions",
    )
    f_rate = (
        _doc_fig(led, entry, "Offer: today's rate", today_rate[0], today_rate[1], "%")
        if today_rate
        else None
    )
    rows = [
        _row(
            run.t("Today (booked)", "Heute (gebucht)"),
            f_doc_today,
            f_real,
            _diff_fig(
                led,
                "Difference today: offer vs booked",
                booked - _num(today_year[0]),
                ids,
                "loan-transactions",
            ),
            ids,
        )
    ]
    per_year, wrong = [], []
    for row in options:
        name, rate_s, interest = (
            _row_ev(row, "option"),
            _row_ev(row, "rate"),
            _row_ev(row, "interest_per_year"),
        )
        term = _row_ev(row, "term")
        if not (name and rate_s and interest):
            continue
        label = f"{name[0]} - {rate_s[0]}" + (f" ({term[0]})" if term else "")
        f_i = _doc_fig(
            led, entry, f"Offer: interest per year, {name[0]}", interest[0], interest[1]
        )
        d = _num(interest[0]) - booked
        rows.append(
            _row(
                label,
                f_i,
                f_real,
                _diff_fig(
                    led,
                    f"Difference per year, {name[0]} vs booked today",
                    d,
                    ids,
                    "loan-transactions",
                ),
                ids,
            )
        )
        per_year.append((_num(interest[0]), f_i, d))
        p = _pct(str(rate_s[0]))
        if p is not None and abs(_num(amount[0]) * p / 100 - _num(interest[0])) >= 0.01:
            wrong.append(str(name[0]))
    if not per_year:
        raise ValueError("no options readable")
    lo, hi = min(per_year), max(per_year)
    f_lo = _diff_fig(
        led, "Lowest option vs booked today", lo[2], ids, "loan-transactions"
    )
    f_hi = _diff_fig(
        led, "Highest option vs booked today", hi[2], ids, "loan-transactions"
    )
    f_lov, f_hiv = lo[1], hi[1]
    f_cnt = _doc_fig(
        led,
        entry,
        "Options in the offer",
        len(per_year),
        options[0].cells["option"].evidence,
        "count",
    )
    recalc = run.t(
        " I recalculated the fixed-rate options (amount times rate): they agree with the offer."
        if not wrong
        else f" I recalculated the fixed-rate options (amount times rate): some of them do not agree with the offer.",
        " Ich habe die Festhypotheken nachgerechnet (Betrag mal Zinssatz): Sie stimmen mit der Offerte überein."
        if not wrong
        else f" Ich habe die Festhypotheken nachgerechnet (Betrag mal Zinssatz): einige davon stimmen nicht mit der Offerte überein.",
    )
    mat = swiss_date(_date(maturity[0])) if maturity else ""
    deadline, default = _ev(doc, "response_deadline"), _ev(doc, "new_term_start")
    dl = swiss_date(_date(deadline[0])) if deadline else ""
    start = swiss_date(_date(default[0])) if default else ""
    rate_part = run.t(f" at {ph(f_rate)}", f" zu {ph(f_rate)}") if f_rate else ""
    summary = run.t(
        f"Your tranche of {ph(f_amt)} matures on {mat}. Today it costs you {ph(f_real)} per year{rate_part}, as your last four interest bookings show (the offer says {ph(f_doc_today)}). "
        f"The offer lists {ph(f_cnt)} options with interest per year from {ph(f_lov)} to {ph(f_hiv)}, that is {ph(f_lo)} to {ph(f_hi)} against what you pay today. The SARON option is variable: its figure is only today's calculation.{recalc} "
        f"What this means: the options differ in how long the rate is fixed and what you pay per year. Your options: extend with one of the variants, repay part of the tranche at maturity, or give no instruction"
        + (f" - then the tranche moves to a SARON mortgage on {start}" if start else "")
        + (f"; the offer asks for your answer by {dl}" if dl else "")
        + ". This compares the offer's own figures with your bookings; it is not a recommendation and not a forecast. "
        "Next step: this decision is taken together with your advisor; I can prepare a summary for them to review (nothing is sent).",
        f"Ihre Tranche über {ph(f_amt)} läuft am {mat} aus. Heute kostet sie Sie {ph(f_real)} pro Jahr{rate_part}, wie Ihre letzten vier Zinsbuchungen zeigen (die Offerte nennt {ph(f_doc_today)}). "
        f"Die Offerte listet {ph(f_cnt)} Varianten mit Zinskosten pro Jahr von {ph(f_lov)} bis {ph(f_hiv)}, das sind {ph(f_lo)} bis {ph(f_hi)} gegenüber dem, was Sie heute zahlen. Die SARON-Variante ist variabel: Ihr Wert ist nur die Rechnung mit dem heutigen Satz.{recalc} "
        f"Das bedeutet: Die Varianten unterscheiden sich in der Zinsbindung und in den Kosten pro Jahr. Ihre Möglichkeiten: mit einer der Varianten verlängern, bei Fälligkeit einen Teil zurückzahlen oder keine Weisung geben"
        + (
            f" - dann wird die Tranche per {start} in eine SARON-Hypothek überführt"
            if start
            else ""
        )
        + (f"; die Offerte bittet um Ihre Antwort bis {dl}" if dl else "")
        + ". Das vergleicht die Zahlen der Offerte mit Ihren Buchungen; es ist keine Empfehlung und keine Prognose. "
        "Nächster Schritt: Diesen Entscheid treffen Sie zusammen mit Ihrer Beraterin oder Ihrem Berater; ich kann eine Zusammenfassung vorbereiten, die Sie prüfen (es wird nichts gesendet).",
    )
    children = [
        uispec.table(_headers(run, run.t("offer, per year", "Offerte, pro Jahr")), rows)
    ]
    return _finish(
        run,
        entry,
        result,
        summary,
        children,
        ids,
        "Mortgage decisions and renewal offers are agreed with your advisor.",
    )


async def _framework(run: Run, entry: dict, result: dict) -> Ledger:
    doc, led = result["doc"], run.ledger
    loans = {l["number"]: l for l in await _loans(run)}
    rows, ids, rate_rows, notes = [], [], [], []
    for row in doc.rows("tranches"):
        tr, amt, rate = (
            _row_ev(row, "tranche"),
            _row_ev(row, "amount"),
            _row_ev(row, "rate"),
        )
        loan = loans.get(str(tr[0])) if tr else None
        if not (tr and amt and rate and loan):
            continue
        tx = await _interest_rows(run, loan["loan_id"], 1)
        f_c = _doc_fig(led, entry, f"Contract: amount tranche {tr[0]}", amt[0], amt[1])
        bal = _cents(_num(loan["balance"]))
        f_b = led.add_figure(
            f"Balance today, tranche {tr[0]}", bal, "CHF", source_api="loans"
        )
        f_d = _diff_fig(
            led,
            f"Balance vs contract, tranche {tr[0]}",
            bal - _num(amt[0]),
            [],
            "loans",
        )
        rows.append(_row(f"{tr[0]}", f_c, f_b, f_d, []))
        if tx:
            ids += [t["booking_id"] for t in tx if t.get("booking_id")]
            booked_rate = _num(tx[-1]["interest_rate"])
            contract_rate = _pct(str(rate[0]))
            f_br = led.add_figure(
                f"Rate booked last quarter, tranche {tr[0]}",
                booked_rate,
                "%",
                [t["booking_id"] for t in tx],
                source_api="loan-transactions",
            )
            if contract_rate is not None:
                f_cr = _doc_fig(
                    led,
                    entry,
                    f"Contract: rate tranche {tr[0]}",
                    contract_rate,
                    rate[1],
                    "%",
                )
                f_rd = led.add_figure(
                    f"Rate difference, tranche {tr[0]}",
                    round(booked_rate - contract_rate, 2),
                    "%",
                    [t["booking_id"] for t in tx],
                    source_api="loan-transactions",
                )
                rate_rows.append(
                    {
                        "cells": [
                            f"{tr[0]}",
                            {"fig": f_cr},
                            {"fig": f_br},
                            {"fig": f_rd},
                        ],
                        "booking_ids": [t["booking_id"] for t in tx],
                    }
                )
            else:
                notes.append(str(tr[0]))
    if not rows:
        raise ValueError("no tranches to compare")
    amort = _ev(doc, "amortisation_per_quarter")
    f_am = (
        _doc_fig(led, entry, "Contract: amortisation per quarter", amort[0], amort[1])
        if amort
        else None
    )
    am_line = run.t(
        f" The contract provides for amortisation of {ph(f_am)} per quarter, which explains why a balance can be below the contract amount."
        if f_am
        else "",
        f" Der Vertrag sieht eine Amortisation von {ph(f_am)} pro Quartal vor; das erklärt, warum ein Saldo unter dem Vertragsbetrag liegen kann."
        if f_am
        else "",
    )
    saron = (
        run.t(
            f" For the variable tranche the contract names no fixed rate, so it is not compared.",
            f" Bei der variablen Tranche nennt der Vertrag keinen festen Satz, deshalb wird sie nicht verglichen.",
        )
        if notes
        else ""
    )
    summary = run.t(
        f"Contract and account side by side: the table shows each tranche's amount in the contract against its balance today, and the contract rate against the rate booked last quarter.{am_line}{saron} "
        "What this means: where the balance is lower, you have amortised since the contract date. This is a side-by-side, not a recommendation and not a forecast. "
        "Next step: ask me when each tranche matures, or bring in your advisor for decisions on the mortgage.",
        f"Vertrag und Konto nebeneinander: Die Tabelle zeigt je Tranche den Vertragsbetrag gegenüber dem heutigen Saldo und den Vertragszins gegenüber dem im letzten Quartal gebuchten Zins.{am_line}{saron} "
        "Das bedeutet: Wo der Saldo tiefer ist, haben Sie seit dem Vertragsdatum amortisiert. Das ist eine Gegenüberstellung, keine Empfehlung und keine Prognose. "
        "Nächster Schritt: Fragen Sie mich, wann welche Tranche fällig wird, oder ziehen Sie für Hypothekenentscheide Ihre Beratung bei.",
    )
    children = [uispec.table(_headers(run, run.t("amount", "Betrag")), rows)]
    if rate_rows:
        children.append(
            uispec.table(
                [
                    run.t("Tranche", "Tranche"),
                    run.t("Contract rate", "Vertragszins"),
                    run.t("Booked rate", "Gebuchter Zins"),
                    run.t("Difference", "Differenz"),
                ],
                rate_rows,
            )
        )
    return _finish(
        run,
        entry,
        result,
        summary,
        children,
        ids,
        "Mortgage decisions and renewal offers are agreed with your advisor.",
    )


BUILDERS = {
    "insurance_policy": _policy,
    "rental_contract": _rental,
    "instalment_contract": _instalments,
    "renewal_offer": _offer,
    "mortgage_contract": _framework,
}


async def contract_vs_reality(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    doc_type = result["public"]["doc_type"]
    if doc_type in DELEGATED:
        return await doc_match(run, params)
    builder = BUILDERS.get(doc_type)
    if not builder:
        raise ValueError("nothing to compare for this document type")
    return await builder(run, entry, result)
