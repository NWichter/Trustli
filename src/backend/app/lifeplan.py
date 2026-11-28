
from __future__ import annotations

import re
from calendar import month_abbr, monthrange
from datetime import date
from statistics import median

from . import analysis, categorize, memory, uispec
from .ledger import INCOME_TYPES, Ledger
from .recipes import RecipeError, Run, ph

# (key, label, categories). Order is the tie-break; the chart sorts by size, "Other" last.
TOPICS = [
    ("housing", "Housing", ("housing_rent", "utilities_telecom")),
    ("food", "Food", ("groceries",)),
    ("leisure", "Leisure & going out", ("restaurants_going_out", "travel")),
    ("shopping", "Shopping", ("online_shopping",)),
    ("transport", "Transport", ("transport",)),
    ("insurance", "Insurance & health", ("insurance_health", "health_pharmacy")),
    ("subscriptions", "Subscriptions", ("subscriptions_media",)),
    ("kids", "Kids & education", ("childcare_education",)),
    ("taxes", "Taxes", ("taxes",)),
]
OTHER = ("other", "Other")
TOPIC_OF = {c: (k, label) for k, label, cats in TOPICS for c in cats}
FLEXIBLE = {"leisure", "shopping", "subscriptions"}
WORDS = {3: "three", 6: "six", 9: "nine", 12: "twelve"}
WORDS_DE = {3: "drei", 6: "sechs", 9: "neun", 12: "zwölf"}


def month_label(d: date) -> str:
    return f"{month_abbr[d.month]} {d.year}"


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, 1)


def topic_of(row: dict, customer_id: str) -> tuple[str, str]:
    res = categorize.categorize(row, customer_id)
    return TOPIC_OF.get(res.category if res else "other", OTHER)



AMOUNT = re.compile(
    r"(?:CHF|Fr\.)\s?(\d[\d'’,. ]*\d|\d)|(\d[\d'’,. ]*\d|\d)\s?(?:CHF|Fr\.|francs)",
    re.I,
)
YEAR = re.compile(r"\b(20[2-9]\d)\b")


def parse_amount(text: str) -> float | None:
    m = AMOUNT.search(text or "")
    if not m:
        return None
    raw = re.sub(r"['’,\s]", "", m.group(1) or m.group(2))
    try:
        return float(raw)
    except ValueError:
        return None


def goal_name(text: str, fallback: str) -> str:
    name = re.split(r"[:(]|\bCHF\b|\bFr\.", text or "", maxsplit=1)[0]
    name = re.sub(r"\b(mind|min|ca)\.?\s*$", "", name.strip(), flags=re.I).strip(" :-,")
    return name if len(name) >= 3 else fallback


LEAD = re.compile(
    r"^(?:i(?:'m| am)?|we(?:'re| are)?|ich|wir)\s+(?:want to|would like to|plan to|am saving|are saving|save|saving|möchte|will|spare|sparen)\s*(?:save\s+)?(?:for\s+|auf\s+|für\s+)?(?:a\s+|an\s+|the\s+|ein\s+|eine\s+)?",
    re.I,
)


def memory_goal_name(text: str) -> str:
    t = re.sub(r"^(?:own goal|ziel)\s*:\s*", "", text or "", flags=re.I)
    t = AMOUNT.sub(" ", t)
    t = MONTH_YEAR.sub(" ", t)
    t = re.sub(r"\b(?:by|until|in|bis|für|im)?\s*20[2-9]\d\b", " ", t, flags=re.I)
    t = LEAD.sub("", re.sub(r"\s+", " ", t).strip(" .,;"))
    t = re.sub(r"^(?:for|auf|für)\s+(?:a\s+|an\s+|the\s+)?", "", t, flags=re.I).strip(
        " .,;"
    )
    t = re.sub(r"(?:\s*,)+", ",", t)
    t = re.sub(r"[,\s]*\b(?:by|until|bis)\b[,\s]*$", "", t).strip(" ,.;")
    return t[:40] if len(t) >= 3 else (text or "Goal")[:40]


def plain(name: str) -> str:
    """The goal name without a year, so the answer text carries no bare number."""
    return re.sub(r"\s*\b20[2-9]\d\b", "", name).strip() or name


MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "mär": 3,
    "apr": 4,
    "may": 5,
    "mai": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "okt": 10,
    "nov": 11,
    "dec": 12,
    "dez": 12,
}
MONTH_YEAR = re.compile(
    r"(?:^|\W)(jan|feb|mar|mär|apr|may|mai|jun|jul|aug|sep|oct|okt|nov|dec|dez)[a-zä]*\.?\s+(20[2-9]\d)",
    re.I,
)


def deadline_of(text: str, today: date) -> date | None:
    m = MONTH_YEAR.search(text or "")
    if m:
        y, mo = int(m.group(2)), MONTHS[m.group(1).lower()[:3]]
        if (y, mo) >= (today.year, today.month):
            return date(y, mo, monthrange(y, mo)[1])
    years = [int(y) for y in YEAR.findall(text or "") if int(y) >= today.year]
    return date(min(years), 12, 31) if years else None


async def collect_goals(run: Run) -> tuple[list[dict], list[str]]:
    goals: list[dict] = []
    open_goals: list[str] = []
    for a in run.ctx.accounts:
        text = (a.get("savings_goal") or "").strip()
        if not text:
            continue
        target = parse_amount(text)
        name = goal_name(text, a.get("name") or "Goal")
        if target is None:
            open_goals.append(name)
            continue
        goals.append(
            {
                "name": name,
                "target": target,
                "deadline": deadline_of(text, run.today),
                "balance": float(
                    a.get("current_balance_chf", a.get("current_balance", 0)) or 0
                ),
                "account": a.get("name") or "",
                "source": "account",
            }
        )
    cust = await _customer(run)
    for part in re.split(r"\s+und\s+|;|\n", str(cust.get("savings_goal") or "")):
        part = part.strip()
        if not part:
            continue
        words = set(memory._tokens(goal_name(part, part)))
        known = [g["name"] for g in goals] + open_goals
        if any(words & set(memory._tokens(n)) for n in known):
            continue
        if parse_amount(part) is None:
            open_goals.append(goal_name(part, part))
    from . import profile

    own = (
        (profile.answers_of(run.ctx.customer_id).get("custom_goal") or {})
        if run.ctx.customer_id
        else {}
    )
    if own.get("text") and own.get("amount"):
        try:
            due = date.fromisoformat(str(own["date"])[:10]) if own.get("date") else None
        except ValueError:
            due = None
        goals.append(
            {
                "name": own["text"],
                "target": float(own["amount"]),
                "deadline": due if due and due >= run.today else None,
                "balance": 0.0,
                "account": "",
                "source": "memory",
            }
        )
    session = memory.CURRENT.get()
    for e in session.entries if session else []:
        if e["kind"] != "goal":
            continue
        if e["text"].lower().startswith("goals:"):
            for part in re.split(r";", e["text"].split(":", 1)[1]):
                part = part.strip()
                if part and not any(
                    set(memory._tokens(part)) & set(memory._tokens(n))
                    for n in [g["name"] for g in goals] + open_goals
                ):
                    open_goals.append(part[:40])
            session.mark(e["id"])
            continue
        words = {w for w in memory._tokens(e["text"])}
        if any(words & set(memory._tokens(g["name"])) for g in goals) or any(
            words & set(memory._tokens(n)) for n in open_goals
        ):
            continue
        session.mark(e["id"])
        target = parse_amount(e["text"])
        name = memory_goal_name(e["text"])
        if target is None:
            open_goals.append(name)
            continue
        goals.append(
            {
                "name": name,
                "target": target,
                "deadline": deadline_of(e["text"], run.today),
                "balance": 0.0,
                "account": "",
                "source": "memory",
                "memory": e["text"],
            }
        )
    return goals[:4], open_goals[:3]




async def money_flow(run: Run, months: int) -> dict:
    start, end = analysis.months_back(run.today, months)
    purchases, refunds = await analysis.spending_rows(run.bank, run.ctx, start, end)
    bookings = await analysis.fetch_bookings(run.bank, start, end, direction="credit")
    income = [
        r
        for r in bookings
        if r["amount"] > 0
        and r["type"] in INCOME_TYPES
        and not run.ctx.is_own_transfer(r)
    ]
    money_in = {r["id"]: r for r in income + refunds}.values()
    topics: dict[str, dict] = {}
    unsure: dict[str, list[dict]] = {}
    for r in purchases:
        if categorize.categorize(r, run.ctx.customer_id) is None:
            unsure.setdefault((r["counterparty"] or r["text"][:30]).strip(), []).append(
                r
            )
        key, label = topic_of(r, run.ctx.customer_id)
        t = topics.setdefault(key, {"key": key, "label": label, "rows": []})
        t["rows"].append(r)
    return {
        "start": start,
        "end": end,
        "months": months,
        "money_in": list(money_in),
        "purchases": purchases,
        "topics": topics,
        "unsure": unsure,
    }


def _ids(rows: list[dict]) -> list[str]:
    return list(dict.fromkeys(r["id"] for r in rows if r.get("id")))


async def topics_and_goals(run: Run, params: dict) -> Ledger:
    asked_months = run_int(params.get("months"), 3, 1, 12)
    diagram = bool(params.get("diagram"))
    months = min((3, 6, 9, 12), key=lambda m: abs(m - asked_months))
    flow = await money_flow(run, months)
    led = run.ledger
    ctx_label = f"{flow['start'][:7]} to {flow['end'][:7]}"
    n = months
    all_rows = flow["purchases"]
    f_in = led.add_figure(
        f"Money in per month on average, {ctx_label}",
        round(analysis.sum_abs(flow["money_in"]) / n, 2),
        "CHF",
        _ids(flow["money_in"]),
    )
    f_out = led.add_figure(
        f"Spending per month on average, {ctx_label}",
        round(analysis.sum_abs(all_rows) / n, 2),
        "CHF",
        _ids(all_rows),
    )
    topics = sorted(
        flow["topics"].values(),
        key=lambda t: (t["key"] == "other", -analysis.sum_abs(t["rows"])),
    )
    sinks = []
    for t in topics:
        fid = led.add_figure(
            f"{t['label']} per month on average, {ctx_label}",
            round(analysis.sum_abs(t["rows"]) / n, 2),
            "CHF",
            _ids(t["rows"]),
        )
        t["fig"] = fid
        sinks.append(
            {
                "label": t["label"],
                "fig": fid,
                "booking_ids": _ids(t["rows"]),
                "tone": "topic",
            }
        )
    avg_in = analysis.sum_abs(flow["money_in"]) / n
    avg_out = analysis.sum_abs(all_rows) / n
    left = round(avg_in - avg_out, 2)
    both = _ids(flow["money_in"]) + _ids(all_rows)
    sources = [
        {
            "label": run.t("Money in", "Einnahmen"),
            "fig": f_in,
            "booking_ids": _ids(flow["money_in"]),
            "tone": "in",
        }
    ]
    if left >= 0:
        f_left = led.add_figure(
            f"Left per month on average, {ctx_label}", left, "CHF", both
        )
        sinks.append(
            {
                "label": run.t("Left for goals", "Übrig für Ziele"),
                "fig": f_left,
                "booking_ids": [],
                "tone": "goal",
            }
        )
    else:
        f_left = led.add_figure(
            f"Spending above money in per month on average, {ctx_label}",
            -left,
            "CHF",
            both,
        )
        sources.append(
            {
                "label": run.t("From savings", "Aus Ersparnissen"),
                "fig": f_left,
                "booking_ids": [],
                "tone": "gap",
            }
        )
    available = max(left, 0.0)
    f_avail = led.add_figure(
        f"Available for goals per month on average, {ctx_label}", available, "CHF", both
    )

    goals, open_goals = await collect_goals(run)
    words = (WORDS_DE if run.lang == "de" else WORDS).get(n, str(n))
    top = topics[:3]
    top_text = ", ".join(f"{t['label']} ({ph(t['fig'])})" for t in top)
    lead = run.t(
        f"Over the last {words} full months ({ctx_label}) {ph(f_in)} came in per month on average and {ph(f_out)} went out. The biggest topics were {top_text}. ",
        f"In den letzten {words} vollen Monaten ({ctx_label}) kamen im Schnitt {ph(f_in)} pro Monat herein und {ph(f_out)} gingen hinaus. Die grössten Themen waren {top_text}. ",
    )
    if left >= 0:
        lead += run.t(
            f"That leaves {ph(f_left)} per month on average for your goals.",
            f"Damit bleiben im Schnitt {ph(f_left)} pro Monat für Ihre Ziele.",
        )
    else:
        lead += run.t(
            f"Spending was {ph(f_left)} per month higher than the money coming in; the difference came from your savings, so nothing is left for goals at the moment.",
            f"Die Ausgaben lagen im Schnitt {ph(f_left)} pro Monat über den Einnahmen; die Differenz kam aus Ersparnissen, für Ziele bleibt aktuell nichts übrig.",
        )

    rows_out, parts, children = [], [], []
    needed_total = 0.0
    for g in goals:
        remaining = max(0.0, g["target"] - g["balance"])
        suffix = " (from your memory)" if g["source"] == "memory" else ""
        f_t = led.add_figure(
            f"Goal {g['name']}{suffix}",
            g["target"],
            "CHF",
            source_api="accounts" if g["source"] == "account" else "memory",
        )
        f_b = (
            led.add_figure(
                f"Saved for {g['name']}: {g['account']}",
                g["balance"],
                "CHF",
                source_api="accounts",
            )
            if g["source"] == "account"
            else None
        )
        by = (
            month_label(g["deadline"])
            if g["deadline"]
            else run.t("no date", "kein Datum")
        )
        if remaining <= 0:
            f_n = led.add_figure(
                f"Needed per month for {g['name']}", 0.0, "CHF", source_api="goals"
            )
            parts.append(
                run.t(
                    f"{plain(g['name'])}: the {g['account']} already holds {ph(f_b)}, which covers the goal of {ph(f_t)}.",
                    f"{plain(g['name'])}: das {g['account']} enthält bereits {ph(f_b)} und deckt damit das Ziel von {ph(f_t)}.",
                )
            )
        elif g["deadline"]:
            m_left = max(
                1,
                (g["deadline"].year - run.today.year) * 12
                + g["deadline"].month
                - run.today.month,
            )
            needed = round(remaining / m_left, 2)
            needed_total += needed
            f_n = led.add_figure(
                f"Needed per month for {g['name']} until {by}",
                needed,
                "CHF",
                source_api="goals",
            )
            f_m = led.add_figure(
                f"Months until {by}", float(m_left), "count", source_api="goals"
            )
            have = (
                f" ({run.t('saved so far', 'bisher gespart')} {ph(f_b)})"
                if f_b and g["balance"] > 0
                else f" ({run.t('not started yet', 'noch nicht begonnen')})"
                if f_b
                else ""
            )
            parts.append(
                run.t(
                    f"{plain(g['name'])}: to reach {ph(f_t)} by {by}{have} you need {ph(f_n)} per month for {ph(f_m)} months; on average {ph(f_avail)} is available.",
                    f"{plain(g['name'])}: um {ph(f_t)} bis {by}{have} zu erreichen, brauchen Sie {ph(f_n)} pro Monat während {ph(f_m)} Monaten; im Schnitt stehen {ph(f_avail)} zur Verfügung.",
                )
            )
        else:
            f_n = led.add_figure(
                f"Needed per month for {g['name']}", 0.0, "CHF", source_api="goals"
            )
            if available > 0:
                f_m = led.add_figure(
                    f"Months to reach {g['name']} at the available amount",
                    float(-(-remaining // available)),
                    "count",
                    source_api="goals",
                )
                parts.append(
                    run.t(
                        f"{plain(g['name'])}: {ph(f_t)} without a date; at {ph(f_avail)} per month it would take about {ph(f_m)} months.",
                        f"{plain(g['name'])}: {ph(f_t)} ohne Datum; mit {ph(f_avail)} pro Monat dauert es etwa {ph(f_m)} Monate.",
                    )
                )
            else:
                parts.append(
                    run.t(
                        f"{plain(g['name'])}: {ph(f_t)} without a date; at the moment nothing is available per month.",
                        f"{plain(g['name'])}: {ph(f_t)} ohne Datum; aktuell steht pro Monat nichts zur Verfügung.",
                    )
                )
        cells = [
            g["name"] + (" ·" if g["source"] == "memory" else ""),
            by,
            {"fig": f_n},
            {"fig": f_avail},
        ]
        rows_out.append({"cells": cells, "booking_ids": []})
        if f_b:
            children.append(
                {
                    "type": "progress",
                    "label": g["name"],
                    "fig_value": f_b,
                    "fig_target": f_t,
                }
            )
    if goals:
        if needed_total > available + 0.005:
            gap = led.add_figure(
                "Monthly gap to the dated goals",
                round(needed_total - available, 2),
                "CHF",
                source_api="goals",
            )
            flex = [t for t in topics if t["key"] in FLEXIBLE]
            if flex:
                flex_rows = [r for t in flex for r in t["rows"]]
                f_flex = led.add_figure(
                    f"{' and '.join(t['label'] for t in flex)} per month on average, {ctx_label}",
                    round(analysis.sum_abs(flex_rows) / n, 2),
                    "CHF",
                    _ids(flex_rows),
                )
                parts.append(
                    run.t(
                        f"The dated goals together need {ph(gap)} per month more than is available. For comparison: {', '.join(t['label'] for t in flex)} together cost {ph(f_flex)} per month.",
                        f"Die Ziele mit Datum brauchen zusammen {ph(gap)} pro Monat mehr, als zur Verfügung steht. Zum Vergleich: {', '.join(t['label'] for t in flex)} kosten zusammen {ph(f_flex)} pro Monat.",
                    )
                )
        summary_goals = " " + " ".join(parts)
    else:
        summary_goals = run.t(
            " I found no goal with an amount in your accounts or in your memory. Tell me what you are saving for, how much and by when, and I can connect it to these topics.",
            " Ich habe weder in Ihren Konten noch in Ihrer Erinnerung ein Ziel mit Betrag gefunden. Sagen Sie mir, wofür Sie sparen, wie viel und bis wann, dann verbinde ich es mit diesen Themen.",
        )
    if open_goals:
        summary_goals += run.t(
            " Goals without an amount: "
            + ", ".join(plain(n) for n in open_goals)
            + ".",
            " Ziele ohne Betrag: " + ", ".join(plain(n) for n in open_goals) + ".",
        )
    summary = (
        lead
        + summary_goals
        + run.t(
            (
                " Assumption: the same amount is put aside every month until the date."
                if any(g["deadline"] for g in goals)
                else ""
            )
            + " These are calculations from your own bookings, not a recommendation; what to change is your decision.",
            (
                " Annahme: bis zum Datum wird jeden Monat derselbe Betrag zurückgelegt."
                if any(g["deadline"] for g in goals)
                else ""
            )
            + " Das sind Berechnungen aus Ihren eigenen Buchungen, keine Empfehlung; was Sie ändern, entscheiden Sie.",
        )
    )

    if diagram:
        short = run.t(
            f"Over the last {words} full months, {ph(f_in)} came in per month on average and {ph(f_out)} went out. ",
            f"In den letzten {words} vollen Monaten kamen im Schnitt {ph(f_in)} pro Monat herein und {ph(f_out)} gingen hinaus. ",
        )
        if left >= 0:
            short += run.t(
                f"That leaves {ph(f_left)} per month for your goals.",
                f"Damit bleiben {ph(f_left)} pro Monat für Ihre Ziele.",
            )
        else:
            short += run.t(
                f"Spending was {ph(f_left)} per month higher than the money coming in, so the difference came from your savings.",
                f"Die Ausgaben lagen {ph(f_left)} pro Monat über den Einnahmen, die Differenz kam also aus Ersparnissen.",
            )
        summary = short
        led.must_use = [f_in, f_out, f_left]
        led.fixed_text = True

    spec_children = [
        {
            "type": "flow",
            "title": run.t(
                f"Where the money came from and where it went ({ctx_label})",
                f"Woher das Geld kam und wohin es ging ({ctx_label})",
            ),
            "sources": sources,
            "sinks": sinks,
        },
        uispec.slider(
            run.t("Months to look at", "Betrachtete Monate"), "months", 3, 12, 3, n
        ),
    ]
    if rows_out and not diagram:
        spec_children.append(
            uispec.table(
                [
                    run.t("Goal", "Ziel"),
                    run.t("By", "Bis"),
                    run.t("Needs / month", "Braucht / Monat"),
                    run.t("Available", "Verfügbar"),
                ],
                rows_out,
            )
        )
    if diagram:
        children = []
    spec_children += children
    ask = None if diagram else ask_category(run, flow, led)
    if ask:
        spec_children.append(ask)
    if any(g["deadline"] for g in goals) and not diagram:
        spec_children.append(
            uispec.callout(
                "info",
                run.t(
                    "Assumption: the same amount is put aside every month until the date; your usual averages stay as they are.",
                    "Annahme: bis zum Datum wird jeden Monat derselbe Betrag zurückgelegt; Ihre üblichen Durchschnitte bleiben gleich.",
                ),
            )
        )
    if any(g["source"] == "memory" for g in goals) and not diagram:
        spec_children.append(
            uispec.callout(
                "info",
                run.t(
                    "· marks a goal from your memory; its saved amount is not tracked.",
                    "· kennzeichnet ein Ziel aus Ihrer Erinnerung; der gesparte Betrag wird nicht verfolgt.",
                ),
            )
        )
    if left < 0 and not diagram:
        spec_children.append(
            uispec.callout(
                "warn",
                run.t(
                    "Spending includes payments made from savings accounts, for example taxes from a tax account.",
                    "Die Ausgaben enthalten auch Zahlungen von Sparkonten, zum Beispiel Steuern vom Steuerkonto.",
                ),
            )
        )
    return run.finish(
        "money_diagram" if diagram else "topics_and_goals",
        {"months": n},
        summary,
        uispec.stack(*spec_children),
        all_rows + flow["money_in"],
    )


CHOICES = [
    ("Leisure & going out", "restaurants_going_out"),
    ("Food", "groceries"),
    ("Shopping", "online_shopping"),
    ("Other", "other"),
]


def ask_category(run: Run, flow: dict, led: Ledger) -> dict | None:
    best = max(
        flow["unsure"].items(), key=lambda kv: analysis.sum_abs(kv[1]), default=None
    )
    if not best or not best[0] or analysis.sum_abs(best[1]) < 100:
        return None
    name, rows = best
    fid = led.add_figure(
        f"Not yet placed in a topic: {name}, period total",
        analysis.sum_abs(rows),
        "CHF",
        _ids(rows),
    )
    return {
        "type": "choice",
        "question": run.t(
            f"I could not place “{name}” in a topic. Where does it belong?",
            f"Ich konnte „{name}“ keinem Thema zuordnen. Wohin gehört es?",
        ),
        "fig": fid,
        "booking_ids": _ids(rows),
        "pattern": name[:60],
        "options": [{"label": lbl, "category": cat} for lbl, cat in CHOICES],
    }


def run_int(v, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError):
        return default



FIXED = {
    "housing_rent",
    "insurance_health",
    "taxes",
    "loan_interest_amortisation",
    "utilities_telecom",
    "childcare_education",
    "fees",
}


async def _customer(run: Run) -> dict:
    try:
        return await run.bank.get("/customer")
    except Exception:
        return {}


async def scenario_working_hours(run: Run, params: dict) -> Ledger:
    asked = params.get("hours") not in (None, "")
    hours = run_int(params.get("hours"), 80, 20, 100)
    led = run.ledger
    today = run.today
    s6, _ = analysis.months_back(today, 6)
    rows = await analysis.fetch_bookings(
        run.bank, s6, today.isoformat(), direction="credit"
    )
    sal = sorted(
        [
            r
            for r in rows
            if r["type"] == "salary"
            and r["amount"] > 0
            and not run.ctx.is_own_transfer(r)
        ],
        key=lambda r: r["date"],
    )[-6:]
    if not sal:
        raise RecipeError("no salary credit found")
    net = round(float(median(r["amount"] for r in sal)), 2)
    cust = await _customer(run)
    m = re.search(r"(\d{2,3})\s?%", str(cust.get("occupation") or ""))
    current = run_int(m.group(1), 100, 10, 100) if m else 100
    f_net = led.add_figure(
        "Net salary credit per month (median of the last credits)",
        net,
        "CHF",
        _ids(sal),
    )
    f_cur = led.add_figure(
        "Current working percentage (from your customer record)",
        float(current),
        "%",
        source_api="customer",
    )
    f_new_pct = led.add_figure(
        "Working percentage in this what-if", float(hours), "%", source_api="scenario"
    )
    net_new = round(net * hours / current, 2)
    f_net_new = led.add_figure(
        "Net salary per month at the new percentage, simplified",
        net_new,
        "CHF",
        _ids(sal),
        source_api="scenario",
    )
    diff = round(net_new - net, 2)
    f_diff = led.add_figure(
        "Change of the net salary per month",
        abs(diff),
        "CHF",
        _ids(sal),
        source_api="scenario",
    )
    more = diff >= 0
    lead_assumed = (
        ""
        if asked
        else run.t(
            f"You did not name a percentage, so I assumed {ph(f_new_pct)}; move the slider or tell me another one. ",
            f"Sie haben keinen Prozentsatz genannt, ich habe {ph(f_new_pct)} angenommen; verschieben Sie den Regler oder nennen Sie einen anderen. ",
        )
    )
    if hours == current:
        core = run.t(
            f"At {ph(f_cur)} you already work this much; your net salary credit is about {ph(f_net)} per month.",
            f"Mit {ph(f_cur)} arbeiten Sie schon so viel; Ihre Nettolohn-Gutschrift beträgt etwa {ph(f_net)} pro Monat.",
        )
    else:
        core = run.t(
            f"From {ph(f_cur)} to {ph(f_new_pct)}: your net salary credit would go from about {ph(f_net)} to about {ph(f_net_new)} per month, "
            f"about {ph(f_diff)} {'more' if more else 'less'}.",
            f"Von {ph(f_cur)} auf {ph(f_new_pct)}: Ihre Nettolohn-Gutschrift würde von etwa {ph(f_net)} auf etwa {ph(f_net_new)} pro Monat steigen, "
            f"etwa {ph(f_diff)} {'mehr' if more else 'weniger'}."
            if more
            else f"Von {ph(f_cur)} auf {ph(f_new_pct)}: Ihre Nettolohn-Gutschrift würde von etwa {ph(f_net)} auf etwa {ph(f_net_new)} pro Monat sinken, "
            f"etwa {ph(f_diff)} weniger.",
        )
    summary = (
        lead_assumed
        + core
        + run.t(
            " Assumption: your current salary credit scaled in proportion, so the deductions shown on your payslip stay in the same proportion. "
            "Taxes and extra costs such as childcare are not included. If you would like to talk it through, I can bring in an advisor.",
            " Annahme: Ihre heutige Lohn-Gutschrift im gleichen Verhältnis umgerechnet, die Abzüge auf Ihrer Lohnabrechnung bleiben also im gleichen Verhältnis. "
            "Steuern und zusätzliche Kosten wie Kinderbetreuung sind nicht eingerechnet. Wenn Sie es besprechen möchten, hole ich gern eine Beraterin oder einen Berater dazu.",
        )
    )
    led.must_use = [f_net, f_net_new, f_diff]
    led.fixed_text = True
    led.advisor_reason = (
        "A change of working hours is a decision to talk through with an advisor"
    )
    spec = uispec.stack(
        {
            "type": "compare",
            "label": run.t("Net salary per month", "Nettolohn pro Monat"),
            "before_fig": f_net,
            "after_fig": f_net_new,
        },
        uispec.slider(
            run.t("Working percentage", "Arbeitspensum"),
            "hours",
            min(50, hours),
            100,
            5,
            hours,
        ),
        uispec.callout(
            "info",
            run.t(
                "Assumption: your net salary credit scaled in proportion. Taxes, social contributions and extra costs such as childcare are not recalculated.",
                "Annahme: Ihre Nettolohn-Gutschrift im gleichen Verhältnis umgerechnet. Steuern, Sozialabgaben und zusätzliche Kosten wie Kinderbetreuung sind nicht neu berechnet.",
            ),
        ),
    )
    return run.finish("scenario_working_hours", {"hours": hours}, summary, spec, sal)



ESTV = "swisstaxcalculator.estv.admin.ch"


async def scenario_canton_move(run: Run, params: dict) -> Ledger:
    led = run.ledger
    today = run.today
    start = date(today.year - 3, 1, 1).isoformat()
    purchases, _ = await analysis.spending_rows(
        run.bank, run.ctx, start, today.isoformat()
    )
    by_year: dict[str, list[dict]] = {}
    for r in purchases:
        res = categorize.categorize(r, run.ctx.customer_id)
        if res and res.category == "taxes":
            by_year.setdefault(r["date"][:4], []).append(r)
    opened = sorted(
        a["opening_date"] for a in run.ctx.accounts if a.get("opening_date")
    )
    first_year, first_month = (
        (opened[0][:4], int(opened[0][5:7])) if opened else ("", 1)
    )
    cust = await _customer(run)
    city = str(cust.get("city") or "").strip()
    rows_out, parts = [], []
    for year in sorted(by_year):
        rs = by_year[year]
        note = ""
        if year == str(today.year):
            note = run.t("so far", "bisher")
        elif year == first_year and first_month > 1:
            note = run.t(
                f"from {month_abbr[first_month]}", f"ab {month_abbr[first_month]}"
            )
        tag = f" ({note})" if note else ""
        fid = led.add_figure(
            f"Tax payments {year}{tag}", round(analysis.sum_abs(rs), 2), "CHF", _ids(rs)
        )
        rows_out.append({"cells": [year + tag, {"fig": fid}], "booking_ids": _ids(rs)})
        parts.append(f"in {year}{tag}: {ph(fid)}")
    where = (
        run.t(f"You currently live in {city}. ", f"Sie wohnen derzeit in {city}. ")
        if city
        else ""
    )
    known = (
        run.t(
            "From your own bookings, your tax payments were ",
            "Aus Ihren eigenen Buchungen: Ihre Steuerzahlungen waren ",
        )
        + ", ".join(parts)
        + ". "
        if parts
        else run.t(
            "I found no tax payments in your bookings. ",
            "Ich habe keine Steuerzahlungen in Ihren Buchungen gefunden. ",
        )
    )
    summary = (
        where
        + known
        + run.t(
            "Taxes differ strongly between cantons and municipalities and depend on income, household, deductions and wealth, so I do not estimate a tax rate for another place; that would be a guess. "
            f"The official tax calculator of the Federal Tax Administration (ESTV) at {ESTV} compares places with your own figures. "
            "A move also touches health insurance premiums, rent and commuting. Which place do you have in mind? You can also talk to an advisor about it.",
            "Steuern unterscheiden sich stark zwischen Kantonen und Gemeinden und hängen von Einkommen, Haushalt, Abzügen und Vermögen ab, deshalb schätze ich keinen Steuersatz für einen anderen Ort; das wäre geraten. "
            f"Der offizielle Steuerrechner der Eidgenössischen Steuerverwaltung (ESTV) unter {ESTV} vergleicht Orte mit Ihren eigenen Zahlen. "
            "Ein Umzug betrifft auch Krankenkassenprämien, Miete und Arbeitsweg. Welchen Ort haben Sie im Sinn? Sie können dazu auch mit einer Beratung sprechen.",
        )
    )
    children: list[dict] = []
    if rows_out:
        children.append(
            uispec.table(
                [run.t("Year", "Jahr"), run.t("Tax payments", "Steuerzahlungen")],
                rows_out,
            )
        )
    children.append(
        uispec.callout(
            "info",
            run.t(
                f"No tax rates are estimated here. Official calculator: {ESTV}",
                f"Hier werden keine Steuersätze geschätzt. Offizieller Rechner: {ESTV}",
            ),
        )
    )
    children.append(
        uispec.callout(
            "ok",
            run.t(
                "Talk to an advisor about the effects of a move.",
                "Sprechen Sie mit einer Beratung über die Folgen eines Umzugs.",
            ),
        )
    )
    return run.finish(
        "scenario_canton_move",
        {},
        summary,
        uispec.stack(*children),
        [r for rs in by_year.values() for r in rs],
    )



HOURS = re.compile(
    r"\b(reduc\w*|cut|lower|decreas\w*|work|working|go down|drop)\b.{0,40}\b(hours?|working time|pensum|workload|\d{2,3}\s?(%|percent))"
    r"|\b(\d{2,3}\s?(%|percent))\s+(work|job|pensum)|\b(pensum|arbeitszeit|arbeitspensum|stunden)\b.{0,40}\b(reduz\w*|senk\w*|verringer\w*|kürz\w*)|\b(reduz\w*|senk\w*|verringer\w*)\b.{0,30}\b(pensum|arbeitszeit|arbeitspensum)",
    re.I,
)
CANTON = re.compile(
    r"\b(move|moving|relocat\w*|umzug|ziehe?n?|zügel\w*)\b.{0,40}\b(canton|kanton|zurich|zürich|bern|basel|zug|schwyz|geneva|genf|lucerne|luzern|city|stadt|gemeinde)\b|\b(canton|kanton)\b.{0,30}\b(tax|steuer\w*|move|umzug)",
    re.I,
)
GOALS = re.compile(
    r"\b(topics?|themen)\b.{0,50}\b(goals?|ziele?)\b|\b(goals?|ziele?)\b.{0,50}\b(topics?|themen)\b|\b(spending|ausgaben)\b.{0,40}\b(affect|impact|slow|connect|link|beeinfluss\w*)\b.{0,30}\b(goals?|ziele?)\b",
    re.I,
)
DIAGRAM = re.compile(
    r"\b(diagram|picture|graphic|chart|sankey|flow ?chart)\b.{0,30}\b(finances|finance|money|budget|cash ?flow|income and (spending|expenses))\b"
    r"|\b(my )?(finances|money|budget)\b.{0,30}\b(as a |in a |as an? )?(diagram|picture|graphic|chart)\b"
    r"|\b(finanz\w*|geld)\w*\b.{0,25}\b(diagramm|bild|grafik)\b|\b(diagramm|bild|grafik)\b.{0,25}\b(meiner? |meine )?(finanzen|geld)\b",
    re.I,
)


def route(q: str) -> tuple[str, dict] | None:
    if DIAGRAM.search(q):
        return "money_diagram", {}
    if GOALS.search(q):
        return "topics_and_goals", {}
    if CANTON.search(q):
        return "scenario_canton_move", {}
    if HOURS.search(q):
        pct = re.search(r"(\d{2,3})\s?(?:%|percent|prozent)", q, re.I)
        return "scenario_working_hours", ({"hours": int(pct.group(1))} if pct else {})
    return None


NOTE = (
    "Widget attached. Word the answer from the suggested answer, close to its text, with every number as a {{F1}} placeholder. "
    "Do NOT add options, tips, recommendations or next steps, and no new numbers. Keep the caveats (simplified, not a forecast, no tax rates) "
    "and keep the question to the customer if the suggested answer has one. This overrides the four-part structure."
)


async def money_diagram(run: Run, params: dict) -> Ledger:
    return await topics_and_goals(run, {**params, "diagram": True})


RECIPES = {
    "money_diagram": money_diagram,
    "topics_and_goals": topics_and_goals,
    "scenario_working_hours": scenario_working_hours,
    "scenario_canton_move": scenario_canton_move,
}
TITLES = {
    "money_diagram": "Where my money goes",
    "topics_and_goals": "Topics and goals",
    "scenario_working_hours": "Working hours what-if",
    "scenario_canton_move": "Moving to another canton",
}
CATALOG = {
    "money_diagram": (
        "a diagram or picture of my finances: one money-flow graphic of the last months, money in on the left, spending by topic and what is left (or taken from savings) on the right",
        "months=3|6|9|12 (default 3)",
    ),
    "topics_and_goals": (
        "how the customer's spending topics (housing, food, leisure, shopping, ...) connect to their goals and savings: where the money came from and went to, what is left for goals, what each goal needs per month",
        "months=3|6|9|12 (default 3)",
    ),
    "scenario_working_hours": (
        "what-if the customer reduces or changes their working hours, percentage or pensum (e.g. work 80 %, work 50 % again): net salary scaled, fixed costs and everyday spending from the data, room per month before and after",
        "hours=percentage of full time (80 % = 80); leave out if the customer named none",
    ),
    "scenario_canton_move": (
        "what-if the customer moves to another canton or city, tax question: shows only the customer's own tax payments, no tax rates, points to the official ESTV calculator and an advisor",
        "",
    ),
}
RECIPE_PARAMS = {
    "money_diagram": {"months"},
    "topics_and_goals": {"months"},
    "scenario_working_hours": {"hours"},
}
