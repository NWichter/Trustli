
import pytest

from datetime import date

from app import guardrails, nextmonth, recipes


@pytest.fixture(autouse=True)
def _demo_mode_on(monkeypatch):
    from app import demo

    monkeypatch.setattr(demo, "on", lambda: True)


def test_next_month_questions_route_to_the_plan():
    for q in (
        "How will my spending look next month? Show me a chart",
        "How should my spending look next month? Show me a diagram",
    ):
        assert recipes.route(q) == ("month_plan", {}), q
    for q in ("I want to save 300 by next month", "Will my money last until next month?"):
        assert not nextmonth.wants(q), q


def test_month_after_crosses_the_year():
    assert nextmonth.month_after(date(2026, 11, 27)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert nextmonth.month_after(date(2026, 12, 15)) == (date(2027, 1, 1), date(2027, 1, 31))


def test_gambling_block_sits_in_the_input_layer():
    g = next(x for x in guardrails.build({"gambling_blocked": "Safety check"}) if x["id"] == "gambling_blocked")
    assert g["layer"] == "input" and g["triggered"]


async def test_next_month_plan_for_daniela_includes_her_goal(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src" / "eval"))
    import csvdata

    from app import actions, planner
    from app.validator import expand_placeholders, validate

    if not csvdata.CSV_DIR.exists():
        return
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    planner.store_goal("CUST-003", {"name": "Lina's birthday present", "target": 300, "by": "2027-03-31", "monthly": 75})
    led = await recipes.run_recipe("next_month_plan", {}, csvdata.FakeBanking("daniela"), date(2026, 11, 27))
    text = expand_placeholders(led.summary, led.figures)
    assert "Lina's birthday present" in text and "not a forecast" in text
    assert validate(text, led.figures)["unverified"] == []
    chart = led.spec["children"][0]
    assert [s["label"] for s in chart["series"]][:3] == ["2026-08", "2026-09", "2026-10"]
    assert chart["series"][-1]["scenario"] is True and chart["series"][-1]["label"].startswith("December")
    due = next(f for f in led.figures if f["label"].startswith("Payments already due"))
    assert due["value"] == 2510.2  # Dec 2026 upcoming payments in the demo data, Jan rent on 28 Dec included
