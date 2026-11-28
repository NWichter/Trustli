
from fastapi.testclient import TestClient

from app.main import app
from app import egress, goalplan, planner  # noqa: E402

from bankstub import BankNet

H = {"Authorization": "Bearer tok-daniela"}
PLAN = {
    "month": "next",
    "lines": [
        {"key": "goal", "label": "Holiday", "kind": "goal", "amount": 300},
        {"key": "food", "label": "Food", "kind": "planned", "amount": 900},
        {"key": "eating_out", "label": "Eating out", "kind": "usual", "amount": 80},
        {"key": "insurance_health", "label": "Health insurance", "kind": "fixed", "amount": 400},
    ],
}


def setup(monkeypatch):
    monkeypatch.setattr(egress, "request", BankNet("daniela"))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    return TestClient(app)


def test_goal_widget_from_the_plan(monkeypatch):
    c = setup(monkeypatch)
    r = c.post("/api/actions", json={"kind": "goal_recipe", "plan": PLAN}, headers=H)
    assert r.status_code == 200, r.text
    rid = r.json()["recipe_id"]
    assert rid.startswith("R-goal_progress.")
    out = c.post(f"/api/recipes/{rid}/run", json={}, headers=H).json()
    figs = {f["label"]: f["value"] for f in out["figures"]}
    assert figs["Your plan: Holiday per month"] == 300.0
    spec = out["widget"]["spec"]
    assert spec["children"][0]["type"] == "bar"
    table = next(n for n in spec["children"] if n["type"] == "table")
    assert [r["cells"][0]["text"] for r in table["rows"]] == ["Food", "Eating out"]


def test_plan_without_goal_has_no_goal_widget(monkeypatch):
    c = setup(monkeypatch)
    plan = {"month": "next", "lines": [ln for ln in PLAN["lines"] if ln["kind"] != "goal"]}
    assert c.post("/api/actions", json={"kind": "goal_recipe", "plan": plan}, headers=H).status_code == 422


def test_save_plan_says_how_she_saves_and_keeps_it_with_the_goal(monkeypatch):
    c = setup(monkeypatch)
    pa = c.post("/api/actions", json={"kind": "save_plan", "plan": PLAN}, headers=H).json()
    how = next(f["value"] for f in pa["fields"] if f["label"] == "How you want to save")
    assert "Holiday" in how and "Food CHF 900" in how
    goalplan.store("CUST-TEST", goalplan.params(PLAN))
    g = next(x for x in planner.stored_goals("CUST-TEST") if x["name"] == "Holiday")
    assert g["monthly"] == 300.0 and "Food CHF 900" in g["plan"]
