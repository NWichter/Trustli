import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "eval"))

import csvdata  # noqa: E402

from app import actions, agent, categorize, guardrails, recipes  # noqa: E402,F401
from app.ledger import Ledger  # noqa: E402
from app.validator import expand_placeholders, validate  # noqa: E402

needs_data = pytest.mark.skipif(
    not csvdata.CSV_DIR.exists(), reason="demo data not present"
)
TODAY = date(2026, 11, 27)


async def run(persona, name, params=None):
    return await recipes.run_recipe(
        name, params or {}, csvdata.FakeBanking(persona), TODAY
    )


def test_match_category_from_customer_words():
    assert categorize.match_category("only restaurants") == "restaurants_going_out"
    assert categorize.match_category("Refine the chart: only groceries") == "groceries"
    assert categorize.match_category("just the total") is None


def test_refine_keeps_period_of_previous_chart():
    from app import visitor

    agent.LAST_RECIPE[visitor.scope("C-1")] = ("spending_by_month", {"months": 6})
    plan = agent.refine_plan("Refine the chart: only restaurants", "C-1")
    assert plan == (
        "spending_by_month",
        {"months": 6, "category": "restaurants_going_out", "name": "spending_by_month"},
    )
    assert agent.refine_plan("Refine the chart: only restaurants", "C-unknown") is None
    assert agent.refine_plan("How much is my rent?", "C-1") is None


@needs_data
async def test_category_chart_has_one_value_per_month_and_is_smaller_than_total():
    full = await run("lukas", "spending_by_month", {"months": 6})
    rest = await run(
        "lukas", "spending_by_month", {"months": 6, "category": "restaurants_going_out"}
    )
    assert rest.recipe["params"] == {"months": 6, "category": "restaurants_going_out"}
    bars = next(n for n in recipes.uispec.walk(rest.spec) if n["type"] == "bar")
    assert len(bars["series"]) == 6
    figs = {f["id"]: f["value"] for f in rest.figures}
    total = next(f["value"] for f in rest.figures if f["label"].endswith("to 2026-10"))
    assert abs(sum(figs[p["fig"]] for p in bars["series"]) - total) < 0.05
    assert (
        0
        < total
        < next(f["value"] for f in full.figures if f["label"].endswith("to 2026-10"))
    )
    assert "restaurants" in rest.summary.lower()


@needs_data
async def test_savings_ideas_options_are_calculations_with_traced_numbers():
    led = await run("daniela", "savings_ideas", {"target": 100})
    text = expand_placeholders(led.summary, led.figures)
    assert "Option A" in text and "not a recommendation" in text
    assert "Option B" in text
    assert validate(text, led.figures)["unverified"] == []
    assert not any(w in text.lower() for w in ("best", "i recommend", "you should"))
    fixed = {"housing_rent", "taxes", "insurance_health"}
    assert not any(any(k in f["label"].lower() for k in fixed) for f in led.figures)


def test_savings_question_is_routed():
    assert recipes.route("Where could I save CHF 100 per month?") == (
        "savings_ideas",
        {"target": 100},
    )
    assert (
        recipes.route("Where could I save money?") is None
        or recipes.route("Where could I save money?")[0] == "savings_ideas"
    )


def test_debt_hint_only_with_debt_signals():
    reminder_doc = "Mahnung: Zahlungserinnerung Zahnarztpraxis, Betrag 440.00. Sonst folgt die Betreibung (Inkasso)."
    assert "debt_counselling_hint" not in guardrails.classify(
        "Prepare the payment for the dentist reminder", [reminder_doc]
    )
    assert "debt_counselling_hint" not in guardrails.classify(
        "Can I pay the dentist bill and the rent this month?", [reminder_doc]
    )
    assert "debt_counselling_hint" in guardrails.classify(
        "I cannot pay my bills, I am in debt", []
    )
    assert "debt_counselling_hint" in guardrails.classify(
        "Should I take out a small loan to pay all my bills?", []
    )


def test_no_widget_claim_without_pending_action():
    out = agent.finish(
        "You spent CHF 10. I prepared a spending chart widget for you; you can view it on the dashboard.",
        Ledger(),
        {},
        ["q"],
    )
    assert (
        "widget" not in out["text"].lower() and "dashboard" not in out["text"].lower()
    )
    ledger = Ledger()
    ledger.pending = {"id": "PA-1", "kind": "pin_widget", "title": "t", "token": "x"}
    kept = agent.finish(
        "I prepared a widget for your dashboard, please confirm.", ledger, {}, ["q"]
    )
    assert "widget" in kept["text"].lower()


async def test_payment_open_path_keeps_query_with_plus_encoding():
    rec = {
        "payload": {
            "payment": {
                "name": "Zahnarztpraxis Neuwiesen",
                "iban": "CH93 0076 2011 6238 5295 7",
                "amount": "440.00",
            }
        }
    }
    _, path = await actions._payment(rec, None)
    assert path.startswith("/payments/new?") and "name=Zahnarztpraxis+Neuwiesen" in path


def test_category_only_when_customer_names_it():
    assert categorize.match_category("Show me my monthly spending over the last 6 months as a chart.") is None
