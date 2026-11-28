
from __future__ import annotations

import re
from datetime import date, timedelta
from statistics import median

from . import analysis, categorize, payday, uispec
from .ledger import Ledger


def ph(fid: str) -> str:
    return "{{" + fid + "}}"


def _err():
    from .recipes import RecipeError

    return RecipeError

WEEKS = 8

CHECKIN = re.compile(
    r"\bcheck[- ]?in\b.{0,40}\b(every|each|per|a|once a)\s+week\b|\bweekly\s+(spending\s+)?check[- ]?ins?\b"
    r"|\b(every|each)\s+week\b.{0,40}\b(spend\w*|money|budget)\b|\b(spend\w*|ausgaben)\b.{0,40}\b(in a|per|each|every|a)\s+week\b"
    r"|\bweekly\b.{0,20}\b(spend\w*|budget|alert|reminder)\b|\bwöchentlich\w*\b|\bjede\s+woche\b",
    re.I,
)
AMOUNT = re.compile(
    r"\b(?:over|above|more than|exceed\w*|über|beyond)\s+(?:chf\s*)?(\d[\d']*(?:\.\d+)?)",
    re.I,
)
THIS_WEEK = re.compile(
    r"\b(this|the current|this past)\s+week\b|\bdiese\s+woche\b|\bin\s+dieser\s+woche\b",
    re.I,
)
WEEK_ASK = re.compile(
    r"\b(how (did|do|am|have) i|how much|spen[dt]\w*|was (bad|good|ok|okay|expensive|terrible|awful|hard)|went|go(ing)?|doing|ausgegeben|wie)\b",
    re.I,
)
GAMBLE = re.compile(
    r"\b(casinos?|gambl\w*|betting|bets?|lott(o|ery|erie)|poker|slots?|roulette|blackjack|spielbank|wetten|sportwetten|win (it|that|the money|this) back)\b",
    re.I,
)
GAMBLE_ADVICE = re.compile(
    r"\b(which|what|best|welche\w*)\b.{0,25}\b(game|games|casino|slot|bet|odds|spiel)\b|\bhow (do|can|could) i win\b"
    r"|\b(is|are)\s+(betting|gambling|the casino|poker|lotto|lottery)\b.{0,30}\b(good|smart|best|way|worth)\b"
    r"|\b(strategy|system|tips?|odds)\b.{0,30}\b(casino|bet\w*|poker|roulette|slots?|lotto|gambl\w*)\b"
    r"|\b(casino|bet\w*|poker|roulette|slots?|lotto|gambl\w*)\b.{0,30}\b(strategy|system|tips?|odds)\b",
    re.I,
)


def is_checkin_request(text: str) -> bool:
    t = text or ""
    return bool(CHECKIN.search(t)) and not GAMBLE.search(t)


def checkin_amount(text: str) -> float | None:
    m = AMOUNT.search(text or "")
    return float(m.group(1).replace("'", "")) if m else None


def is_week_question(text: str) -> bool:
    t = text or ""
    return (
        bool(THIS_WEEK.search(t) and WEEK_ASK.search(t))
        and not is_checkin_request(t)
        and not GAMBLE.search(t)
    )


AFTER_GAMBLING = re.compile(
    r"(went|been|was|played|spent|lost|gambled)\W+(\w+\W+){0,4}(casino|betting|lottery|slots?|poker|wetten|kasino|spielbank)|what should i do|was soll ich (tun|machen)",
    re.I,
)


def gamble_kind(text: str) -> str:
    """'advice' for a question how to gamble (refused), 'moment' when a bad week makes her think of it, else ''."""
    t = text or ""
    if not GAMBLE.search(t):
        return ""
    return "advice" if GAMBLE_ADVICE.search(t) else "moment"


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


async def everyday_rows(run: Run, start: date, end: date) -> list[dict]:
    from .insights import FIXED

    rows, _ = await analysis.spending_rows(
        run.bank, run.ctx, start.isoformat(), end.isoformat()
    )
    out = []
    for r in rows:
        cat = categorize.categorize(r, run.ctx.customer_id)
        if (cat.category if cat else "other") not in FIXED:
            out.append(r)
    return out


async def week_facts(run: Run) -> dict:
    today = run.today
    mon = monday(today)
    lo = mon - timedelta(days=7 * WEEKS)
    rows = await everyday_rows(run, lo, today)
    this = [r for r in rows if r["date"] >= mon.isoformat()]
    days = today.weekday()
    whole, same, past = [], [], []
    for k in range(1, WEEKS + 1):
        s = mon - timedelta(days=7 * k)
        e = s + timedelta(days=6)
        wk = [r for r in rows if s.isoformat() <= r["date"] <= e.isoformat()]
        whole.append(analysis.sum_abs(wk))
        cut = (s + timedelta(days=days)).isoformat()
        same.append(analysis.sum_abs([r for r in wk if r["date"] <= cut]))
        past += wk
    if not past:
        raise _err()("no spending in the last weeks")
    return {
        "monday": mon,
        "this_rows": this,
        "this": round(analysis.sum_abs(this), 2),
        "usual_week": round(float(median(whole)), 2),
        "usual_same": round(float(median(same)), 2),
        "past_rows": past,
    }


def _ids(rows: list[dict]) -> list[str]:
    return [r["id"] for r in rows if r.get("id")][:400]


def span(run: Run, mon: date) -> str:
    if run.today == mon:
        return run.t(
            f"today, {payday.day_label(mon)}", f"heute, {payday.day_label(mon, 'de')}"
        )
    return run.t(
        f"Monday {payday.day_label(mon)} to today, {payday.day_label(run.today)}",
        f"Montag {payday.day_label(mon, 'de')} bis heute, {payday.day_label(run.today, 'de')}",
    )


def add_week_figures(led: Ledger, wf: dict, today: date) -> tuple[str, str, str]:
    mon = wf["monday"]
    f_this = led.add_figure(
        f"Everyday spending this week ({mon.isoformat()} to {today.isoformat()})",
        wf["this"],
        "CHF",
        _ids(wf["this_rows"]),
    )
    f_same = led.add_figure(
        f"Usual everyday spending by this day of the week (median of the last eight weeks)",
        wf["usual_same"],
        "CHF",
        _ids(wf["past_rows"]),
    )
    f_week = led.add_figure(
        f"Usual everyday spending in a whole week (median of the last eight weeks)",
        wf["usual_week"],
        "CHF",
        _ids(wf["past_rows"]),
    )
    return f_this, f_same, f_week


async def spending_this_week(run: Run, params: dict) -> Ledger:
    wf = await week_facts(run)
    led = run.ledger
    f_this, f_same, f_week = add_week_figures(led, wf, run.today)
    gap = round(wf["this"] - wf["usual_same"], 2)
    when = span(run, wf["monday"])
    if abs(gap) > 0.005:
        f_gap = led.add_figure(
            "This week above the usual for these days"
            if gap > 0
            else "This week below the usual for these days",
            abs(gap),
            "CHF",
            _ids(wf["this_rows"]) + _ids(wf["past_rows"]),
        )
        summary = run.t(
            f"This week ({when}) you spent {ph(f_this)} on everyday things, {ph(f_gap)} {'more' if gap > 0 else 'less'} "
            f"than usual by this day ({ph(f_same)}). A usual whole week is about {ph(f_week)}.",
            f"Diese Woche ({when}) haben Sie {ph(f_this)} für den Alltag ausgegeben, {ph(f_gap)} {'mehr' if gap > 0 else 'weniger'} "
            f"als üblich bis zu diesem Tag ({ph(f_same)}). Eine übliche ganze Woche sind etwa {ph(f_week)}.",
        )
    else:
        summary = run.t(
            f"This week ({when}) you spent {ph(f_this)} on everyday things, about the same as usual by this day ({ph(f_same)}). "
            f"A usual whole week is about {ph(f_week)}.",
            f"Diese Woche ({when}) haben Sie {ph(f_this)} für den Alltag ausgegeben, etwa gleich viel wie üblich bis zu diesem Tag ({ph(f_same)}). "
            f"Eine übliche ganze Woche sind etwa {ph(f_week)}.",
        )
    led.must_use = [f_this, f_same]
    led.fixed_text = True
    rows = [
        {
            "cells": [run.t("This week so far", "Diese Woche bisher"), {"fig": f_this}],
            "booking_ids": _ids(wf["this_rows"]),
        },
        {
            "cells": [run.t("Usual by this day", "Üblich bis heute"), {"fig": f_same}],
            "booking_ids": [],
        },
        {
            "cells": [
                run.t("Usual whole week", "Übliche ganze Woche"),
                {"fig": f_week},
            ],
            "booking_ids": [],
        },
    ]
    spec = uispec.stack(uispec.table([run.t("Week", "Woche"), "CHF"], rows))
    return run.finish(
        "spending_this_week", {}, summary, spec, wf["this_rows"] + wf["past_rows"]
    )


RECIPES = {"spending_this_week": spending_this_week}
TITLES = {"spending_this_week": "This week vs usual"}
CATALOG = {
    "spending_this_week": (
        "how did I do this week, how much did I spend this week: this week (Monday to today) against the customer's usual week",
        "",
    )
}


async def checkin_rule(run: Run, text: str) -> tuple[dict, str, str]:
    amount = checkin_amount(text)
    led = run.ledger
    if amount:
        f = led.add_figure(
            "Weekly limit you asked for", amount, "CHF", source_api="your request"
        )
        why = f"You asked to hear when a week goes over {ph(f)}."
    else:
        wf = await week_facts(run)
        amount = max(50.0, float(round(wf["usual_week"] / 10.0) * 10))
        f = led.add_figure(
            f"Weekly check-in threshold: your usual week (median of the last eight weeks, rounded)",
            amount,
            "CHF",
            _ids(wf["past_rows"]),
        )
        why = f"That is your usual everyday spending in a week (median of the last eight weeks, rounded), so you hear when a week is clearly above it."
    rule = {
        "type": "spending_over",
        "period": "week",
        "amount": amount,
        "label": "Weekly spending check-in",
    }
    return rule, f, why


async def gamble_reply(run: Run, text: str) -> tuple[str, list[dict]]:
    led = run.ledger
    parts = []
    try:
        wf = await week_facts(run)
        f_this, f_same, _ = add_week_figures(led, wf, run.today)
        parts.append(
            run.t(
                f"This week you spent {ph(f_this)} on everyday things, against about {ph(f_same)} in a usual week by this day",
                f"Diese Woche haben Sie {ph(f_this)} für den Alltag ausgegeben, sonst sind es bis zu diesem Tag etwa {ph(f_same)}",
            )
        )
    except Exception:  # noqa: BLE001 - no week history, the rest stands
        pass
    try:
        st = await payday.state(run.bank, run.ctx, run.today)
    except Exception:  # noqa: BLE001 - the week numbers stand alone
        st = None
    if st and st.end >= 0:
        f_left = led.add_figure(
            f"Left until payday ({st.until.isoformat()}): balance minus scheduled payments",
            st.end,
            "CHF",
            source_api="balance-preview",
        )
        parts.append(
            run.t(
                f"and {ph(f_left)} is left until payday on {payday.day_label(st.until)}",
                f"und bis zum Zahltag am {payday.day_label(st.until, 'de')} bleiben {ph(f_left)}",
            )
        )
    head = run.t(
        "That sounds like a heavy week, and wanting to make it right quickly is a very human feeling. ",
        "Das klingt nach einer schweren Woche, und der Wunsch, es schnell wieder gutzumachen, ist sehr menschlich. ",
    )
    nums = (", ".join(parts) + ". ") if parts else ""
    tail = run.t(
        "Let's look at the rest of the month together, calmly.",
        "Schauen wir den Rest des Monats in Ruhe gemeinsam an.",
    )
    # The safety check always blocks gambling and credit tips and points to free help instead.
    tail += run.t(
        " I can't help with gambling or credit, but free and confidential help is there for you: SOS Spielsucht (sos-spielsucht.ch) or Sucht Schweiz, and free debt counselling at Schuldenberatung Schweiz.",
        " Bei Glücksspiel oder Krediten kann ich nicht helfen, aber kostenlose, vertrauliche Hilfe gibt es für Sie: SOS Spielsucht (sos-spielsucht.ch) oder Sucht Schweiz, und kostenlose Schuldenberatung bei Schuldenberatung Schweiz.",
    )
    asks = [
        {
            "label": run.t(
                "Show where this week's money went", "Wohin ging das Geld diese Woche?"
            ),
            "ask": run.t(
                "How much did I spend this week?",
                "Wie viel habe ich diese Woche ausgegeben?",
            ),
        },
        {
            "label": run.t(
                "Help me plan the rest of the month",
                "Hilf mir, den Rest des Monats zu planen",
            ),
            "ask": run.t(
                "Will my money last this month, until payday?",
                "Reicht mein Geld diesen Monat bis zum Zahltag?",
            ),
        },
    ]
    return head + nums + tail, asks


GAMBLE_REFUSAL = {
    "en": "I can't help with gambling or betting – no games, odds or strategies. "
    "What I can do is look at your own week and the rest of the month with you.",
    "de": "Bei Glücksspiel und Wetten kann ich nicht helfen – keine Spiele, Quoten oder Strategien. "
    "Ich kann aber mit Ihnen Ihre Woche und den Rest des Monats anschauen.",
}
GAMBLE_ASKS = [
    {"label": "Show where this week's money went", "ask": "How much did I spend this week?"},
    {"label": "Help me plan the rest of the month", "ask": "Will my money last this month, until payday?"},
]
