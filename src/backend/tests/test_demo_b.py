
import pytest

from datetime import date

from app import actions, freeform, planner
from app.validator import expand_placeholders, validate
from test_retest_fixes import needs_data, run


@pytest.fixture(autouse=True)
def _demo_mode_on(monkeypatch):
    from app import demo

    monkeypatch.setattr(demo, "on", lambda: True)

TODAY = date(2026, 11, 27)


def test_routes():
    assert (freeform.route("At which grocery stores did I pay how much? Show me a chart") or ("", {}))[1].get("by") != "merchant"
    assert planner.route("Create a goal to save for Lina's birthday present", TODAY) == (
        "goal_amount",
        {"label": "Lina's birthday present"},
    )
    assert planner.route("I want to save for Lina's christmas present", TODAY)[0] == "goal_amount"
    assert (planner.route("Where could I save to pay for this?", TODAY) or ("",))[0] != "goal_amount"
    assert planner.route("Save CHF 200 for Lina's birthday present", TODAY) == (
        "savings_goal",
        {"target": 200.0, "label": "Lina's birthday present"},
    )
    assert planner.route("Should we buy a new dining table?", TODAY) == ("purchase_check", {"label": "dining table"})
    assert planner.route("Soll ich einen neuen Esstisch kaufen?", TODAY)[0] == "purchase_check"
    assert planner.route("Should I buy a dining table for 500?", TODAY)[0] == "afford_amount"


@needs_data
async def test_spending_per_store_is_sorted_and_traced():
    led = await run("daniela", "spending_filtered", {"category": "groceries", "by": "merchant"})
    bars = led.spec["children"][0]["series"]
    values = [next(f["value"] for f in led.figures if f["id"] == b["fig"]) for b in bars]
    assert values == sorted(values, reverse=True) and len(values) > 1
    assert all(b["booking_ids"] for b in bars)
    text = expand_placeholders(led.summary, led.figures)
    assert "went to" in text and validate(text, led.figures)["unverified"] == []


@needs_data
async def test_purchase_check_mentions_saved_goal(tmp_path, monkeypatch):
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    planner.store_goal("CUST-003", {"name": "Lina's birthday present", "target": 200, "by": "2027-03-31", "monthly": 50})
    led = await run("daniela", "purchase_check", {"label": "dining table"})
    text = expand_placeholders(led.summary, led.figures)
    assert "You are also saving for Lina's birthday present" in text
    assert validate(text, led.figures)["unverified"] == []
    assert not any(w in text.lower() for w in ("you should", "i recommend", "don't buy"))
    assert [c["label"] for c in led.follow_up["chips"]] == ["CHF 200", "CHF 500", "CHF 1000"]


@needs_data
async def test_goal_amount_asks_with_chips():
    led = await run("daniela", "goal_amount", {"label": "Lina's birthday present"})
    assert "how much" in led.summary.lower()
    assert led.follow_up["chips"][0]["intent"] == "goal_date"
