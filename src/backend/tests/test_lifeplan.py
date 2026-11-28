import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "eval"))

import csvdata  # noqa: E402

pytestmark = pytest.mark.skipif(not csvdata.CSV_DIR.exists(), reason="demo data not present")

from app import analysis, memory, recipes, uispec  # noqa: E402
from app.validator import expand_placeholders, validate  # noqa: E402

TODAY = date(2026, 11, 27)
PERSONAS = list(csvdata.PERSONAS)


async def run(persona, name, params=None):
    return await recipes.run_recipe(name, params or {}, csvdata.FakeBanking(persona), TODAY)


def fig(led, startswith):
    return next(f for f in led.figures if f["label"].startswith(startswith))


def nodes(led, kind):
    return [n for n in uispec.walk(led.spec) if n["type"] == kind]


def assert_clean(led):
    text = expand_placeholders(led.summary, led.figures)
    assert validate(text, led.figures)["unverified"] == [], text
    refs = uispec.fig_refs(led.spec)
    assert refs <= {f["id"] for f in led.figures}


@pytest.mark.parametrize("persona", ["lukas", "jana", "daniela"])
async def test_topics_and_goals_flow_adds_up(persona):
    led = await run(persona, "topics_and_goals")
    flow = nodes(led, "flow")[0]
    by_id = {f["id"]: f["value"] for f in led.figures}
    sources = sum(by_id[s["fig"]] for s in flow["sources"])
    sinks = sum(by_id[s["fig"]] for s in flow["sinks"])
    assert abs(sources - sinks) < 0.05, (sources, sinks)
    assert led.based_on["count"] > 0
    assert_clean(led)


async def test_topics_use_six_months_when_asked():
    three = await run("jana", "topics_and_goals", {"months": 3})
    six = await run("jana", "topics_and_goals", {"months": 6})
    assert three.recipe["params"] == {"months": 3} and six.recipe["params"] == {"months": 6}
    assert fig(three, "Money in")["value"] != fig(six, "Money in")["value"]


async def test_dated_goal_needs_the_gap_divided_by_the_months(monkeypatch):
    session = memory.Session(
        [{"id": "M-1", "kind": "goal", "text": "I want to save CHF 6000 for a bike by 2027", "created_at": "x"}]
    )
    token = memory.CURRENT.set(session)
    try:
        led = await run("jana", "topics_and_goals")
    finally:
        memory.CURRENT.reset(token)
    needed = next(f for f in led.figures if f["label"].startswith("Needed per month for bike"))
    assert abs(needed["value"] - round(6000 / 13, 2)) < 0.01  # Dec 2027 is 13 months after Nov 2026
    assert any(f["label"].endswith("(from your memory)") for f in led.figures)
    assert session.marked == {"M-1"}


async def test_goals_from_accounts_use_the_account_balance():
    led = await run("jana", "topics_and_goals")
    target = fig(led, "Goal Notgroschen")
    assert target["value"] == 10000
    assert "Notgroschen" in led.summary


async def test_working_hours_scales_the_salary_and_keeps_costs():
    led = await run("lukas", "scenario_working_hours", {"hours": 80})
    net = fig(led, "Net salary credit")
    new = fig(led, "Net salary per month at the new percentage")
    assert abs(new["value"] - net["value"] * 0.8) < 0.01
    assert fig(led, "Change of the net salary per month")["value"] == round(net["value"] * 0.2, 2)
    assert "Taxes and extra costs such as childcare are not included" in led.summary
    assert led.advisor_reason
    assert nodes(led, "slider")[0]["min"] == 50
    assert_clean(led)


async def test_working_hours_starts_from_the_current_percentage():
    led = await run("daniela", "scenario_working_hours", {"hours": 50})
    net = fig(led, "Net salary credit")
    new = fig(led, "Net salary per month at the new percentage")
    assert fig(led, "Current working percentage")["value"] == 60
    assert abs(new["value"] - net["value"] * 50 / 60) < 0.01
    assert_clean(led)


async def test_working_hours_without_a_percentage_assumes_and_asks():
    led = await run("jana", "scenario_working_hours")
    assert led.recipe["params"]["hours"] == 80
    assert "did not name a percentage" in led.summary
    assert led.recipe["id"].startswith("R-scenario_working_hours.")


@pytest.mark.parametrize("persona", ["lukas", "jana", "daniela"])
async def test_canton_move_shows_own_tax_and_no_rates(persona):
    led = await run(persona, "scenario_canton_move")
    assert all(f["label"].startswith("Tax payments") for f in led.figures)
    assert "swisstaxcalculator.estv.admin.ch" in led.summary
    assert "%" not in led.summary
    assert led.based_on["count"] > 0
    assert_clean(led)


def test_routing_without_the_model():
    assert recipes.route("What if I reduce my working hours to 80 %?") == ("scenario_working_hours", {"hours": 80})
    assert recipes.route("What if I work 50 % again?") == ("scenario_working_hours", {"hours": 50})
    assert recipes.route("What changes if I move to another canton?")[0] == "scenario_canton_move"
    assert recipes.route("How do my spending topics affect my goals?") == ("topics_and_goals", {})


async def test_one_unplaced_payee_is_asked_about_once():
    led = await run("lukas", "topics_and_goals")
    choices = nodes(led, "choice")
    assert len(choices) == 1 and choices[0]["pattern"] and len(choices[0]["options"]) >= 3


async def test_onboarding_goal_with_amount_and_date_is_used(monkeypatch):
    from app import profile

    monkeypatch.setattr(
        profile,
        "answers_of",
        lambda cid: {"custom_goal": {"text": "Bike trip", "amount": 3000.0, "date": "2027-05-31"}},
    )
    led = await run("jana", "topics_and_goals")
    needed = next(f for f in led.figures if f["label"].startswith("Needed per month for Bike trip"))
    assert abs(needed["value"] - round(3000 / 6, 2)) < 0.01  # Nov 2026 to May 2027
    assert "Bike trip" in led.summary


def test_planner_prompt_names_the_life_recipes():
    from app import agent

    for name in ("recipe_topics_and_goals", "recipe_scenario_working_hours", "recipe_scenario_canton_move"):
        assert name in agent.PLAN_PROMPT
