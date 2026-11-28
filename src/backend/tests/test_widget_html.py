
import sys
from datetime import date
from types import SimpleNamespace

from app import actions, recipes, uispec, widget_html  # noqa: F401

from bankstub import ROOT

sys.path.insert(0, str(ROOT / "src" / "eval"))
import csvdata  # noqa: E402

FIGS = [
    {"id": "F1", "value": 5000.0},
    {"id": "F2", "value": 1234.5},
    {"id": "F3", "value": 800.0},
    {"id": "F4", "value": 2965.5},
    {"id": "F5", "value": 900.0},
]


def led_for(spec):
    return SimpleNamespace(
        spec=spec,
        figures=FIGS,
        based_on={"booking_ids": ["BK-1", "BK-2"], "count": 2},
        recipe={"id": "R-x"},
    )


def test_flow_pins_as_html_svg_with_amounts_and_palette():
    flow = {
        "type": "flow",
        "title": "Money flow",
        "sources": [{"label": "Salary", "fig": "F1"}],
        "sinks": [{"label": "Rent", "fig": "F2"}, {"label": "Groceries", "fig": "F3"}, {"label": "Left over", "fig": "F4"}],
    }
    c = uispec.declarative_custom(led_for({"type": "stack", "children": [flow]}), "show flow")
    assert c["format"] == "html" and c["height"] > 200
    h = c["html"]
    assert "<svg" in h and "<script" not in h
    for s in ("Rent", "Groceries", "Left over", "CHF 1'234.50", "CHF 5'000.00", "#2E6B66"):
        assert s in h
    assert "Built by TrustRoom from 2 bookings" in h
    assert c["source"]["booking_ids"] == ["BK-1", "BK-2"] and c["prompt"] == "show flow"


def test_line_donut_and_plain_bar_are_html():
    pts = [{"label": "A", "fig": "F2"}, {"label": "B", "fig": "F3"}, {"label": "C", "fig": "F5"}]
    for kind in ("line", "donut", "bar"):
        c = uispec.declarative_custom(led_for({"type": kind, "title": "T", "series": pts}))
        assert c["format"] == "html" and "<svg" in c["html"] and "#2E6B66" in c["html"], kind


def test_picked_view_and_grouped_bars():
    pts = [{"label": "A", "fig": "F2"}, {"label": "B", "fig": "F3"}]
    c = uispec.declarative_custom(led_for({"type": "bar", "view": "donut", "series": pts}))
    assert "<circle" in c["html"]
    groups = [
        {"label": "Food", "bars": [{"label": "Actual", "fig": "F2"}, {"label": "Your assumption", "fig": "F3", "scenario": True}]},
        {"label": "Rent", "bars": [{"label": "Actual", "fig": "F4"}, {"label": "Your assumption", "fig": "F5", "scenario": True}]},
    ]
    node = {"type": "bar", "groups": groups, "legend": ["Actual", "Your assumption"], "series": []}
    g = uispec.declarative_custom(led_for(node))["html"]
    assert 'fill="url(#h)"' in g and "Your assumption" in g
    assert "<polyline" not in uispec.declarative_custom(led_for({**node, "view": "line"}))["html"]
    months = [{**groups[0], "label": "Sep"}, {**groups[1], "label": "Oct"}]
    assert "<polyline" in uispec.declarative_custom(led_for({**node, "groups": months, "view": "line"}))["html"]
    assert "<rect" in uispec.declarative_custom(led_for({**node, "stacked": True}))["html"]


def test_kpi_and_table_stay_declarative_and_legacy_is_unchanged():
    k = uispec.declarative_custom(led_for({"type": "kpi", "label": "Rent", "fig": "F2"}))
    assert k["format"] == "declarative" and k["spec"]["type"] == "kpi"
    t = uispec.declarative_custom(led_for({"type": "table", "columns": ["A"], "rows": [{"cells": [{"text": "x"}]}]}))
    assert t["format"] == "declarative" and t["spec"]["type"] == "table"
    legacy = uispec.to_legacy({"type": "flow", "sinks": [{"label": "Rent", "fig": "F2"}]}, FIGS)
    assert legacy["type"] == "bar" and legacy["labels"] == ["Rent"]


def test_money_diagram_recipe_renders_html():
    import asyncio

    led = asyncio.run(recipes.run_recipe("money_diagram", {}, csvdata.FakeBanking("daniela"), date(2026, 11, 27), "en"))
    c = uispec.declarative_custom(led)
    assert c["format"] == "html" and "<svg" in c["html"] and "CHF" in c["html"]


def test_formats():
    assert widget_html.chf(1234.5) == "CHF 1'234.50"
