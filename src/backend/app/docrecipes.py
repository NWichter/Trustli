
from __future__ import annotations

import re
from calendar import monthrange
from datetime import date
from decimal import Decimal

from . import analysis, docinfo, docstore, memory, uispec
from .ledger import Ledger
from .recipes import Run, ph

MONTHS = {
    "january": 1,
    "jan": 1,
    "januar": 1,
    "february": 2,
    "feb": 2,
    "februar": 2,
    "march": 3,
    "mar": 3,
    "märz": 3,
    "maerz": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "mai": 5,
    "june": 6,
    "jun": 6,
    "juni": 6,
    "july": 7,
    "jul": 7,
    "juli": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "oktober": 10,
    "okt": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
    "dezember": 12,
    "dez": 12,
}


def swiss_date(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def end_of_month(y: int, m: int) -> date:
    return date(y, m, monthrange(y, m)[1])


def add_months(y: int, m: int, delta: int) -> tuple[int, int]:
    idx = y * 12 + (m - 1) + delta
    return idx // 12, idx % 12 + 1


async def _doc(run: Run, document_id: str) -> tuple[dict, dict]:
    entry = await docstore.get(run.bank.token or "", document_id)
    result = await docinfo.analyze(run.bank.token or "", entry, run.bank)
    return entry, result


def _fields(result: dict) -> dict:
    return {f["name"]: f for f in result["public"]["fields"]}


def _typed(result: dict, name: str):
    f = _fields(result).get(name)
    if not f or not f["verified"]:
        return None
    return docinfo._typed(f["value"], name)


def _dec(value) -> float | None:
    return float(value) if isinstance(value, Decimal) else None


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


LEVELS = {1: "first", 2: "second", 3: "third"}
LEVELS_DE = {1: "erste", 2: "zweite", 3: "dritte"}
INSTALMENTS = {"2": "two", "3": "three", "4": "four", "6": "six", "12": "twelve"}


INSTALMENTS_DE = {"2": "zwei", "3": "drei", "4": "vier", "6": "sechs", "12": "zwölf"}


def _instalment_offer(result: dict, text: str) -> tuple[str, str] | None:
    inst = re.search(
        r"(\d+)\s*Monatsraten",
        str(_fields(result).get("instalment_offer", {}).get("value") or text),
    )
    if not (_fields(result).get("instalment_offer") or inst):
        return None
    n_en = INSTALMENTS.get(inst.group(1), "") if inst else ""
    n_de = INSTALMENTS_DE.get(inst.group(1), "") if inst else ""
    return (
        f" (for example {n_en} monthly instalments without further fees)" if n_en else "",
        f" (zum Beispiel {n_de} Monatsraten ohne weitere Gebühren)" if n_de else "",
    )


def long_date(d: date, lang: str = "en") -> str:
    from . import payday

    return f"{payday.day_label(d, lang)} {d.year}"


def _explain_letter(
    run: Run,
    entry: dict,
    result: dict,
    f: dict,
    fid: str,
    total,
    creditor,
    pay_by,
    status: str,
) -> str:
    led = run.ledger
    inv = _dec(_typed(result, "invoice_amount"))
    fee = _dec(_typed(result, "reminder_fee"))
    level = _typed(result, "reminder_level")
    text = entry.get("text") or ""
    parts_en, parts_de = [], []
    level_en = f"the {LEVELS[level]}" if level in LEVELS else "a"
    level_de = f"die {LEVELS_DE[level]}" if level in LEVELS_DE else "eine"
    parts_en.append(f"This is {level_en} payment reminder from {creditor}.")
    parts_de.append(f"Das ist {level_de} Mahnung von {creditor}.")
    if inv is not None and fee is not None:
        f_inv = led.add_figure(
            "Reminder: invoice amount",
            inv,
            "CHF",
            source_document=entry["filename"],
            source_quote=(f.get("invoice_amount") or {}).get("evidence"),
        )
        f_fee = led.add_figure(
            "Reminder: fee",
            fee,
            "CHF",
            source_document=entry["filename"],
            source_quote=(f.get("reminder_fee") or {}).get("evidence"),
        )
        parts_en.append(
            f"The invoice of {ph(f_inv)} plus a reminder fee of {ph(f_fee)} makes {ph(fid)}, payable by {long_date(pay_by)}."
        )
        parts_de.append(
            f"Die Rechnung über {ph(f_inv)} plus {ph(f_fee)} Mahngebühr ergibt {ph(fid)}, zahlbar bis {long_date(pay_by, 'de')}."
        )
        led.must_use += [f_inv, f_fee]
    else:
        parts_en.append(f"The total is {ph(fid)}, payable by {long_date(pay_by)}.")
        parts_de.append(
            f"Der Gesamtbetrag ist {ph(fid)}, zahlbar bis {long_date(pay_by, 'de')}."
        )
    if re.search(r"inkasso|collection", text, re.I):
        parts_en.append(
            "If nothing is paid by then, the practice says it will hand the claim to a collection agency, which brings additional costs."
        )
        parts_de.append(
            "Ohne Zahlung bis dann gibt die Praxis die Forderung nach eigenen Angaben an ein Inkassobüro weiter, was zusätzliche Kosten verursacht."
        )
    offer = _instalment_offer(result, text)
    if offer:
        parts_en.append(
            f"The practice also offers to pay in instalments{offer[0]} if you contact them by phone or e-mail by {long_date(pay_by)}."
        )
        parts_de.append(
            f"Die Praxis bietet auch Ratenzahlung an{offer[1]}, wenn Sie sich bis {long_date(pay_by, 'de')} telefonisch oder per E-Mail melden."
        )
    parts_en.append(status)
    parts_de.append(status)
    parts_en.append("I can prepare the payment for you to review; nothing is paid.")
    parts_de.append(
        "Ich kann die Zahlung zur Kontrolle vorbereiten; es wird nichts bezahlt."
    )
    return run.t(" ".join(parts_en), " ".join(parts_de))


async def reminder_status(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    f = _fields(result)
    total, pay_by = _dec(_typed(result, "total_due")), _date(_typed(result, "pay_by"))
    creditor = f.get("creditor", {}).get("value") or "the creditor"
    if total is None or pay_by is None:
        raise ValueError("not a payment reminder")
    led = run.ledger
    fid = led.add_figure(
        "Reminder: total due", total, "CHF", source_document=entry["filename"]
    )
    match = result["match"]
    paid = bool(match and match.status != "not_found" and match.booking_ids)
    if paid:
        pid = led.add_figure(
            "Account: payment booked",
            float(match.actual or 0),
            "CHF",
            match.booking_ids[:20],
            source_api="bookings",
        )
        status = run.t(
            f"A payment of {ph(pid)} was already booked on your account.",
            f"Eine Zahlung von {ph(pid)} wurde bereits auf Ihrem Konto gebucht.",
        )
    elif match and match.status == "scheduled":
        sched = swiss_date(_date(match.details.get("scheduled_due_date")) or pay_by)
        status = run.t(
            f"It is scheduled but not paid yet (due {sched}).",
            f"Die Zahlung ist geplant, aber noch nicht bezahlt (fällig am {sched}).",
        )
    else:
        status = run.t(
            "No payment for this invoice is booked on your account yet.",
            "Auf Ihrem Konto ist noch keine Zahlung zu dieser Rechnung gebucht.",
        )
    if params.get("explain"):
        summary = _explain_letter(
            run, entry, result, f, fid, total, creditor, pay_by, status
        )
    else:
        offer = _instalment_offer(result, entry.get("text") or "")
        summary = run.t(
            f"You owe {ph(fid)} to {creditor}, payable by {swiss_date(pay_by)}. {status} "
            + (
                f"Yes, you can pay it in instalments{offer[0]}: contact them by phone or e-mail by {swiss_date(pay_by)}. Or pay it in full by then."
                if offer
                else "Your options: pay it in full by then, or ask the creditor about paying in instalments."
            )
            + " I can prepare the payment for you to review; nothing is paid.",
            f"Sie schulden {creditor} {ph(fid)}, zahlbar bis {swiss_date(pay_by)}. {status} "
            + (
                f"Ja, Ratenzahlung ist möglich{offer[1]}: melden Sie sich bis {swiss_date(pay_by)} telefonisch oder per E-Mail. Oder Sie bezahlen bis dann vollständig."
                if offer
                else "Ihre Möglichkeiten: bis dann vollständig bezahlen oder beim Gläubiger Ratenzahlung anfragen."
            )
            + " Ich kann die Zahlung zur Kontrolle vorbereiten; es wird nichts bezahlt.",
        )
    led.must_use = [fid]
    led.fixed_text = True
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        uispec.kpi(run.t("Total due", "Total fällig"), fid),
    )
    out = run.finish(
        "doc_reminder_status",
        {},
        summary,
        spec,
        [],
        count=len(match.booking_ids) if match else 0,
    )
    out.documents[entry["id"]] = entry["filename"]
    if match:
        out.booking_ids.update(match.booking_ids)
    return out


def _target_month(question: str, today: date) -> tuple[int, int] | None:
    m = re.search(r"(?:end of|ende|per|auf|im|in|on)\s+([A-Za-zäÄ]+)", question, re.I)
    if not m or m.group(1).lower() not in MONTHS:
        return None
    month = MONTHS[m.group(1).lower()]
    return (today.year if month > today.month else today.year + 1), month


async def notice_period(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    months = _typed(result, "notice_months")
    if not isinstance(months, int):
        raise ValueError("no notice period in this document")
    led = run.ledger
    nid = led.add_figure(
        "Notice period in months",
        float(months),
        "count",
        source_document=entry["filename"],
    )
    target = _target_month(params.get("question", ""), run.today)
    if target is None:
        y, m = add_months(run.today.year, run.today.month, months)
        while m == 12:
            y, m = add_months(y, m, 1)
    else:
        y, m = target
    end = end_of_month(y, m)
    if m == 12:
        summary = run.t(
            f"The notice period is {ph(nid)} months to the end of any month except December, so the contract cannot end on {swiss_date(end)}.",
            f"Die Kündigungsfrist beträgt {ph(nid)} Monate auf jedes Monatsende, ausgenommen Ende Dezember; ein Ende per {swiss_date(end)} ist nicht möglich.",
        )
    else:
        ny, nm = add_months(y, m, -months)
        deadline = end_of_month(ny, nm)
        late = deadline < run.today
        summary = run.t(
            f"The notice period is {ph(nid)} months, to the end of any month except December. To end the contract on {swiss_date(end)}, your notice must reach the landlord by {swiss_date(deadline)}."
            + (" That date has already passed." if late else ""),
            f"Die Kündigungsfrist beträgt {ph(nid)} Monate auf jedes Monatsende, ausgenommen Ende Dezember. Für ein Vertragsende per {swiss_date(end)} muss Ihre Kündigung bis {swiss_date(deadline)} beim Vermieter eintreffen."
            + (" Dieses Datum ist bereits vorbei." if late else ""),
        )
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        uispec.kpi(run.t("Notice period (months)", "Kündigungsfrist (Monate)"), nid),
    )
    out = run.finish("doc_notice_period", {}, summary, spec, [], count=0)
    out.documents[entry["id"]] = entry["filename"]
    return out


async def rent_share(run: Run, params: dict) -> Ledger:
    orders = (await run.bank.get("/standing-orders")).get("items", [])
    rent_orders = [
        o for o in orders if re.search(r"miete|rent", o.get("message") or "", re.I)
    ]
    start = analysis.months_back(run.today, 3)[0]
    rows = await analysis.fetch_bookings(run.bank, start, run.today.isoformat())
    ids = {o["standing_order_id"] for o in rent_orders}
    rent = sorted(
        [r for r in rows if r["amount"] < 0 and r["standing_order_id"] in ids],
        key=lambda r: r["date"],
    )
    salary = sorted(
        [r for r in rows if r["type"] == "salary" and r["amount"] > 0],
        key=lambda r: r["date"],
    )
    if not rent or not salary:
        raise ValueError("rent or salary not found")
    led = run.ledger
    r, s = rent[-1], salary[-1]
    f_rent = led.add_figure(f"Rent {r['date']}", abs(r["amount"]), "CHF", [r["id"]])
    f_sal = led.add_figure(f"Net salary {s['date']}", s["amount"], "CHF", [s["id"]])
    f_pct = led.add_figure(
        "Rent as share of net salary",
        round(abs(r["amount"]) / s["amount"] * 100, 2),
        "%",
        [r["id"], s["id"]],
    )
    summary = run.t(
        f"Your last rent payment of {ph(f_rent)} is {ph(f_pct)} of your last net salary of {ph(f_sal)}.",
        f"Ihre letzte Mietzahlung von {ph(f_rent)} entspricht {ph(f_pct)} Ihres letzten Nettolohns von {ph(f_sal)}.",
    )
    split = memory.rent_split()
    if split:
        other, entry = split
        mine = round(abs(r["amount"]) * (1 - other), 2)
        f_mine = led.add_figure(
            f"Your share of the rent (from your memory: {entry['text'][:50]})",
            mine,
            "CHF",
            [r["id"]],
        )
        f_mine_pct = led.add_figure(
            "Your rent share of net salary (from your memory)",
            round(mine / s["amount"] * 100, 2),
            "%",
            [r["id"], s["id"]],
        )
        summary += run.t(
            f" From your memory (“{entry['text']}”): your share would be {ph(f_mine)}, which is {ph(f_mine_pct)} of your net salary. This is a what-if from your note, not from your bookings.",
            f" Aus Ihrer Erinnerung (“{entry['text']}”): Ihr Anteil wäre {ph(f_mine)}, das sind {ph(f_mine_pct)} Ihres Nettolohns. Das ist eine Annahme aus Ihrer Notiz, nicht aus Ihren Buchungen.",
        )
    spec = uispec.stack(
        uispec.kpi(run.t("Rent share of net salary", "Mietanteil am Nettolohn"), f_pct),
        uispec.kpi(run.t("Rent", "Miete"), f_rent),
        uispec.kpi(run.t("Net salary", "Nettolohn"), f_sal),
    )
    return run.finish("rent_share", {}, summary, spec, [r, s])


async def policy_benefit(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    f = _fields(result).get("fitness_benefit")
    if not f or not f["verified"]:
        raise ValueError("no fitness benefit in this document")
    text = str(f["value"])
    pct = re.search(r"(\d+(?:\.\d+)?)\s?%", text)
    cap = re.search(r"CHF\s?(\d[\d']*(?:\.\d+)?)", text)
    if not pct or not cap:
        raise ValueError("benefit not readable")
    led = run.ledger
    p = led.add_figure(
        "Policy: fitness refund share",
        float(pct.group(1)),
        "%",
        source_document=entry["filename"],
    )
    c = led.add_figure(
        "Policy: fitness refund cap per year",
        float(cap.group(1).replace("'", "")),
        "CHF",
        source_document=entry["filename"],
    )
    insurer = _fields(result).get("insurer", {}).get("value") or "your insurer"
    summary = run.t(
        f'Yes. Your policy with {insurer} refunds {ph(p)} of the cost of recognised fitness centres and courses, up to {ph(c)} per calendar year. Policy text: "{text}".',
        f'Ja. Ihre Police bei {insurer} erstattet {ph(p)} der Kosten für anerkannte Fitnesscenter und Kurse, höchstens {ph(c)} pro Kalenderjahr. Policentext: "{text}".',
    )
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        uispec.kpi(run.t("Refund share", "Rückerstattung"), p),
        uispec.kpi(run.t("Cap per year", "Maximum pro Jahr"), c),
    )
    out = run.finish("doc_policy_benefit", {}, summary, spec, [], count=0)
    out.documents[entry["id"]] = entry["filename"]
    return out


async def offer_default(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    f = _fields(result)
    deadline, start = (
        _date(_typed(result, "response_deadline")),
        _date(_typed(result, "new_term_start")),
    )
    action = f.get("default_action")
    raw = (
        f.get("amount", {}).get("value")
        if f.get("amount", {}).get("verified")
        else None
    )
    try:
        amount = (
            float(str(raw).replace("'", "").replace("’", ""))
            if raw is not None
            else None
        )
    except ValueError:
        amount = None
    if not action or not action["verified"] or deadline is None or amount is None:
        raise ValueError("no default action in this document")
    quote = action.get("evidence") or str(action["value"])
    led = run.ledger
    fid = led.add_figure(
        "Offer: tranche amount",
        amount,
        "CHF",
        source_document=entry["filename"],
        source_quote=quote,
    )
    when = swiss_date(start) if start else ""
    summary = run.t(
        f"If you do not answer by {swiss_date(deadline)}, the bank automatically moves your tranche of {ph(fid)} into a SARON mortgage"
        + (f" on {when}" if when else "")
        + ". The SARON rate is variable, so your interest then changes with the reference rate. "
        "This is what the offer states; I do not recommend an option. Decisions on the offer are taken together with your advisor.",
        f"Wenn Sie bis {swiss_date(deadline)} nicht antworten, überführt die Bank Ihre Tranche über {ph(fid)} automatisch in eine SARON-Hypothek"
        + (f" per {when}" if when else "")
        + ". Der SARON-Zins ist variabel, Ihre Zinsen ändern sich dann mit dem Referenzzinssatz. "
        "So steht es in der Offerte; ich empfehle keine Variante. Entscheide zur Offerte treffen Sie zusammen mit Ihrer Beraterin oder Ihrem Berater.",
    )
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        uispec.kpi(
            run.t("Tranche moved without a reply", "Tranche ohne Antwort überführt"),
            fid,
        ),
    )
    out = run.finish("doc_offer_default", {}, summary, spec, [], count=0)
    out.documents[entry["id"]] = entry["filename"]
    return out


async def doc_match(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    match = result["match"]
    if not match or not match.applicable or match.expected is None:
        raise ValueError("nothing to compare")
    led = run.ledger
    exp = led.add_figure(
        f"Document: {result['public']['doc_type']} amount",
        float(match.expected),
        "CHF",
        source_document=entry["filename"],
    )
    if match.actual is None or not match.booking_ids:
        summary = run.t(
            f"No. The document shows {ph(exp)}, but I found no matching booking on your account.",
            f"Nein. Das Dokument nennt {ph(exp)}, aber ich habe keine passende Buchung auf Ihrem Konto gefunden.",
        )
        spec = uispec.stack(
            {"type": "doc_card", "doc_id": entry["id"]},
            uispec.kpi(run.t("Document", "Dokument"), exp),
        )
        out = run.finish("doc_match", {}, summary, spec, [], count=0)
    else:
        act = led.add_figure(
            "Account: booked amount",
            float(match.actual),
            "CHF",
            match.booking_ids[:50],
            source_api="bookings",
        )
        n = led.add_figure(
            "Number of matching bookings",
            float(len(match.booking_ids)),
            "count",
            match.booking_ids[:50],
            source_api="bookings",
        )
        if match.status == "matches":
            summary = run.t(
                f"Yes, they match. The document shows {ph(exp)} and your account shows {ph(act)} ({ph(n)} bookings).",
                f"Ja, die Beträge stimmen überein. Das Dokument nennt {ph(exp)}, Ihr Konto zeigt {ph(act)} ({ph(n)} Buchungen).",
            )
        else:
            diff = led.add_figure(
                "Difference document vs account",
                abs(float(match.actual) - float(match.expected)),
                "CHF",
                match.booking_ids[:50],
                source_api="bookings",
            )
            summary = run.t(
                f"No, they differ. The document shows {ph(exp)}, your account shows {ph(act)}; the difference is {ph(diff)}.",
                f"Nein, es gibt eine Abweichung. Das Dokument nennt {ph(exp)}, Ihr Konto zeigt {ph(act)}; die Differenz beträgt {ph(diff)}.",
            )
        spec = uispec.stack(
            {"type": "doc_card", "doc_id": entry["id"]},
            {"type": "compare", "before_fig": exp, "after_fig": act},
        )
        out = run.finish(
            "doc_match", {}, summary, spec, [{"id": b} for b in match.booking_ids]
        )
    out.documents[entry["id"]] = entry["filename"]
    return out


async def child_allowance(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    allowance = _typed(result, "child_allowance")
    match = result["match"]
    if allowance is None or not match or match.expected is None:
        raise ValueError("no child allowance on the document")
    led = run.ledger
    fa = led.add_figure(
        "Child allowance on the payslip",
        float(allowance),
        "CHF",
        source_document=entry["filename"],
    )
    fp = led.add_figure(
        "Payout on the payslip",
        float(match.expected),
        "CHF",
        source_document=entry["filename"],
    )
    inside = bool(match.details.get("child_allowance_in_payout"))
    credited = bool(match.details.get("child_allowance_credited")) and bool(
        match.booking_ids
    )
    if inside:
        summary = run.t(
            f"Yes, the child allowance of {ph(fa)} is included in the payout of {ph(fp)}"
            + (
                ", and the full payout was credited to your account."
                if credited
                else "."
            ),
            f"Ja, die Kinderzulage von {ph(fa)} ist in der Auszahlung von {ph(fp)} enthalten"
            + (" und wurde mit dem Lohn gutgeschrieben." if credited else "."),
        )
    else:
        summary = run.t(
            f"No, the child allowance of {ph(fa)} is not part of the payout of {ph(fp)}.",
            f"Nein, die Kinderzulage von {ph(fa)} ist nicht in der Auszahlung von {ph(fp)} enthalten.",
        )
    led.must_use = [fa, fp]
    led.fixed_text = True
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        uispec.kpi(run.t("Child allowance", "Kinderzulage"), fa),
    )
    out = run.finish(
        "doc_child_allowance", {}, summary, spec, [{"id": b} for b in match.booking_ids]
    )
    out.documents[entry["id"]] = entry["filename"]
    return out


DEDUCTION_LINE = re.compile(
    r"^\s*(?:\d{3,5}\s+)?(?P<name>[A-Za-zÄÖÜäöü][^\n]*?)\s+(?:[\d'’]+\.\d{2}\s+)?(?:\d+(?:[.,]\d+)?\s*%\s+)?-\s?(?P<amt>[\d'’]+\.\d{2})(?:\s+-\s?[\d'’]+\.\d{2})?\s*$",
    re.M,
)
DEDUCTION_Q = re.compile(
    r"\b(deductions?|abz(ü|ue)ge?|abzug|biggest|largest|highest|smallest|gr(ö|oe)(ß|ss)te\w*|h(ö|oe)chste\w*|kleinste\w*)\b"
    r"|\b(net|netto)\b.{0,40}\b(lower|less|weniger|tiefer|kleiner)\b",
    re.I,
)


def deduction_lines(text: str) -> list[tuple[str, float, str]]:
    """(name, monthly amount, line) for each employee deduction between 'Abzüge' and 'Total Abzüge'."""
    t = "\n".join(
        " ".join(line.replace("|", " ").split()) for line in (text or "").splitlines()
    )
    a = re.search(r"Abz(ü|ue)ge Arbeitnehmer|Abz(ü|ue)ge\b", t)
    b = re.search(r"Total Abz(ü|ue)ge", t)
    if not a or not b or b.start() <= a.end():
        return []
    out = []
    for m in DEDUCTION_LINE.finditer(t[a.end() : b.start()]):
        name = re.sub(r"\s+[\d'’]+\.\d{2}$", "", m.group("name").strip())
        name = name.split(",")[0].strip()
        out.append(
            (
                name,
                float(m.group("amt").replace("'", "").replace("’", "")),
                m.group(0).strip(),
            )
        )
    return out


LINE_SYNONYMS = {
    "pension": "pensionskasse",
    "pensionskasse": "bvg",
    "bvg": "pensionskasse",
    "unemployment": "alv",
    "accident": "nbu",
    "unfall": "nbu",
    "krankentaggeld": "ktg",
    "sickness": "ktg",
    "ahv": "ahv",
    "quellensteuer": "quellensteuer",
}


def _named_lines(question: str, figs: list) -> list:
    words = {w.lower() for w in re.findall(r"[A-Za-zÄÖÜäöü]{3,}", question or "")}
    words |= {LINE_SYNONYMS[w] for w in list(words) if w in LINE_SYNONYMS}
    out = []
    for n, f, v in figs:
        toks = {t.lower() for t in re.findall(r"[A-Za-zÄÖÜäöü]{3,}", n)}
        if toks & words and (n, f, v) not in out:
            out.append((n, f, v))
    return out


async def payslip_deductions(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    lines = deduction_lines(entry.get("text") or "")
    if not lines:
        raise ValueError("no deduction lines on the document")
    led = run.ledger
    fn = entry["filename"]
    figs = [
        (
            n,
            led.add_figure(
                f"Deduction {n}", v, "CHF", source_document=fn, source_quote=q[:120]
            ),
            v,
        )
        for n, v, q in lines
    ]
    figs.sort(key=lambda x: -x[2])
    gross, total, net = (
        _typed(result, k) for k in ("gross", "total_deductions", "net")
    )
    fg = (
        led.add_figure(
            "Gross salary on the payslip", float(gross), "CHF", source_document=fn
        )
        if gross is not None
        else None
    )
    ft = (
        led.add_figure(
            "Total deductions on the payslip",
            float(abs(total)),
            "CHF",
            source_document=fn,
        )
        if total is not None
        else None
    )
    fnet = (
        led.add_figure(
            "Net salary on the payslip", float(net), "CHF", source_document=fn
        )
        if net is not None
        else None
    )
    named = _named_lines(params.get("question") or "", figs)
    allowance = (
        _typed(result, "child_allowance")
        if re.search(r"kinderzulage|child allowance|family allowance", params.get("question") or "", re.I)
        else None
    )
    if named or allowance is not None:
        parts = []
        if allowance is not None:
            fa = led.add_figure(
                "Child allowance on the payslip", float(allowance), "CHF", source_document=fn
            )
            parts.append(run.t(f"child allowance {ph(fa)} per month", f"Kinderzulage {ph(fa)} pro Monat"))
        for n, f, _ in named:
            parts.append(run.t(f"{n} deduction {ph(f)}", f"Abzug {n} {ph(f)}"))
        summary = run.t("On this payslip: ", "Auf dieser Lohnabrechnung: ") + "; ".join(parts) + "."
        rows = [{"cells": [n, {"fig": f}], "booking_ids": []} for n, f, _ in figs]
        led.must_use = [f for _, f, _ in named][:2] + ([fa] if allowance is not None else [])
        led.fixed_text = True
        spec = uispec.stack(
            {"type": "doc_card", "doc_id": entry["id"]},
            uispec.table([run.t("Deduction", "Abzug"), "CHF"], rows),
        )
        out = run.finish("doc_payslip_deductions", {}, summary, spec, [])
        out.documents[entry["id"]] = fn
        return out
    big, small = figs[0], figs[-1]
    smallest = bool(
        re.search(
            r"smallest|kleinste|lowest|tiefste", params.get("question") or "", re.I
        )
    )
    pick = small if smallest else big
    head = ""
    if fg and ft and fnet:
        head = run.t(
            f"Gross {ph(fg)} minus deductions {ph(ft)} gives net {ph(fnet)}. ",
            f"Brutto {ph(fg)} minus Abzüge {ph(ft)} ergibt netto {ph(fnet)}. ",
        )
    summary = head + run.t(
        f"The {'smallest' if smallest else 'biggest'} deduction is {pick[0]} with {ph(pick[1])}"
        + (
            ""
            if smallest or len(figs) < 2
            else f", then {figs[1][0]} with {ph(figs[1][1])}"
        )
        + ".",
        f"Der {'kleinste' if smallest else 'grösste'} Abzug ist {pick[0]} mit {ph(pick[1])}"
        + (
            ""
            if smallest or len(figs) < 2
            else f", danach {figs[1][0]} mit {ph(figs[1][1])}"
        )
        + ".",
    )
    rows = [{"cells": [n, {"fig": f}], "booking_ids": []} for n, f, _ in figs]
    led.must_use = [pick[1]]
    led.fixed_text = True
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        uispec.table([run.t("Deduction", "Abzug"), "CHF"], rows),
    )
    out = run.finish("doc_payslip_deductions", {}, summary, spec, [])
    out.documents[entry["id"]] = fn
    return out



FIELD_WORDS = [
    (r"deposit|anzahlung", ("deposit",), ("Deposit", "Anzahlung")),
    (
        r"\brest\b|remaining|balance due|restzahlung|restbetrag|the rest",
        ("balance_due",),
        ("Rest", "Restzahlung"),
    ),
    (r"amorti", ("amortisation",), ("Amortisation", "Amortisation")),
    (r"interest|zins", ("interest",), ("Interest", "Zinsen")),
    (r"premium|prämie|praemie", ("premium",), ("Premium", "Prämie")),
    (r"franchise|deductible", ("franchise",), ("Deductible", "Franchise")),
    (r"total price|gesamtpreis|total cost|kostet|cost", ("total_price",), ("Total", "Total")),
]
WHEN_Q = re.compile(r"\b(when|by when|due|until|bis wann|wann|fällig|deadline|frist|spätestens)\b", re.I)
WHY_RATE_Q = re.compile(
    r"\b(why|warum|wieso|weshalb)\b.{0,80}\b(interest|zins\w*)\b.{0,60}\b(lower|higher|less|more|tiefer|höher|weniger|mehr|gesunken|gestiegen|fell|rose|dropped)\b"
    r"|\b(interest|zins\w*)\b.{0,40}\b(lower|higher|tiefer|höher|gesunken|gestiegen)\b.{0,40}\b(why|warum|wieso)\b",
    re.I,
)
FIELD_Q = re.compile("|".join(w for w, _, _ in FIELD_WORDS), re.I)

LABELS = {
    "deposit": ("Deposit", "Anzahlung"),
    "balance_due": ("Rest", "Restzahlung"),
    "balance_due_date": ("Rest due by", "Restzahlung fällig bis"),
    "total_interest": ("Interest in total", "Zinsen total"),
    "total_amortisation": ("Amortisation in total", "Amortisation total"),
    "total_price": ("Total price", "Gesamtpreis"),
}


def _label(name: str, de: bool) -> str:
    if name in LABELS:
        return LABELS[name][1 if de else 0]
    return name.replace("_", " ").capitalize()


async def doc_fields(run: Run, params: dict) -> Ledger:
    entry, result = await _doc(run, params["document_id"])
    q = str(params.get("question") or "")
    de = run.lang == "de"
    fields = {f["name"]: f for f in result["public"]["fields"] if f.get("verified")}
    led = run.ledger
    led.doc_tokens.update(str(f.get("display") or "") for f in fields.values())
    if WHY_RATE_Q.search(q):
        posts: dict[str, list[dict]] = {}
        for name, f in fields.items():
            m = re.match(r"postings\[(\d+)\]\.(\w+)", name)
            if m:
                posts.setdefault(m.group(1), {})[m.group(2)] = f
        by_tr: dict[str, list[dict]] = {}
        for _, row in sorted(posts.items(), key=lambda kv: int(kv[0])):
            tr = str((row.get("tranche") or {}).get("value") or "")
            if tr and "rate_pct" in row and "interest" in row:
                by_tr.setdefault(tr, []).append(row)
        moving = [
            (tr, rows)
            for tr, rows in by_tr.items()
            if len({str(r["rate_pct"]["value"]) for r in rows}) > 1
        ]
        if moving:
            tr, rows = moving[0]
            rates = []
            for r in rows:
                v = float(docinfo._typed(r["rate_pct"]["value"], "rate_pct"))
                if not rates or rates[-1][0] != v:
                    rates.append((v, led.add_figure(f"Rate {tr} {r.get('value_date', {}).get('display', '')}", v, "%", source_document=entry["filename"])))
            ints = [
                led.add_figure(
                    f"Interest {tr} {r.get('value_date', {}).get('display', '')}",
                    float(docinfo._typed(r["interest"]["value"], "interest")),
                    "CHF",
                    source_document=entry["filename"],
                )
                for r in rows
            ]
            bases = [r["base"] for r in rows if "base" in r]
            base_part = ""
            if len(bases) >= 2:
                b0 = led.add_figure(f"Base {tr} first", float(docinfo._typed(bases[0]["value"], "base")), "CHF", source_document=entry["filename"])
                b1 = led.add_figure(f"Base {tr} last", float(docinfo._typed(bases[-1]["value"], "base")), "CHF", source_document=entry["filename"])
                base_part = run.t(
                    f" The base also fell from {ph(b0)} to {ph(b1)} because of the amortisations.",
                    f" Zudem sank die Basis wegen der Amortisationen von {ph(b0)} auf {ph(b1)}.",
                )
            rate_txt = " → ".join(f"{ph(f)} %" for _, f in rates)
            int_txt = " / ".join(ph(f) for f in ints)
            summary = run.t(
                f"On tranche {tr} the interest rate fell from quarter to quarter: {rate_txt}. "
                f"Interest per quarter: {int_txt}.{base_part}",
                f"Bei der Tranche {tr} sank der Zinssatz von Quartal zu Quartal: {rate_txt}. "
                f"Zins pro Quartal: {int_txt}.{base_part}",
            )
            led.must_use, led.fixed_text = [f for _, f in rates][:2] + ints[:1], True
            out = run.finish(
                "doc_fields",
                {},
                summary,
                uispec.stack({"type": "doc_card", "doc_id": entry["id"]}),
                [],
                count=0,
            )
            out.documents[entry["id"]] = entry["filename"]
            return out
    wanted: list[str] = []
    for rx, keys, _ in FIELD_WORDS:
        if re.search(rx, q, re.I):
            for k in keys:
                wanted += [
                    n
                    for n in fields
                    if "[" not in n
                    and (n == k or n.startswith(k + "_") or n.endswith("_" + k) or n.startswith("total_" + k))
                    and not n.endswith(("_date", "_insurer", "_iban"))
                    and n not in wanted
                ]
    if WHEN_Q.search(q):
        wanted += [
            n + "_date" for n in list(wanted) if n + "_date" in fields and n + "_date" not in wanted
        ]
    if not wanted:
        raise ValueError("no named field in this document")
    parts, figs = [], []
    for n in wanted[:5]:
        f = fields[n]
        val = docinfo._typed(f["value"], n)
        if isinstance(val, Decimal):
            fid = led.add_figure(
                _label(n, False), float(val), "%" if n.endswith("_pct") else "CHF",
                source_document=entry["filename"], source_quote=f.get("evidence") or "",
            )
            figs.append(fid)
            parts.append(f"{_label(n, de)} {ph(fid)}")
        else:
            d = _date(val)
            shown = swiss_date(d) if d else str(f.get("display") or val)
            led.doc_tokens.add(shown)
            parts.append(f"{_label(n, de)} {shown}")
    if not figs:
        raise ValueError("no amount among the named fields")
    summary = run.t("From the document: ", "Laut Dokument: ") + "; ".join(parts) + "."
    led.must_use, led.fixed_text = figs[:3], True
    out = run.finish(
        "doc_fields",
        {},
        summary,
        uispec.stack({"type": "doc_card", "doc_id": entry["id"]}),
        [],
        count=0,
    )
    out.documents[entry["id"]] = entry["filename"]
    return out


DOC_RECIPES = {
    "doc_payslip_deductions": payslip_deductions,
    "doc_child_allowance": child_allowance,
    "doc_match": doc_match,
    "doc_reminder_status": reminder_status,
    "doc_notice_period": notice_period,
    "doc_policy_benefit": policy_benefit,
    "doc_offer_default": offer_default,
    "doc_fields": doc_fields,
}

SHARE_RENT = re.compile(
    r"(share|percent\w*|proportion|anteil|prozent).{0,40}(salary|income|lohn|einkommen).{0,60}rent|rent.{0,40}(share|percent\w*|of my (salary|income))|salary.{0,30}(goes|go) to rent|(wie viel|wieviel).{0,40}(lohn|einkommen).{0,30}miete",
    re.I,
)


MATCH_Q = re.compile(
    r"\bmatch|agree|\bsame\b|\bequal|compar|stimmt|entspricht|vergleich|received|erhalten|debits?\b|booked|gebucht",
    re.I,
)


OFFER_NO_REPLY = re.compile(
    r"(not|n't|never|without|no)\s+(\w+\s+){0,3}(answer|repl|respond|react|instruct|decid|sign)|ignore|do nothing|nothing happens|by default|deadline|"
    r"nicht\s+(\w+\s+){0,3}(antwort|reagier|melde|entscheid)|keine\s+(rückmeldung|antwort|weisung|reaktion)|ohne\s+(antwort|rückmeldung|weisung)|nichts\s+tu",
    re.I,
)


EXPLAIN_Q = re.compile(
    r"explain (this|the|my) (letter|reminder|mahnung|invoice|bill|notice|document)|what does (this|the) (letter|reminder|mahnung|invoice|bill|notice) mean"
    r"|erkl(ä|ae)r\w* (mir )?(den|diesen|dieses|das|die|diese) (brief|mahnung|schreiben|rechnung)|was (bedeutet|heisst|heißt) (dieser|der) brief",
    re.I,
)
LETTER_TYPES = {"insurance_policy", "invoice", "rent_change"}


NAMED_DEDUCTION_Q = re.compile(
    r"\b(pensionskasse|bvg|ahv|alv|nbu|ktg|krankentaggeld|quellensteuer|pension fund|unemployment insurance)\b"
    r"|\b(abgezogen|abzug|deducted|deduction)\b.{0,60}\b(kinderzulage|child allowance)\b"
    r"|\b(kinderzulage|child allowance)\b.{0,80}\b(abgezogen|abzug|deducted|deduction)\b",
    re.I,
)


def route_doc(question: str, doc_type: str | None) -> tuple[str, dict] | None:
    q = question or ""
    from . import contract

    if doc_type in contract.SUPPORTED and contract.wants_comparison(q):
        return "contract_vs_reality", {}
    if doc_type == "payslip" and NAMED_DEDUCTION_Q.search(q):
        return "doc_payslip_deductions", {"question": q}
    if doc_type == "payslip" and re.search(
        r"child allowance|kinderzulage|family allowance|kinderzuschlag", q, re.I
    ):
        return "doc_child_allowance", {}
    if doc_type in (
        "payslip",
        "interest_statement",
        "rental_contract",
        "instalment_contract",
    ) and MATCH_Q.search(q):
        return "doc_match", {}
    if doc_type == "payslip" and DEDUCTION_Q.search(q):
        return "doc_payslip_deductions", {"question": q}
    if doc_type == "payment_reminder" and EXPLAIN_Q.search(q):
        return "doc_reminder_status", {"explain": True}
    if doc_type in LETTER_TYPES and EXPLAIN_Q.search(q):
        return "doc_explain", {"explain": True}
    if doc_type == "invoice" and re.search(r"\b(paid|pay|owe|bezahlt|zahlen|schulde|due|fällig)\b", q, re.I):
        return "doc_explain", {"explain": True}
    if doc_type == "payment_reminder" and re.search(
        r"pay|owe|reminder|mahnung|zahl|bezahl|schuld|deadline|by when|frist", q, re.I
    ):
        return "doc_reminder_status", {}
    if doc_type == "rental_contract" and re.search(
        r"cancel|notice|terminate|kündig|frist", q, re.I
    ):
        return "doc_notice_period", {"question": q}
    if doc_type == "renewal_offer" and OFFER_NO_REPLY.search(q):
        return "doc_offer_default", {}
    if doc_type == "insurance_policy" and re.search(
        r"gym|fitness|prevention|prävention|sport", q, re.I
    ):
        return "doc_policy_benefit", {}
    if WHY_RATE_Q.search(q) or FIELD_Q.search(q):
        return "doc_fields", {"question": q}
    return None


def route_account(question: str) -> tuple[str, dict] | None:
    if SHARE_RENT.search(question or ""):
        return "rent_share", {}
    return None
