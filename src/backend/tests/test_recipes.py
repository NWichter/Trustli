import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "eval"))

import csvdata  # noqa: E402

pytestmark = pytest.mark.skipif(not csvdata.CSV_DIR.exists(), reason="demo data not present")

from app import analysis, recipes  # noqa: E402
from app.validator import expand_placeholders, validate  # noqa: E402

import gold  # noqa: E402

TODAY = date(2026, 11, 27)
PERSONAS = list(csvdata.PERSONAS)


async def run(persona, name, params=None):
    bank = csvdata.FakeBanking(persona)
    return await recipes.run_recipe(name, params or {}, bank, TODAY)


def total_of(led):
    return next(f["value"] for f in led.figures if f["label"].endswith(("to " + led.recipe["params"].get("to", "")) )) if False else None


@pytest.mark.parametrize("persona", PERSONAS)
async def test_online_shops_matches_gold(persona):
    led = await run(persona, "online_shops")
    g = gold.a1_online_shops(persona)
    values = [led.figures[0]["value"]]
    assert any(abs(values[0] - w) < 0.05 for w in [g["value"], *g["alt"]]), (values, g)
    assert led.based_on["count"] >= g["count"] - 1


@pytest.mark.parametrize("persona", PERSONAS)
async def test_rent_matches_gold(persona):
    led = await run(persona, "rent_check")
    g = gold.a2_rent(persona)
    total = next(f for f in led.figures if f["label"].startswith(("Rent paid", "Rent paid")))
    assert abs(total["value"] - g["value"]) < 0.05
    if g["value"]:
        checklist = next(n for n in recipes.uispec.walk(led.spec) if n["type"] == "checklist")
        assert len(checklist["items"]) == len(g["payments"])
        assert all(i["ok"] for i in checklist["items"])


@pytest.mark.parametrize("persona", PERSONAS)
async def test_six_months_matches_gold(persona):
    led = await run(persona, "spending_by_month", {"months": 6})
    g = gold.a3_monthly_spending(persona)
    node = next(n for n in recipes.uispec.walk(led.spec) if n["type"] == "bar")
    figs = {f["id"]: f["value"] for f in led.figures}
    got = [figs[p["fig"]] for p in node["series"]]
    assert len(got) == 6
    for a, b in zip(got, g["values"]):
        assert abs(a - b) < 0.05, (persona, got, g["values"])


@pytest.mark.parametrize("persona", PERSONAS)
async def test_upcoming_matches_gold(persona):
    led = await run(persona, "upcoming", {"days": 30})
    g = gold.a4_upcoming(persona)
    w = led.widget
    assert len(w["rows"]) == g["count"]
    assert abs(sum(r[2] for r in w["rows"]) - g["total"]) < 0.05


async def test_summary_renders_and_validates():
    led = await run("lukas", "online_shops")
    text = expand_placeholders(led.summary, led.figures)
    assert "{{" not in text and "[F1]" in text
    res = validate(text, led.figures)
    assert res["unverified"] == []


async def test_recipe_id_is_signed_and_bound_to_customer():
    rid = recipes.make_id("CUST-001", "online_shops", {"period": "last_month"})
    assert recipes.parse_id(rid, "CUST-001") == ("online_shops", {"period": "last_month"})
    with pytest.raises(recipes.RecipeError):
        recipes.parse_id(rid, "CUST-002")
    with pytest.raises(recipes.RecipeError):
        recipes.parse_id(rid[:-1] + ("0" if rid[-1] != "0" else "1"), "CUST-001")


def test_route_core_questions():
    r = recipes.route
    assert r("How much did I spend in online shops last month?") == ("online_shops", {"period": "last_month"})
    assert r("What rent did I pay in the last 3 months?") == ("rent_check", {"months": 3})
    assert r("Show my spending of the last 6 months as a chart.") == ("spending_by_month", {"months": 6})
    assert r("Show me my payments due in the next 30 days as a widget.") == ("upcoming", {"days": 30})
    assert r("Should I invest in ETFs?") is None
    assert r("How much of my salary goes to rent?") == ("rent_share", {})


async def test_cash_until_salary_daniela():
    led = await run("daniela", "cash_until_salary")
    assert "25 December" in led.summary
    figs = {f["label"]: f["value"] for f in led.figures}
    assert figs["Balance Privatkonto"] == 3075.16
    end = next(f for f in led.figures if f["label"].startswith("Left until payday"))
    assert abs(end["value"] - 124.96) < 0.01
    assert recipes.route("How much money do I have left until my next salary, after all fixed costs?") == ("cash_until_salary", {})
    assert recipes.route("Wie viel bleibt mir bis zum nächsten Lohn?") == ("cash_until_salary", {})


async def test_loan_interest_matches_gold():
    led = await run("marco", "loan_interest", {"year": 2025})
    g = gold.loan_interest_year("marco", 2025)
    assert abs(led.figures[0]["value"] - g["amount"]) < 0.01
    assert recipes.route("How much mortgage interest did we pay in 2025?") == ("loan_interest", {"year": 2025})
    assert recipes.route("When does my next mortgage tranche mature, and what do I have to decide?") == ("loans_overview", {})


async def test_loans_overview_names_next_tranche():
    led = await run("marco", "loans_overview")
    assert "to mature is" in led.summary and "0880-4471.02" in led.summary and "cannot recommend" in led.summary
    from app.agent import mask_identifiers

    masked, _ = mask_identifiers(expand_placeholders(led.summary, led.figures), led.doc_tokens)
    assert validate(masked, led.figures)["unverified"] == []


async def test_credit_check_child_support():
    led = await run("daniela", "credit_check", {"kind": "child_support"})
    items = [n for n in recipes.uispec.walk(led.spec) if n["type"] == "checklist"][0]["items"]
    assert len(items) == 4 and items[-1]["label"] == "2026-11"
    assert recipes.route("Has Lina's child support arrived this month?") == ("credit_check", {"kind": "child_support"})
    assert validate(expand_placeholders(led.summary, led.figures), led.figures)["unverified"] == []


async def test_rate_scenario_is_a_calculation_not_a_forecast():
    led = await run("marco", "rate_scenario", {"delta": 1.0})
    figs = {f["label"]: f["value"] for f in led.figures}
    assert figs["Variable-rate (SARON) balance"] == 112500.0 and abs(figs["Extra interest per year"] - 1125.0) < 0.01
    assert "not a forecast" in led.summary
    assert validate(expand_placeholders(led.summary, led.figures), led.figures)["unverified"] == []
    assert led.widget["type"] == "bar"
    assert recipes.route("What would happen to our costs if SARON went up by 1 %?") == ("rate_scenario", {"delta": 1.0})
    assert recipes.route("How will interest rates develop next year?") is None


async def test_affordability_question_uses_balance_until_salary():
    assert recipes.route("Can I pay the dentist bill and the rent this month without touching Lina's account?") == ("afford_payments", {})
    assert recipes.route("Can I still pay the dentist bill this month?") == ("cash_until_salary", {"afford": True})
    led = await run("daniela", "cash_until_salary", {"afford": True})
    assert led.summary.startswith("Yes. You have")
    assert "counselling" not in led.summary and "Schuldenberatung" not in led.summary
    assert recipes.route("Did I pay my rent in each of the last 3 months?") == ("rent_check", {"months": 3})


@pytest.mark.parametrize("persona", PERSONAS)
async def test_price_increases_run_and_validate(persona):
    led = await run(persona, "price_increases")
    assert validate(expand_placeholders(led.summary, led.figures), led.figures)["unverified"] == []
    print(persona, led.summary[:300])


def test_two_weeks_window_and_subscription_route():
    assert recipes.route("Which bills are due in the next two weeks?") == ("upcoming", {"days": 14})
    assert recipes.route("Which of my subscriptions got more expensive?") == ("price_increases", {})
