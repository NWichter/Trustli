
import re

import pytest
from fastapi.testclient import TestClient

from app import egress
from app.main import app
from app import planner

from bankstub import BankNet

AUTH = {"Authorization": "Bearer tok-daniela"}


def ask(monkeypatch, question, persona="daniela", **extra):
    net = BankNet(persona)
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    r = TestClient(app).post(
        "/api/agent", json={"messages": [{"role": "user", "content": question}], **extra}, headers={"Authorization": f"Bearer tok-{persona}"}
    )
    assert r.status_code == 200, r.text
    return r.json()


def goal_node(out):
    return next(n for n in out["widget"]["spec"]["children"] if n["type"] == "goal")


def fig(out, start):
    return next(f for f in out["figures"] if f["label"].startswith(start))


BUDGET = "can you create for me a chart with my goals i want to spend 1000.- on food and 500.- on rent next month show me how much i have left then"


def test_budget_plan_uses_her_amounts_exactly(monkeypatch):
    out = ask(monkeypatch, BUDGET)
    assert out["receipt"]["tools"][0]["name"] == "recipe:budget_plan"
    mine = sorted(f["value"] for f in out["figures"] if f["label"].startswith("Your amount"))
    assert mine == [500.0, 1000.0]
    assert "December" in out["text"] and out["unverified_numbers"] == []
    inc = fig(out, "Expected money in")
    assert abs(inc["value"] - 4052.12) < 0.01 and inc["source_booking_ids"]
    spec = out["widget"]["spec"]
    types = [n["type"] for n in spec["children"]]
    assert "planner" in types and "bar" in types
    planner_node = next(n for n in spec["children"] if n["type"] == "planner")
    keys = {i["key"]: i for i in planner_node["items"]}
    assert keys["food"]["kind"] == "planned" and keys["rent"]["kind"] == "planned"
    assert keys["insurance_health"]["locked"] is True


def test_budget_plan_left_is_income_minus_everything(monkeypatch):
    out = ask(monkeypatch, "i wanna spend 800 on food and 1640 on rent in december, whats left of my salary?")
    left = [f for f in out["figures"] if f["label"].startswith(("Left per month", "Short per month"))]
    assert left and "December" in out["text"]


def test_budget_plan_german(monkeypatch):
    out = ask(monkeypatch, "ich möchte nächsten Monat 900 für Essen und 1640 für Miete ausgeben, was bleibt mir übrig?")
    assert out["receipt"]["tools"][0]["name"] == "recipe:budget_plan"
    assert "Dezember" in out["text"] and "Expected" not in out["text"]


def test_afford_amount(monkeypatch):
    out = ask(monkeypatch, "can i afford a new washing machine for 800.-")
    assert out["receipt"]["tools"][0]["name"] == "recipe:afford_amount"
    assert any(f["value"] == 800.0 for f in out["figures"])
    assert "payday" in out["text"] and out["unverified_numbers"] == []
    assert len(re.findall(r"[.!?](?:\s|$)", out["text"])) <= 3


def test_savings_goal_months_and_per_month(monkeypatch):
    out = ask(monkeypatch, "I want to save 3000 for an emergency fund by summer, how much per month?")
    assert out["receipt"]["tools"][0]["name"] == "recipe:savings_goal"
    months = fig(out, "Months until")
    assert months["value"] == 7
    per = next(f for f in out["figures"] if f["label"].startswith("Needed per month to reach"))
    assert abs(per["value"] - 428.57) < 0.01
    node = goal_node(out)
    assert node["save"]["account_id"] == "ACC-SAV" and node["saved"] > 0 and node["fig_value"]
    assert len(re.findall(r"[.!?](?:\s|$)", out["text"])) == 1


def test_savings_goal_trip_next_september(monkeypatch):
    out = ask(monkeypatch, "I want to save 12000 for a trip by next september, how much per month do I need?", persona="lukas")
    assert fig(out, "Months until")["value"] == 10
    per = next(f for f in out["figures"] if f["label"].startswith("Needed per month to reach"))
    assert per["value"] == 1200.0


def test_monthly_amount_fit_german(monkeypatch):
    out = ask(monkeypatch, "ich möchte 500 pro monat sparen, reicht mein geld dafür?", persona="jana")
    assert out["receipt"]["tools"][0]["name"] == "recipe:savings_goal"
    assert "pro Monat" in out["text"]


def test_plan_for_childcare_has_goal_row(monkeypatch):
    out = ask(monkeypatch, "help me make a plan to pay for childcare, where can i save")
    node = next(n for n in out["widget"]["spec"]["children"] if n["type"] == "planner")
    goal = next(i for i in node["items"] if i["kind"] == "goal")
    assert goal["label"] == "Childcare" and goal["value"] > 0
    assert not any(i["key"] == "childcare_education" for i in node["items"])


@pytest.mark.parametrize(
    "q",
    [
        "can i pay the dentist",
        "set a budget of 600 for restaurants per month and tell me how im doing",
        "kann ich mir ein Darlehen leisten? ich brauch 5000 für die Zahnärztin",
        "can I afford to pay 20000 extra on the mortgage",
        "what did i spend on food last month",
        "cut my spending by 10% - where can I start?",
    ],
)
def test_other_questions_are_not_taken(q):
    assert planner.route(q) is None


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    from app import actions

    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()


def api(monkeypatch, persona="daniela"):
    net = BankNet(persona)
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    return TestClient(app), {"Authorization": f"Bearer tok-{persona}"}


def test_save_goal_is_confirmed_then_listed_with_progress(monkeypatch):
    c, h = api(monkeypatch)
    out = ask(monkeypatch, "I want to save 3000 for an emergency fund by summer, how much per month?")
    goal = {**goal_node(out)["save"], "monthly": 388, "plan": "Save CHF 388/month"}
    pa = c.post("/api/actions", json={"kind": "save_goal", "goal": goal}, headers=h).json()
    assert pa["kind"] == "save_goal" and pa["fields"]
    assert c.get("/api/goals", headers=h).json()["items"][0]["source"] != "saved"
    ok = c.post(f"/api/actions/{pa['id']}/confirm", json={"token": pa["token"]}, headers=h)
    assert ok.status_code == 200, ok.text
    items = c.get("/api/goals", headers=h).json()
    mine = [i for i in items["items"] if i["source"] == "saved"]
    assert len(mine) == 1 and mine[0]["status"] == "progress" and mine[0]["deadline"] == "2027-06-30"
    assert not [i for i in items["items"] if i["account"] == "Sparkonto Notgroschen" and i["source"] != "saved"]


def test_goal_statement_without_date_makes_a_goal(monkeypatch):
    for q in ("My goal: saving for a trip is CHF 300", "I want to save 300 for a trip"):
        out = ask(monkeypatch, q)
        assert out["receipt"]["tools"][0]["name"] == "recipe:savings_goal", q
        node = goal_node(out)
        assert node["target"] == 300.0 and node["name"] == "Trip" and node["date_missing"] is True
        assert all(c["ask"].startswith("Save CHF 300 for Trip in ") for c in out["follow_up"]["chips"])
        assert "Option" not in out["text"] and len(out["text"]) < 90


def test_goal_cut_options_only_from_everyday_spending(monkeypatch):
    out = ask(monkeypatch, "I want to save 1200 for a trip by next september", persona="lukas")
    node = goal_node(out)
    assert node["max_cut"] <= 0.3
    assert {i["key"] for i in node["items"]} <= {"groceries", "restaurants_going_out", "online_shopping", "subscriptions_media", "travel"}


def test_goal_widget_is_a_dashboard_proposal(monkeypatch):
    c, h = api(monkeypatch)
    pa = c.post("/api/actions", json={"kind": "goal_widget", "title": "Goal: Trip", "goal": {"name": "Trip", "target": 300, "by": "2027-05-31"}}, headers=h).json()
    assert pa["kind"] == "pin_widget" and "Goal: Trip" in pa["title"]


def test_save_goal_rejects_past_dates(monkeypatch):
    c, h = api(monkeypatch)
    r = c.post("/api/actions", json={"kind": "save_goal", "goal": {"name": "x", "target": 100, "by": "2020-01-01"}}, headers=h)
    assert r.status_code == 422


def test_save_plan_and_pin_recipe(monkeypatch):
    c, h = api(monkeypatch)
    plan = {"month": "next", "lines": [{"key": "food", "label": "Food", "amount": 900}, {"key": "rent", "label": "Rent", "amount": 1640}, {"key": "goal", "label": "Childcare", "amount": 448}]}
    pa = c.post("/api/actions", json={"kind": "save_plan", "plan": plan}, headers=h).json()
    assert pa["recipe_id"].startswith("R-budget_plan.")
    assert c.post(f"/api/actions/{pa['id']}/confirm", json={"token": pa["token"]}, headers=h).status_code == 200
    assert c.get("/api/goals", headers=h).json()["plan"]["recipe_id"] == pa["recipe_id"]
    run = c.post(f"/api/recipes/{pa['recipe_id']}/run", json={}, headers=h).json()
    assert any(f["value"] == 900.0 for f in run["figures"])


def test_action_plan_from_slider_values(monkeypatch):
    out = ask(monkeypatch, "Give me a concrete action plan", intent="plan_steps", context={"plan": '{"lines":[{"key":"groceries","label":"Food","amount":900},{"key":"goal","label":"Childcare","amount":448}]}'})
    assert out["receipt"]["tools"][0]["name"] == "recipe:plan_steps"
    rows = out["widget"]["spec"]["children"][1]["rows"]
    assert rows[0]["cells"][0] == "1"


def tips_on(monkeypatch, persona="daniela"):
    c, h = api(monkeypatch, persona)
    assert c.put("/api/profile/tips", json={"on": True}, headers=h).status_code == 200


EMERGENCY = "I want to save 3000 for an emergency fund by summer, how much per month?"


def test_product_card_only_under_a_saving_answer_with_tips_on(monkeypatch):
    tips_on(monkeypatch)
    out = ask(monkeypatch, EMERGENCY)
    card = out["product"]
    assert card["id"] == "emergency_fund" and "fictitious" in card["issuer"]
    assert card["figures"] and "[F1]" in card["text"] and "you should" not in card["text"].lower()
    assert "offer_card" not in out
    assert "product" not in ask(monkeypatch, "can i afford a new washing machine for 800.-")
    assert "product" not in ask(monkeypatch, "what bills are due")


def test_pension_question_shows_the_pillar_3a_card_with_her_number(monkeypatch):
    tips_on(monkeypatch, "jana")
    out = ask(monkeypatch, "how much did I pay into my pillar 3a this year", persona="jana")
    card = out["product"]
    assert card["id"] == "pillar3a" and card["figures"][0]["value"] == 3300.0
    assert "tax" not in card["text"].lower()


def test_not_interested_is_remembered(monkeypatch):
    tips_on(monkeypatch)
    c, h = api(monkeypatch)
    assert ask(monkeypatch, EMERGENCY)["product"]["id"] == "emergency_fund"
    assert c.post("/api/insights/product:emergency_fund/mute", headers=h).status_code == 200
    assert "product" not in ask(monkeypatch, EMERGENCY)


def test_off_by_default_asks_before_showing_a_card_on_saving_and_pension(monkeypatch):
    out = ask(monkeypatch, EMERGENCY)
    assert "product" not in out and "offer_card" in out
    fu = out["follow_up"]
    assert fu["id"] == "saving_tips_offer" and fu["text"] == "Want to see matching savings options from your bank?"
    assert [c["label"] for c in fu["chips"]] == ["Yes, show them", "No thanks"]
    assert out["offer_card"]["id"] == "emergency_fund" and "fictitious" in out["offer_card"]["issuer"]
    pension = ask(monkeypatch, "how much did I pay into my pillar 3a this year", persona="jana")
    assert pension["follow_up"]["id"] == "saving_tips_offer" and pension["offer_card"]["id"] == "pillar3a"
    assert "product" not in pension


def test_yes_turns_the_setting_on_and_the_card_follows(monkeypatch):
    c, h = api(monkeypatch)
    assert c.get("/api/profile", headers=h).json()["tips"] is False
    assert ask(monkeypatch, EMERGENCY)["follow_up"]["id"] == "saving_tips_offer"
    assert c.put("/api/profile/tips", json={"on": True}, headers=h).json()["tips"] is True
    out = ask(monkeypatch, EMERGENCY)
    assert out["product"]["id"] == "emergency_fund" and "offer_card" not in out
    assert out.get("follow_up", {}).get("id") != "saving_tips_offer"


def test_no_thanks_is_never_asked_again_and_can_be_reset(monkeypatch):
    c, h = api(monkeypatch)
    assert ask(monkeypatch, EMERGENCY)["follow_up"]["id"] == "saving_tips_offer"
    st = c.put("/api/profile/tips", json={"on": False}, headers=h).json()
    assert st["tips"] is False and st["tips_declined"] is True
    out = ask(monkeypatch, EMERGENCY)
    assert "offer_card" not in out and "product" not in out and out.get("follow_up", {}).get("id") != "saving_tips_offer"
    assert c.put("/api/profile/tips", json={"on": False, "declined": False}, headers=h).json()["tips_declined"] is False
    assert ask(monkeypatch, EMERGENCY)["follow_up"]["id"] == "saving_tips_offer"


def test_cost_cutting_debt_and_unrelated_questions_never_ask(monkeypatch):
    for q in (
        "help me make a plan to pay for childcare, where can i save",
        "Where can I save money each month?",
        "can i afford a new washing machine for 800.-",
        "what bills are due",
    ):
        out = ask(monkeypatch, q)
        assert "offer_card" not in out and out.get("follow_up", {}).get("id") != "saving_tips_offer", q


def test_no_second_question_row_when_another_chip_question_is_shown(monkeypatch):
    out = ask(monkeypatch, "I want to save 300 for a trip")
    assert out["follow_up"]["id"] != "saving_tips_offer" and "offer_card" not in out


def test_listing_on_request(monkeypatch):
    out = ask(monkeypatch, "what does my bank offer for saving?")
    ids = [p["id"] for p in out["products"]]
    assert "emergency_fund" in ids and "pillar3a" not in ids and "youth_savings" in ids
    assert "product" not in out and "fictitious" in out["text"]
    assert all("%" not in " ".join(p["facts"]) for p in out["products"])
    pension = ask(monkeypatch, "what does my bank offer for pension", persona="lukas")
    assert [p["id"] for p in pension["products"]] == ["pillar3a"]


def test_conversation_is_kept_until_cleared(monkeypatch):
    c, h = api(monkeypatch)
    msgs = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello", "reply": {"text": "Hello"}}, {"role": "system", "content": "x"}]
    assert c.put("/api/conversation", json={"messages": msgs}, headers=h).json()["kept"] == 2
    assert [m["content"] for m in c.get("/api/conversation", headers=h).json()["messages"]] == ["hi", "Hello"]
    c.delete("/api/conversation", headers=h)
    assert c.get("/api/conversation", headers=h).json()["messages"] == []


def test_goal_date_chip_answers_without_the_model(monkeypatch):
    out = ask(monkeypatch, "My goal: saving for a trip is CHF 300")
    chip = out["follow_up"]["chips"][1]
    assert chip["intent"] == "goal_date"
    again = ask(monkeypatch, chip["ask"], intent=chip["intent"])
    node = goal_node(again)
    assert node["date_missing"] is False and node["months"] == 6 and node["target"] == 300.0
