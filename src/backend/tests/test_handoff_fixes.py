
from app import products, uispec


def chart(**extra):
    return {"type": "stack", "children": [{"type": "bar", "title": "Spending", "series": [], **extra}]}


def test_set_view_keeps_the_picked_chart_type():
    for view in ("line", "donut", "bar"):
        spec = chart(stacked=True)
        uispec.set_view(spec, view)
        node = uispec.primary(spec)
        assert node["view"] == view and node["stacked"] is False
    spec = chart(view="line")
    uispec.set_view(spec, "stacked")
    assert "view" not in uispec.primary(spec) and uispec.primary(spec)["stacked"] is True
    spec = chart()
    uispec.set_view(spec, None)
    assert uispec.primary(spec) == chart()["children"][0]


def test_cost_cutting_questions_do_not_offer_a_savings_product():
    assert products.CUTTING_COSTS.search("help me make a plan to pay for childcare, where can i save")
    assert products.CUTTING_COSTS.search("Wo kann ich sparen?")
    assert not products.CUTTING_COSTS.search("I want to save 3000 for an emergency fund by summer")
    assert not products.CUTTING_COSTS.search("what does my bank offer for saving")


def test_saving_tips_opt_in_is_stored(tmp_path, monkeypatch):
    from app import actions, profile

    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    assert profile.state_view("CUST-T")["tips"] is False
    assert profile.set_tips("CUST-T", True)["tips"] is True
    assert profile.set_tips("CUST-T", False)["tips"] is False
