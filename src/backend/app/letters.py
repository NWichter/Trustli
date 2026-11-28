
from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, timedelta

from . import docinfo, docrecipes, docstore, payday, uispec
from .ledger import Ledger
from .recipes import Run, ph

log = logging.getLogger("letters")


def _long(d: date, lang: str) -> str:
    return f"{payday.day_label(d, lang)} {d.year}"


def _money(v: float) -> str:
    return f"{v:,.2f}".replace(",", "'")


def _fields(result: dict) -> dict:
    return {f["name"]: f for f in result["public"]["fields"] if f.get("verified")}


def _num(fields: dict, name: str) -> float | None:
    f = fields.get(name)
    if not f:
        return None
    v = docinfo._typed(f["value"], name)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _day(fields: dict, name: str) -> date | None:
    f = fields.get(name)
    try:
        return date.fromisoformat(str(f["value"])) if f else None
    except ValueError:
        return None


def _quote(fields: dict, name: str) -> str:
    return str((fields.get(name) or {}).get("evidence") or "")



REASON = re.compile(
    r"\b(weil|wegen|aufgrund|deshalb|daher|darum|infolge|grund|because|due to|therefore)\b|\bda\s",
    re.I,
)
CHANGE = re.compile(
    r"erhöh|steig|gestiegen|sinkt|gesunken|senk|reduktion|anpass|teurer|günstiger|statt|bisher|neu\b|seit\b|increase|decrease|rise|fall",
    re.I,
)
CAUSE = re.compile(r"\bvon\b(?:[^.]|(?<=\d)\.(?=\d)){0,30}\bauf\b|gesunken|gestiegen|\bsteigen\b|\bsinken\b|\bstatt\b|\bweil\b|\bwegen\b|aufgrund", re.I)
BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ«(])")


def sentences(text: str) -> list[str]:
    """Sentences of the document text. Paragraphs (blank lines) and short lines without punctuation (headings,
    salutations) end a sentence; a period after a day or an ordinal ('1. Klasse', '22. Oktober') does not."""
    blocks: list[str] = []
    cur: list[str] = []
    for raw in (text or "").splitlines() + [""]:
        line = re.sub(r"^\s*(#+|\|)\s*", "", raw).strip(" |").replace("**", "")
        if not line or re.fullmatch(r"[\s|:-]+", line):
            if cur:
                blocks.append(" ".join(cur))
            cur = []
            continue
        cur.append(line)
        if len(line) < 45 and not re.search(r"[.,;:!?]$", line):
            blocks.append(" ".join(cur))
            cur = []
    out: list[str] = []
    for block in blocks:
        flat = re.sub(r"\s+", " ", block)
        start = 0
        for m in BOUNDARY.finditer(flat):
            before = flat[start : m.start()]
            if re.search(r"(?:^|\s)\d{1,2}\.$", before):
                continue
            out.append(before)
            start = m.end()
        out.append(flat[start:])
    return [p.strip() for p in out if 25 <= len(p.strip()) <= 320]


def _amounts(s: str) -> list[float]:
    out = []
    for m in re.finditer(r"(?<![\d.])(\d{1,3}(?:['’]\d{3})+|\d+)\.(\d{2})(?!\d)", s):
        out.append(
            float(m.group(1).replace("'", "").replace("’", "") + "." + m.group(2))
        )
    return out


def reason_quote(text: str, amounts: list[float]) -> str:
    sents = sentences(text)
    if not sents:
        return ""

    def score(s: str) -> int:
        has_amt = any(abs(a - b) < 0.005 for a in _amounts(s) for b in amounts if b)
        return 4 * has_amt + 2 * bool(REASON.search(s)) + bool(CHANGE.search(s))

    ranked = sorted(range(len(sents)), key=lambda i: (-score(sents[i]), i))
    best = ranked[0]
    if score(sents[best]) < 5:
        return ""
    picked = [best]
    if not REASON.search(sents[best]) or re.search(r"\b(deshalb|daher|darum)\b", sents[best], re.I):
        near = [i for i in range(max(0, best - 3), best) if CAUSE.search(sents[i])]
        if near:
            picked.insert(0, max(near, key=lambda i: (len(CAUSE.findall(sents[i])), i)))
    quote = (" " if len(picked) == 1 or picked[0] == best - 1 else " … ").join(sents[i] for i in picked)
    return quote if len(quote) <= 420 else sents[best]




def _deadline_note(run: Run, d: date) -> str:
    days = (d - run.today).days
    if days < 0:
        return run.t(
            " That date has already passed.", " Dieses Datum ist bereits vorbei."
        )
    if days == 0:
        return run.t(" That is today.", " Das ist heute.")
    if days == 1:
        return run.t(" That is tomorrow.", " Das ist morgen.")
    return ""


def _explain_policy(run: Run, entry: dict, result: dict, f: dict) -> tuple[str, dict]:
    led, fn = run.ledger, entry["filename"]
    match = result["match"]
    insurer = (match.details.get("payee") or {}).get("name") if match else None
    insurer = (
        insurer
        or (f.get("insurer") or {}).get("value")
        or run.t("your insurer", "Ihre Versicherung")
    )
    cur, nxt = _num(f, "premium_current"), _num(f, "premium_next")
    if cur is None or nxt is None:
        raise ValueError("premium change not readable")
    inc = _num(f, "premium_increase")
    f_cur = led.add_figure(
        "Letter: monthly premium now",
        cur,
        "CHF",
        source_document=fn,
        source_quote=_quote(f, "premium_current"),
    )
    f_nxt = led.add_figure(
        "Letter: monthly premium next year",
        nxt,
        "CHF",
        source_document=fn,
        source_quote=_quote(f, "premium_next"),
    )
    diff = inc if inc is not None else round(nxt - cur, 2)
    f_inc = led.add_figure(
        "Letter: change per month",
        abs(diff),
        "CHF",
        source_document=fn,
        source_quote=_quote(f, "premium_increase") or None,
    )
    start = _day(f, "valid_from")
    up = nxt >= cur
    when_en = f" from {_long(start, 'en')}" if start else " next year"
    when_de = f" ab {_long(start, 'de')}" if start else " nächstes Jahr"
    parts_en = [
        f"This letter from {insurer} sets your health insurance premium for next year: it goes {'up' if up else 'down'} from {ph(f_cur)} to {ph(f_nxt)} per month{when_en}, {ph(f_inc)} {'more' if up else 'less'} per month."
    ]
    parts_de = [
        f"Dieser Brief von {insurer} legt Ihre Krankenkassenprämie für nächstes Jahr fest: Sie {'steigt' if up else 'sinkt'} von {ph(f_cur)} auf {ph(f_nxt)} pro Monat{when_de}, {ph(f_inc)} {'mehr' if up else 'weniger'} pro Monat."
    ]
    why = reason_quote(entry.get("text") or "", [cur, nxt, abs(diff)])
    if why and REASON.search(why):
        parts_en.append(f"The letter gives this reason: «{why}»")
        parts_de.append(f"Als Grund nennt der Brief: «{why}»")
        led.doc_tokens.add(why)
    deadline = _day(f, "notice_deadline")
    if deadline:
        parts_en.append(
            f"If you want to change insurer, your cancellation must reach {insurer} by {_long(deadline, 'en')}."
            + _deadline_note(run, deadline)
        )
        parts_de.append(
            f"Wenn Sie die Versicherung wechseln möchten, muss Ihre Kündigung bis {_long(deadline, 'de')} bei {insurer} eintreffen."
            + _deadline_note(run, deadline)
        )
    due = _day(f, "next_premium_due")
    if f.get("no_action"):
        tail_en = (
            f" and pay the new premium; the letter says the first one comes by eBill, due {_long(due, 'en')}"
            if due
            else " at the new premium"
        )
        tail_de = (
            f" und zahlen die neue Prämie; laut Brief kommt die erste per eBill, fällig am {_long(due, 'de')}"
            if due
            else " zur neuen Prämie"
        )
        parts_en.append(f"If you do nothing, you stay insured{tail_en}.")
        parts_de.append(f"Wenn Sie nichts tun, bleiben Sie versichert{tail_de}.")
    items: list[dict] = []
    if match and match.booking_ids and match.actual is not None:
        f_paid = led.add_figure(
            "Account: last premium booked",
            float(match.actual),
            "CHF",
            match.booking_ids[-1:],
            source_api="bookings",
        )
        items.append({"id": match.booking_ids[-1]})
        if match.status == "matches":
            parts_en.append(
                f"Your last premium payment was {ph(f_paid)}, the same as the letter's current premium."
            )
            parts_de.append(
                f"Ihre letzte Prämienzahlung war {ph(f_paid)}, gleich wie die aktuelle Prämie im Brief."
            )
        else:
            parts_en.append(
                f"Your last premium payment was {ph(f_paid)}, which differs from the letter's current premium."
            )
            parts_de.append(
                f"Ihre letzte Prämienzahlung war {ph(f_paid)}, das weicht von der aktuellen Prämie im Brief ab."
            )
    sched = (match.details.get("next_premium_scheduled") if match else None) or None
    if sched:
        f_s = led.add_figure(
            "Upcoming payment: next premium",
            float(sched["amount"]),
            "CHF",
            source_api="upcoming-payments",
        )
        d = date.fromisoformat(sched["due_date"])
        parts_en.append(
            f"Your upcoming payments already show {ph(f_s)} due {_long(d, 'en')}: this is the {'increase' if up else 'change'} you will see from then on."
        )
        parts_de.append(
            f"Ihre geplanten Zahlungen zeigen bereits {ph(f_s)}, fällig am {_long(d, 'de')}: Das ist die {'Erhöhung' if up else 'Änderung'}, die Sie ab dann sehen."
        )
    parts_en.append("I don't compare or recommend insurers.")
    parts_de.append("Ich vergleiche keine Versicherer und empfehle keinen.")
    led.must_use = [f_cur, f_nxt, f_inc]
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        {"type": "compare", "before_fig": f_cur, "after_fig": f_nxt},
    )
    return run.t(" ".join(parts_en), " ".join(parts_de)), {"spec": spec, "items": items}


def _explain_invoice(run: Run, entry: dict, result: dict, f: dict) -> tuple[str, dict]:
    led, fn = run.ledger, entry["filename"]
    match = result["match"]
    total, pay_by = _num(f, "total_due"), _day(f, "pay_by")
    if total is None:
        raise ValueError("invoice amount not readable")
    creditor = (match.details.get("payee") or {}).get("name") if match else None
    creditor = (
        creditor
        or (f.get("creditor") or {}).get("value")
        or run.t("the sender", "dem Absender")
    )
    f_tot = led.add_figure(
        "Invoice: amount",
        total,
        "CHF",
        source_document=fn,
        source_quote=_quote(f, "total_due"),
    )
    number = str((f.get("invoice_number") or {}).get("value") or "")
    if number:
        led.doc_tokens.add(number)
    p_from, p_to = _day(f, "period_from"), _day(f, "period_to")
    period_en = period_de = ""
    if p_from and p_to:
        if (
            p_from.day == 1
            and (p_to + timedelta(days=1)).day == 1
            and p_from.month == p_to.month
        ):
            period_en = f" for {payday.month_name(p_from)} {p_from.year}"
            period_de = f" für {payday.month_name(p_from, 'de')} {p_from.year}"
        else:
            period_en = f" for {_long(p_from, 'en')} to {_long(p_to, 'en')}"
            period_de = f" für {_long(p_from, 'de')} bis {_long(p_to, 'de')}"
    by_en = f", payable by {_long(pay_by, 'en')}" if pay_by else ""
    by_de = f", zahlbar bis {_long(pay_by, 'de')}" if pay_by else ""
    parts_en = [f"This is an invoice from {creditor}{period_en}: {ph(f_tot)}{by_en}."]
    parts_de = [f"Das ist eine Rechnung von {creditor}{period_de}: {ph(f_tot)}{by_de}."]
    ref = str((f.get("reference") or {}).get("value") or "")
    if ref:
        led.doc_tokens.add(ref)
        parts_en.append(f"It comes with a QR payment slip (reference {ref}).")
        parts_de.append(f"Sie hat einen QR-Zahlteil (Referenz {ref}).")
    items: list[dict] = []
    status = match.status if match else "not_found"
    if status == "matches" and match.booking_ids:
        f_p = led.add_figure(
            "Account: payment booked",
            float(match.actual or 0),
            "CHF",
            match.booking_ids[-1:],
            source_api="bookings",
        )
        items.append({"id": match.booking_ids[-1]})
        parts_en.append(
            f"A payment of {ph(f_p)} to {creditor} is already booked on your account."
        )
        parts_de.append(
            f"Eine Zahlung von {ph(f_p)} an {creditor} ist bereits auf Ihrem Konto gebucht."
        )
    elif status == "scheduled":
        d = date.fromisoformat(match.details["scheduled_due_date"])
        f_s = led.add_figure(
            "Upcoming payment: this invoice",
            float(match.details["scheduled_amount"]),
            "CHF",
            source_api="upcoming-payments",
        )
        parts_en.append(
            f"It is already in your upcoming payments: {ph(f_s)} on {_long(d, 'en')}. If you do nothing, that scheduled payment goes out then."
        )
        parts_de.append(
            f"Sie ist bereits in Ihren geplanten Zahlungen: {ph(f_s)} am {_long(d, 'de')}. Wenn Sie nichts tun, wird diese geplante Zahlung dann ausgeführt."
        )
    else:
        parts_en.append(
            "No payment for it is booked or scheduled on your account yet. I can prepare the payment for you to review; nothing is paid."
        )
        parts_de.append(
            "Auf Ihrem Konto ist dafür noch keine Zahlung gebucht oder geplant. Ich kann die Zahlung zur Kontrolle vorbereiten; es wird nichts bezahlt."
        )
    hist = (match.details.get("history") if match else None) or []
    if hist:
        last = hist[-1]
        f_last = led.add_figure(
            "Account: last payment to the sender",
            float(last["amount"]),
            "CHF",
            [last["booking_id"]],
            source_api="bookings",
        )
        items.append({"id": last["booking_id"]})
        same = abs(float(last["amount"]) - total) < 0.005
        d_last = date.fromisoformat(last["date"])
        parts_en.append(
            f"Your last payment to {creditor} was {ph(f_last)} on {_long(d_last, 'en')}"
            + (", the same amount." if same else ".")
        )
        parts_de.append(
            f"Ihre letzte Zahlung an {creditor} war {ph(f_last)} am {_long(d_last, 'de')}"
            + (", gleich viel." if same else ".")
        )
        change = latest_change(
            [(h["date"], float(h["amount"]), h["booking_id"]) for h in hist]
        )
        if change:
            old_v, new_v, when, ids = change
            f_o = led.add_figure(
                "Account: amount before the change",
                old_v,
                "CHF",
                ids[:1],
                source_api="bookings",
            )
            f_n = led.add_figure(
                "Account: amount after the change",
                new_v,
                "CHF",
                ids[1:2],
                source_api="bookings",
            )
            why = reason_quote(entry.get("text") or "", [old_v, new_v])
            d_w = date.fromisoformat(when)
            if why:
                led.doc_tokens.add(why)
                parts_en.append(
                    f"In your bookings the amount changed from {ph(f_o)} to {ph(f_n)} in {payday.month_name(d_w)} {d_w.year}; this letter explains it: «{why}»"
                )
                parts_de.append(
                    f"In Ihren Buchungen änderte sich der Betrag im {payday.month_name(d_w, 'de')} {d_w.year} von {ph(f_o)} auf {ph(f_n)}; dieser Brief erklärt es: «{why}»"
                )
    red = _day(f, "reduction_deadline")
    if red:
        parts_en.append(
            f"The letter also says you can apply for a lower fee (Tarifreduktion) if your income has dropped; applications received by {_long(red, 'en')} count from the following month on."
        )
        parts_de.append(
            f"Laut Brief können Sie eine Tarifreduktion beantragen, wenn Ihr Einkommen gesunken ist; Anträge bis {_long(red, 'de')} gelten ab dem Folgemonat."
        )
    led.must_use = [f_tot]
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        uispec.kpi(run.t("Invoice amount", "Rechnungsbetrag"), f_tot),
    )
    return run.t(" ".join(parts_en), " ".join(parts_de)), {"spec": spec, "items": items}


def _explain_rent(run: Run, entry: dict, result: dict, f: dict) -> tuple[str, dict]:
    led, fn = run.ledger, entry["filename"]
    match = result["match"]
    old, new = _num(f, "rent_old"), _num(f, "rent_new")
    eff = _day(f, "effective_date")
    if old is None or new is None:
        raise ValueError("rent change not readable")
    landlord = (
        (match.details.get("landlord") if match else None)
        or (f.get("landlord") or {}).get("value")
        or run.t("your landlord", "Ihrer Vermieterin")
    )
    f_old = led.add_figure(
        "Letter: rent until now",
        old,
        "CHF",
        source_document=fn,
        source_quote=_quote(f, "rent_old"),
    )
    f_new = led.add_figure(
        "Letter: new rent",
        new,
        "CHF",
        source_document=fn,
        source_quote=_quote(f, "rent_new"),
    )
    f_d = led.add_figure(
        "Letter: change per month",
        abs(round(new - old, 2)),
        "CHF",
        source_document=fn,
        source_quote=_quote(f, "rent_difference") or None,
    )
    down = new < old
    when_en = f" from {_long(eff, 'en')}" if eff else ""
    when_de = f" ab {_long(eff, 'de')}" if eff else ""
    parts_en = [
        f"This letter from {landlord} changes your rent{when_en}: it goes {'down' if down else 'up'} from {ph(f_old)} to {ph(f_new)} per month, {ph(f_d)} {'less' if down else 'more'}."
    ]
    parts_de = [
        f"Dieser Brief von {landlord} ändert Ihre Miete{when_de}: Sie {'sinkt' if down else 'steigt'} von {ph(f_old)} auf {ph(f_new)} pro Monat, {ph(f_d)} {'weniger' if down else 'mehr'}."
    ]
    r_old, r_new = _num(f, "ref_rate_old_pct"), _num(f, "ref_rate_new_pct")
    if r_old is not None and r_new is not None:
        fo = led.add_figure(
            "Letter: reference rate before",
            r_old,
            "%",
            source_document=fn,
            source_quote=_quote(f, "ref_rate_old_pct"),
        )
        fnw = led.add_figure(
            "Letter: reference rate now",
            r_new,
            "%",
            source_document=fn,
            source_quote=_quote(f, "ref_rate_new_pct"),
        )
        parts_en.append(
            f"The reason given: the mortgage reference rate {'fell' if r_new < r_old else 'rose'} from {ph(fo)} % to {ph(fnw)} %."
        )
        parts_de.append(
            f"Als Grund nennt der Brief: Der Referenzzinssatz ist von {ph(fo)} % auf {ph(fnw)} % {'gesunken' if r_new < r_old else 'gestiegen'}."
        )
    items: list[dict] = []
    so = (match.details.get("standing_order") if match else None) or None
    if so:
        f_so = led.add_figure(
            "Standing order: rent amount",
            float(so["amount"]),
            "CHF",
            source_api="standing-orders",
        )
        same = abs(float(so["amount"]) - old) < 0.005
        parts_en.append(
            f"Your standing order to {landlord} pays {ph(f_so)} each month"
            + (" for the following month" if so.get("for_following_month") else "")
            + (", the current rent." if same else ".")
        )
        parts_de.append(
            f"Ihr Dauerauftrag an {landlord} zahlt {ph(f_so)} jeden Monat"
            + (" für den Folgemonat" if so.get("for_following_month") else "")
            + (", die aktuelle Miete." if same else ".")
        )
        if eff and f.get("standing_order_note"):
            y, m = eff.year, eff.month
            if so.get("for_following_month"):
                y, m = docrecipes.add_months(y, m, -1)
            try:
                first = date(y, m, min(int(so["day"] or 1), 28))
            except (TypeError, ValueError):
                first = None
            if first:
                parts_en.append(
                    f"The letter asks you to change the standing order: the first payment at the new amount is the one on {_long(first, 'en')}."
                )
                parts_de.append(
                    f"Der Brief bittet Sie, den Dauerauftrag anzupassen: Die erste Zahlung mit dem neuen Betrag ist die vom {_long(first, 'de')}."
                )
    if match and match.booking_ids:
        items.append({"id": match.booking_ids[-1]})
    text = entry.get("text") or ""
    if re.search(r"weiterhin[^.]{0,80}gut|differenz[^.]{0,60}gut", text, re.I) and down:
        parts_en.append(
            "If you do nothing and keep paying the old amount, the letter says the difference is credited to your tenant account and offset with the utility bill."
        )
        parts_de.append(
            "Wenn Sie nichts ändern und weiter den alten Betrag zahlen, wird die Differenz laut Brief Ihrem Mieterkonto gutgeschrieben und mit der Nebenkostenabrechnung verrechnet."
        )
    elif not down:
        parts_en.append(
            "If you do nothing, your standing order keeps paying the old amount, which is less than the new rent."
        )
        parts_de.append(
            "Wenn Sie nichts tun, zahlt Ihr Dauerauftrag weiter den alten Betrag, und der ist tiefer als die neue Miete."
        )
    obj = _day(f, "objection_deadline")
    if obj:
        parts_en.append(
            f"If you disagree with the calculation, write to them by {_long(obj, 'en')}."
            + _deadline_note(run, obj)
        )
        parts_de.append(
            f"Wenn Sie mit der Berechnung nicht einverstanden sind, melden Sie sich bis {_long(obj, 'de')} schriftlich."
            + _deadline_note(run, obj)
        )
    led.must_use = [f_old, f_new, f_d]
    spec = uispec.stack(
        {"type": "doc_card", "doc_id": entry["id"]},
        {"type": "compare", "before_fig": f_old, "after_fig": f_new},
    )
    return run.t(" ".join(parts_en), " ".join(parts_de)), {"spec": spec, "items": items}


EXPLAINERS = {
    "insurance_policy": _explain_policy,
    "invoice": _explain_invoice,
    "rent_change": _explain_rent,
}


async def doc_explain(run: Run, params: dict) -> Ledger:
    entry, result = await docrecipes._doc(run, params["document_id"])
    kind = result["public"]["doc_type"]
    build = EXPLAINERS.get(kind)
    if not build:
        raise ValueError(f"no explanation for {kind}")
    summary, extra = build(run, entry, result, _fields(result))
    led = run.ledger
    led.fixed_text = True
    led.doc_texts[entry["filename"]] = entry.get("text") or ""
    out = run.finish(
        "doc_explain",
        {},
        summary,
        extra["spec"],
        extra["items"],
        count=len(extra["items"]),
    )
    out.documents[entry["id"]] = entry["filename"]
    return out



WHY = re.compile(
    r"\b(why|warum|wieso|weshalb|how come|what'?s the reason|reason for|grund für)\b",
    re.I,
)
MOVE = re.compile(
    r"\b(up|higher|more( expensive)?|expensive|increas\w*|ris(e|es|ing|en)|went up|go(es|ing)? up|chang\w*|different|cheaper|lower|down|decreas\w*|"
    r"teurer|höher|mehr|gestiegen|steig\w*|erhöh\w*|geändert|änder\w*|anders|günstiger|tiefer|gesunken|sink\w*|weniger|billiger)\b",
    re.I,
)
NOT_A_PAYEE = re.compile(
    r"\b(balance|kontostand|saldo|spend\w*|ausgab\w*|salary|lohn|gehalt|income|einkommen|interest( rate)?|amorti[sz]\w*|zins\w*|savings?|erspar\w*|money left|budget)\b",
    re.I,
)
BARE_WHY = re.compile(
    r"^\s*(and\s+|und\s+)?(why|warum|wieso|weshalb|how come)(\s+(is that|that|so|das|denn|eigentlich|did it( go up| change)?|is it))*\s*[?!.]*\s*$",
    re.I,
)

TOPICS = [
    (
        re.compile(r"\b(rent|miete|mietzins\w*|wohnung)\b", re.I),
        ("rent", "Miete"),
        ("miete",),
    ),
    (
        re.compile(
            r"\b(hort|after[- ]school|childcare|day ?care|kita|krippe|mittagstisch|betreuung\w*)\b",
            re.I,
        ),
        ("childcare", "Betreuung"),
        ("betreuung", "hort", "kita", "mittagstisch", "krippe"),
    ),
]


def wants(question: str) -> bool:
    q = question or ""
    own = q.split(" (", 1)[0] if q.startswith("Why did it change? (") else q
    return bool(WHY.search(own) and MOVE.search(own) and not NOT_A_PAYEE.search(own))


def expand_bare_why(messages: list[dict]) -> str | None:
    users = [m for m in messages if m.get("role") == "user" and m.get("content")]
    if len(users) < 2 or not BARE_WHY.match(users[-1]["content"]):
        return None
    idx = max(i for i, m in enumerate(messages) if m is users[-1])
    prev_answer = next(
        (
            m.get("content") or ""
            for m in reversed(messages[:idx])
            if m.get("role") == "assistant"
        ),
        "",
    )
    prev_q = users[-2]["content"].strip().rstrip("?")
    context = re.sub(r"\[F\d+\]|\{\{F\d+\}\}", "", f"{prev_q}. {prev_answer}")[:500]
    return f"Why did it change? ({context})"


def latest_change(
    series: list[tuple[str, float, str]],
) -> tuple[float, float, str, list[str]] | None:
    """(old, new, date of the first new amount, [id before, id of the first new]) for the last change of a
    monthly amount, ignoring one-off amounts that come back to the usual value."""
    pts = [(d, round(abs(a), 2), i) for d, a, i in series if a]
    for k in range(len(pts) - 1, 0, -1):
        prev, cur = pts[k - 1][1], pts[k][1]
        if abs(cur - prev) < max(0.5, prev * 0.005):
            continue
        later = [p[1] for p in pts[k:]]
        if any(abs(v - prev) < 0.005 for v in later[1:]) and len(later) > 1:
            continue
        return prev, cur, pts[k][0], [pts[k - 1][2], pts[k][2]]
    return None


async def _subject(
    run: Run, q: str
) -> tuple[tuple[str, str], list[dict], list[dict], list[dict]]:
    """(label, debit rows of the subject over ~15 months, standing orders, all bookings)."""
    from . import search

    start = (run.today - timedelta(days=470)).isoformat()
    names, items, customer, orders = await search._names(
        run, start, run.today.isoformat()
    )
    terms: list[str] = []
    label = ("", "")
    for rx, lbl, words in TOPICS:
        if rx.search(q):
            label = lbl
            if lbl[0] == "rent":
                payees = [
                    o.get("payee_name") or ""
                    for o in orders
                    if re.search(r"miete|rent", o.get("message") or "", re.I)
                ]
                terms = [p.lower() for p in payees if p] or list(words)
            else:
                terms = list(words)
            break
    subject = search.Subject(terms=terms, label=label)
    if not terms:
        try:
            accounts = (await run.bank.get("/accounts")).get("items", [])
        except Exception:
            accounts = []
        subject = search.subject_of(q, names, accounts, customer)
    if subject.empty:
        return subject.label, [], orders, items
    rows = search._rows_for(subject, items, [], orders, start, run.today.isoformat())
    rows = [r for r in rows if r["amount"] < 0 and r["source"] == "booking"]
    return subject.label, rows, orders, items


def _main_payee(rows: list[dict]) -> tuple[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["counterparty"] or r["text"][:30], []).append(r)
    if not groups:
        return "", []
    name = max(
        groups, key=lambda n: (len({r["date"][:7] for r in groups[n]}), len(groups[n]))
    )
    return name, sorted(groups[name], key=lambda r: (r["date"], r["id"]))


async def _stored_letter(run: Run, payee: str, iban: str) -> tuple[dict, dict] | None:
    token = getattr(run.bank, "token", "") or ""
    try:
        docs = (await run.bank.get("/documents")).get("items", [])
    except Exception:
        return None
    short = re.sub(r"\s+(AG|GmbH|SA)\b.*$", "", payee or "").strip().lower()
    compact_iban = re.sub(r"\s", "", iban or "").upper()

    async def ocr(d: dict) -> dict | None:
        try:
            return await asyncio.wait_for(docstore.get(token, d["id"]), 25)
        except Exception:
            return None

    newest_first = sorted(docs, key=lambda d: str(d.get("uploaded_at") or ""), reverse=True)
    cached = [e for d in newest_first if (e := docstore.peek(token, d.get("id") or ""))]
    hit = _first_from(cached, short, compact_iban)
    if hit is None:
        seen = {e["id"] for e in cached}
        rest = [d for d in newest_first if d.get("id") not in seen][:6]
        hit = _first_from([e for e in await asyncio.gather(*(ocr(d) for d in rest)) if e], short, compact_iban)
    entries = [hit] if hit else []
    for entry in entries:
        if not entry:
            continue
        text = entry.get("text") or ""
        hit = (compact_iban and compact_iban in re.sub(r"\s", "", text).upper()) or (
            len(short) >= 5 and short in text.lower()
        )
        if not hit:
            continue
        try:
            result = await docinfo.analyze(token, entry, run.bank)
        except Exception as exc:
            log.warning("document analysis failed: %s", type(exc).__name__)
            continue
        return entry, result
    return None


def _first_from(entries: list[dict], short: str, compact_iban: str) -> dict | None:
    for entry in entries:
        text = entry.get("text") or ""
        if (compact_iban and compact_iban in re.sub(r"\s", "", text).upper()) or (len(short) >= 5 and short in text.lower()):
            return entry
    return None


async def why_change(run: Run, params: dict) -> Ledger:
    q = str(params.get("question") or "")
    led = run.ledger
    label, rows, orders, items = await _subject(run, q)
    payee, series_rows = _main_payee(rows)
    if not payee or len(series_rows) < 2:
        raise ValueError("no recurring payment for this subject")
    iban = (
        next(
            (
                b.get("counterparty_iban")
                for b in items
                if (b.get("counterparty_name") or "") == payee
                and b.get("counterparty_iban")
            ),
            "",
        )
        or ""
    )
    series = [(r["date"], r["amount"], r["id"]) for r in series_rows]
    try:
        upcoming = (
            await run.bank.get(
                "/upcoming-payments",
                {
                    "from": run.today.isoformat(),
                    "to": (run.today + timedelta(days=120)).isoformat(),
                },
            )
        ).get("items", [])
    except Exception:
        upcoming = []
    ahead = sorted(
        [u for u in upcoming if (u.get("payee_name") or "").lower() == payee.lower()],
        key=lambda u: u.get("due_date") or "",
    )
    for u in ahead:
        series.append(
            (
                u["due_date"],
                -float(u.get("amount_chf", u.get("amount", 0))),
                f"UP:{u.get('due_date')}",
            )
        )
    change = latest_change(series)
    found = await _stored_letter(run, payee, iban)
    de = run.lang == "de"
    parts: list[str] = []
    spec_nodes: list[dict] = []
    booked = [s for s in series if not s[2].startswith("UP:")]
    if change:
        old_v, new_v, when, ids = change
        up = new_v > old_v
        f_old = led.add_figure(
            f"{payee}: before",
            old_v,
            "CHF",
            [i for i in ids[:1] if not i.startswith("UP:")],
            source_api=None if not ids[0].startswith("UP:") else "upcoming-payments",
        )
        new_is_future = ids[1].startswith("UP:")
        f_new = led.add_figure(
            f"{payee}: {'upcoming' if new_is_future else 'now'}",
            new_v,
            "CHF",
            [] if new_is_future else ids[1:2],
            source_api="upcoming-payments" if new_is_future else None,
        )
        f_diff = led.add_figure(
            f"{payee}: change per payment",
            abs(round(new_v - old_v, 2)),
            "CHF",
            [i for i in ids if not i.startswith("UP:")],
        )
        d = date.fromisoformat(when)
        if new_is_future:
            parts.append(
                run.t(
                    f"Your payments to {payee} {'go up' if up else 'go down'} from {ph(f_old)} to {ph(f_new)}, {ph(f_diff)} {'more' if up else 'less'} each time, starting with the payment due {_long(d, 'en')} (already in your upcoming payments).",
                    f"Ihre Zahlungen an {payee} {'steigen' if up else 'sinken'} von {ph(f_old)} auf {ph(f_new)}, {ph(f_diff)} {'mehr' if up else 'weniger'} pro Zahlung, ab der Zahlung fällig am {_long(d, 'de')} (bereits in Ihren geplanten Zahlungen).",
                )
            )
        else:
            parts.append(
                run.t(
                    f"Your payments to {payee} {'went up' if up else 'went down'} from {ph(f_old)} to {ph(f_new)}, {ph(f_diff)} {'more' if up else 'less'} each time, from the payment on {_long(d, 'en')}.",
                    f"Ihre Zahlungen an {payee} {'stiegen' if up else 'sanken'} von {ph(f_old)} auf {ph(f_new)}, {ph(f_diff)} {'mehr' if up else 'weniger'} pro Zahlung, ab der Zahlung vom {_long(d, 'de')}.",
                )
            )
        spec_nodes.append({"type": "compare", "before_fig": f_old, "after_fig": f_new})
        amounts = [old_v, new_v, abs(round(new_v - old_v, 2))]
    else:
        last = booked[-1]
        f_last = led.add_figure(
            f"{payee}: last payment", abs(last[1]), "CHF", [last[2]]
        )
        first = date.fromisoformat(booked[0][0])
        parts.append(
            run.t(
                f"Your payments to {payee} have not changed: {ph(f_last)} each time since {_long(first, 'en')}.",
                f"Ihre Zahlungen an {payee} haben sich nicht verändert: {ph(f_last)} pro Zahlung seit {_long(first, 'de')}.",
            )
        )
        amounts = [abs(last[1])]
    if found:
        entry, result = found
        fname = entry["filename"]
        text = entry.get("text") or ""
        fields = {f["name"]: f for f in result["public"]["fields"] if f.get("verified")}
        doc_amounts = [
            v
            for n in ("premium_current", "premium_next", "premium_increase", "rent_old", "rent_new", "rent_difference", "total_due")
            if (v := _num(fields, n)) is not None
        ]
        quote = reason_quote(text, amounts + doc_amounts)
        letter_date = _day(fields, "invoice_date") or _letter_date(text)
        when_txt = run.t(f" of {_long(letter_date, 'en')}", f" vom {_long(letter_date, 'de')}") if letter_date else ""
        led.doc_texts[fname] = text
        led.documents[entry["id"]] = fname
        new_name = next((n for n in ("premium_next", "rent_new", "total_due") if _num(fields, n) is not None), None)
        new_doc = _num(fields, new_name) if new_name else None
        stated = ""
        if new_doc is not None:
            f_doc = led.add_figure(
                f"{fname}: new amount in the letter", new_doc, "CHF", source_document=fname,
                source_quote=quote or _quote(fields, new_name),
            )
            eff = _day(fields, "effective_date") or _day(fields, "valid_from")
            if change and abs(new_doc - amounts[1]) < 0.005:
                stated = run.t(f" confirms the new amount of {ph(f_doc)} and", f" bestätigt den neuen Betrag von {ph(f_doc)} und")
            elif not change:
                stated = run.t(
                    f" announces a change to {ph(f_doc)}" + (f" from {_long(eff, 'en')}" if eff else "") + " and",
                    f" kündigt eine Änderung auf {ph(f_doc)}" + (f" ab {_long(eff, 'de')}" if eff else "") + " an und",
                )
                spec_nodes.append({"type": "compare", "before_fig": f_last, "after_fig": f_doc})
            else:
                stated = run.t(f" names {ph(f_doc)} and", f" nennt {ph(f_doc)} und")
        if quote:
            led.doc_tokens.add(quote)
            parts.append(
                run.t(
                    f"Your letter from {payee}{when_txt} ({fname}){stated} gives the reason: «{quote}»",
                    f"Ihr Brief von {payee}{when_txt} ({fname}){stated} nennt den Grund: «{quote}»",
                )
            )
        else:
            parts.append(
                run.t(
                    f"Your letter from {payee} ({fname}) is in your TrustRoom, but I found no sentence in it that explains the change.",
                    f"Ihr Brief von {payee} ({fname}) ist in Ihrem TrustRoom, aber ich finde darin keinen Satz, der die Änderung erklärt.",
                )
            )
        spec_nodes.insert(0, {"type": "doc_card", "doc_id": entry["id"], "open": True})
    else:
        parts.append(
            run.t(
                "No letter in your TrustRoom explains it, so I can't tell you the reason. If you got one by post, add it with the paperclip and I'll explain it.",
                "Kein Brief in Ihrem TrustRoom erklärt das, deshalb kann ich Ihnen den Grund nicht nennen. Wenn Sie einen per Post erhalten haben, fügen Sie ihn mit der Büroklammer hinzu, dann erkläre ich ihn.",
            )
            if change
            else run.t(
                "There is no change to explain, and no letter from them in your TrustRoom.",
                "Es gibt keine Änderung zu erklären, und kein Brief von ihnen ist in Ihrem TrustRoom.",
            )
        )
    led.fixed_text = True
    led.must_use = [f["id"] for f in led.figures[:2]]
    spec = (
        uispec.stack(*spec_nodes)
        if spec_nodes
        else uispec.stack(uispec.kpi(payee, led.figures[0]["id"]))
    )
    used_rows = [{"id": i} for i in ([r["id"] for r in series_rows[-6:]])]
    return run.finish(
        "why_change", {"question": q[:200]}, " ".join(parts), spec, used_rows
    )


def _letter_date(text: str) -> date | None:
    from . import docpipeline

    nl, _ = docpipeline.normalize(text)
    m = re.search(r"^[A-ZÄÖÜ][\wäöü. -]{2,30}, (" + docpipeline.DATE + r")$", nl, re.M)
    return docpipeline.parse_date(m.group(1)) if m else None
