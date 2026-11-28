
from datetime import date

from app import demo, freeform, planner, recipes


def test_demo_script_routes_are_off_without_demo_mode(monkeypatch):
    monkeypatch.setattr(demo, "on", lambda: False)
    today = date(2026, 11, 27)
    assert (planner.route("Should we buy a new dining table?", today) or ("",))[0] != "purchase_check"
    assert (planner.route("Create a goal to save for Lina's birthday present", today) or ("",))[0] != "goal_amount"
    assert (recipes.route("How will my spending look next month? Show me a chart") or ("",))[0] != "next_month_plan"
    assert (freeform.route("which stores?") or ("", {}))[1].get("by") != "merchant"
