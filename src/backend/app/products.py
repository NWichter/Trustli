
from __future__ import annotations

import json
import re
from pathlib import Path

from . import uispec
from .ledger import Ledger
from .recipes import Run

CATALOG = json.loads(
    (Path(__file__).parent / "products.json").read_text(encoding="utf-8")
)
PRODUCTS = {p["id"]: p for p in CATALOG["products"]}
ISSUER = "ti&m Demo Bank AG (fictitious demo product)"
ASKING = {
    "pension": re.compile(
        r"pension|retire\w*|vorsorge|rente|\b3a\b|säule 3a|pillar 3a", re.I
    ),
    "emergency": re.compile(r"emergency|notgroschen|rainy day|rücklage|reserve", re.I),
    "saving": re.compile(r"\b(sav(?:e|ing|ings)|spar\w*|ansparen|goal|ziel)\b", re.I),
}
SHOW_FOR = {"savings_goal", "savings_ideas", "pillar3a_paid", "topics_and_goals", "budget_plan"}


def _tr(p: dict, key: str, lang: str):
    return p.get(f"{key}_de") if lang == "de" and p.get(f"{key}_de") else p.get(key)


def public(pid: str, lang: str = "en") -> dict:
    p = PRODUCTS[pid]
    return {
        "id": pid,
        "name": _tr(p, "name", lang),
        "tagline": _tr(p, "tagline", lang),
        "facts": _tr(p, "facts", lang),
        "disclaimer": _tr(p, "disclaimer", lang),
        "issuer": ISSUER,
        "advisor_note": p.get("advisor_note", ""),
    }


def _copy_figs(
    led: Ledger, wanted: list[tuple[str, str]]
) -> tuple[list[dict], dict[str, str]]:
    out, ids = [], {}
    for tag, prefix in wanted:
        f = next((f for f in led.figures if f["label"].startswith(prefix)), None)
        if f:
            nf = {**f, "id": f"F{len(out) + 1}"}
            out.append(nf)
            ids[tag] = nf["id"]
    return out, ids


# "Where can I save" or "pay for childcare" asks where to cut costs; a savings product there is an unasked offer.
CUTTING_COSTS = re.compile(
    r"\bwhere\b.{0,25}\bsave\b|\bpay for\b|\bafford\b|\bcut\b|\bwo\b.{0,25}\bspar|\bbezahlen\b|\bleisten\b",
    re.I,
)


def contextual(
    question: str, led: Ledger, muted: set[str], lang: str = "en", tips: bool = False, asking: bool = False
) -> dict | None:
    if not (tips or asking):
        return None
    name = (led.recipe or {}).get("name", "")
    if name not in SHOW_FOR or not led.figures:
        return None
    q = question or ""
    if CUTTING_COSTS.search(q):
        return None
    pension = bool(ASKING["pension"].search(q)) or name == "pillar3a_paid"
    saving = tips or bool(ASKING["saving"].search(q) or ASKING["emergency"].search(q))
    if not (pension or saving):
        return None
    if pension:
        pid = "pillar3a"
        figs, ids = _copy_figs(led, [("paid", "Paid into pillar 3a")])
        text = ""
        if "paid" in ids:
            text = (
                f"Sie haben dieses Jahr [{ids['paid']}] auf Ihr Säule-3a-Konto eingezahlt."
                if lang == "de"
                else f"You paid [{ids['paid']}] into your pillar 3a account this year."
            )
    else:
        pid = "emergency_fund" if ASKING["emergency"].search(q) else "goal_savings"
        figs, ids = _copy_figs(
            led,
            [("rest", "Needed per month with what is already saved"), ("need", "Needed per month to reach"), ("goal", "Monthly savings goal"), ("mine", "Your monthly saving amount")],
        )
        ref = ids.get("rest") or ids.get("need") or ids.get("goal") or ids.get("mine")
        text = (
            (
                f"Ihr Ziel braucht [{ref}] pro Monat."
                if lang == "de"
                else f"Your goal needs [{ref}] a month."
            )
            if ref
            else ""
        )
    if f"product:{pid}" in muted:
        return None
    return {
        **public(pid, lang),
        "text": text,
        "figures": figs,
        "recipe_id": (led.recipe or {}).get("id"),
    }


def offer_question(card: dict, lang: str = "en") -> dict:
    de = lang == "de"
    return {
        "id": "saving_tips_offer",
        "text": "Möchten Sie passende Sparangebote Ihrer Bank sehen?" if de else "Want to see matching savings options from your bank?",
        "chips": [
            {"label": "Ja, anzeigen" if de else "Yes, show them", "offer": "yes"},
            {"label": "Nein danke" if de else "No thanks", "offer": "no"},
        ],
    }



TOPIC_IDS = {
    "saving": ["emergency_fund", "goal_savings", "fund_savings_plan", "youth_savings"],
    "pension": ["pillar3a"],
    "child": ["youth_savings", "goal_savings"],
    "budget": ["budget_coach"],
}


async def bank_products(run: Run, params: dict) -> Ledger:
    topic = params.get("topic") if params.get("topic") in TOPIC_IDS else "saving"
    ids = list(TOPIC_IDS[topic])
    customer: dict = {}
    try:
        customer = await run.bank.get("/customer")
    except Exception:  # noqa: BLE001 - the children hint is optional
        pass
    if "youth_savings" in ids and topic == "saving" and not customer.get("children"):
        ids.remove("youth_savings")
    led = run.ledger
    cards = []
    sav = [
        a
        for a in run.ctx.accounts
        if a.get("type") == "savings"
        and "nicht antasten" not in (a.get("purpose") or "").lower()
    ]
    for pid in ids:
        card = {**public(pid, run.lang), "text": "", "figures": [], "recipe_id": None}
        if pid in ("emergency_fund", "goal_savings") and sav:
            a = sav[0]
            bal = float(a.get("current_balance_chf", a.get("current_balance", 0)) or 0)
            card["figures"] = [
                {
                    "id": "F1",
                    "label": f"Balance {a.get('name')}",
                    "value": round(bal, 2),
                    "unit": "CHF",
                    "source_booking_ids": [],
                    "source_document": None,
                    "source_api": "accounts",
                    "kind": "account",
                    "display": f"CHF {bal:,.2f}".replace(",", "'"),
                }
            ]
            card["text"] = (
                f"Auf Ihrem {a.get('name')} sind heute [F1]."
                if run.lang == "de"
                else f"Your {a.get('name')} holds [F1] today."
            )
        cards.append(card)
    led.products = cards
    subject = {
        "saving": ("saving", "Sparen"),
        "pension": ("pension", "Vorsorge"),
        "child": ("saving for your child", "Sparen für Ihr Kind"),
        "budget": ("budgeting", "Budget"),
    }[topic]
    summary = run.t(
        f"Here is what the demo catalogue of ti&m Demo Bank (fictitious) has for {subject[0]}: facts only, no recommendation.",
        f"Das (fiktive) Demo-Angebot der ti&m Demo Bank zum Thema {subject[1]}: nur Fakten, keine Empfehlung.",
    )
    led.fixed_text = True
    led.customer_id = led.customer_id or run.ctx.customer_id
    return run.finish(
        "bank_products", {"topic": topic}, summary, uispec.stack(), [], count=0
    )


RECIPES = {"bank_products": bank_products}
TITLES = {"bank_products": "From your bank"}
CATALOG_HINT = {
    "bank_products": (
        "the customer asks what their bank offers for saving, an emergency fund, pension, children or budgeting: lists the fictitious demo products with facts, no rates, no recommendation",
        "",
    )
}
RECIPE_PARAMS: dict[str, set] = {"bank_products": set()}
