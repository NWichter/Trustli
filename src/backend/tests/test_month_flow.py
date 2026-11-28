import pytest

from test_jonas_story import ask, isolated, save_lina_goal  # noqa: F401

from app import recipes


FLOW_Q = [
    "Show my income and spending for next month as a flow",
    "Give me an overview of my money next month",
    "Zeig mir nächsten Monat als Flussdiagramm",
    "Show my income and expenditures for the next 3 months as a Sankey",
]


@pytest.mark.parametrize("q", FLOW_Q)
def test_flow_questions_route_to_the_month_plan(q):
    name, params = recipes.route(q)
    assert name == "month_plan" and params["flow"] is True


def _flow(out):
    return next(n for n in out["widget"]["spec"]["children"] if n["type"] == "flow")


def _sums(out, node):
    figs = {f["id"]: f["value"] for f in out["figures"]}
    src = sum(figs[s["fig"]] for s in node["sources"])
    snk = sum(figs[s["fig"]] for s in node["sinks"])
    return figs, src, snk


def test_month_flow_balances_and_shows_the_goal(monkeypatch):
    save_lina_goal(monkeypatch)
    out = ask(monkeypatch, FLOW_Q[0])
    spec = out["widget"]["spec"]["children"]
    assert spec[0]["type"] == "flow"
    node = _flow(out)
    figs, src, snk = _sums(out, node)
    assert abs(src - snk) < 0.05
    income = next(f["value"] for f in out["figures"] if f["label"].startswith("Expected money in"))
    missing = [figs[s["fig"]] for s in node["sources"] if s["label"] == "Missing"]
    assert abs(src - sum(missing) - income) < 0.05
    assert any(s["label"] == "Goal: Lina's birthday present" for s in node["sinks"])
    assert "not booked" in node["title"]
    assert out["unverified_numbers"] == []


def test_month_flow_without_goal_has_no_goal_node(monkeypatch):
    out = ask(monkeypatch, FLOW_Q[1])
    node = _flow(out)
    _, src, snk = _sums(out, node)
    assert abs(src - snk) < 0.05
    assert not any(s["label"].startswith("Goal:") for s in node["sinks"])


def test_existing_next_month_question_also_offers_the_flow(monkeypatch):
    out = ask(monkeypatch, "How should my spending look next month? Show me a diagram")
    spec = out["widget"]["spec"]["children"]
    assert spec[0]["type"] == "bar"
    assert any(n["type"] == "flow" for n in spec)
