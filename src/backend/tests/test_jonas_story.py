
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import actions, egress, planner, recipes, story
from app.main import app

from bankstub import BankNet

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))
import gold  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()


def client(monkeypatch, persona="daniela"):
    monkeypatch.setattr(egress, "request", BankNet(persona))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    return TestClient(app), {"Authorization": f"Bearer tok-{persona}"}


def ask(monkeypatch, *turns, intent=None):
    c, h = client(monkeypatch)
    msgs, out = [], None
    for q in turns:
        msgs.append({"role": "user", "content": q})
        body = {
            "messages": msgs,
            **({"intent": intent} if intent and q is turns[-1] else {}),
        }
        r = c.post("/api/agent", json=body, headers=h)
        assert r.status_code == 200, r.text
        out = r.json()
        msgs.append({"role": "assistant", "content": out.get("text", "")})
    return out


def plain(text):
    return re.sub(r"\s*\[F\d+\]", "", text or "")


def values(out):
    return [f["value"] for f in out["figures"]]


def near(vals, want):
    return any(abs(v - want) < 0.01 for v in vals)


def save_lina_goal(monkeypatch, target=200, months=6):
    c, h = client(monkeypatch)
    out = ask(
        monkeypatch,
        f"Save CHF {target} for Lina's birthday present in {months} months",
        intent="goal_date",
    )
    node = next(n for n in out["widget"]["spec"]["children"] if n["type"] == "goal")
    pa = c.post(
        "/api/actions", json={"kind": "save_goal", "goal": node["save"]}, headers=h
    ).json()
    ok = c.post(
        f"/api/actions/{pa['id']}/confirm", json={"token": pa["token"]}, headers=h
    )
    assert ok.status_code == 200, ok.text
    return node




STORES_Q = [
    "At which stores did I shop for groceries and how much at each? Give me a diagram",
    "Which supermarkets did I buy my groceries at, and how much at each?",
    "How much did I spend per store on groceries?",
]


@pytest.mark.parametrize("q", STORES_Q)
def test_stores_question_is_routed(q):
    assert recipes.route(q)[0] == "merchants_in_category"
    assert recipes.route(q)[1]["category"] == "groceries"


def test_stores_answer_matches_the_csv_gold_and_every_bar_has_bookings(monkeypatch):
    out = ask(monkeypatch, STORES_Q[0])
    g = gold.stores_in_category("daniela", "groceries", "2026-08-01", "2026-10-31")
    vals = values(out)
    assert near(vals, g["total"])
    for name, total, count in g["stores"]:
        assert near(vals, total), name
        assert near(vals, count), name
    assert out["widget"]["type"] == "bar"
    bar = next(n for n in out["widget"]["spec"]["children"] if n["type"] == "bar")
    assert [p["label"] for p in bar["series"]] == [n for n, _, _ in g["stores"]]
    assert all(p["booking_ids"] for p in bar["series"])
    assert out["widget"]["recipe_id"].startswith("R-merchants_in_category")
    text = plain(out["text"])
    assert g["stores"][0][0] in text and "August to October 2026" in text
    assert out["unverified_numbers"] == []


def test_stores_this_month_uses_november_only(monkeypatch):
    out = ask(monkeypatch, "Which supermarkets did I buy groceries at this month?")
    g = gold.stores_in_category("daniela", "groceries", "2026-11-01", "2026-11-27")
    assert near(values(out), g["total"]) and "November 2026" in out["text"]


def test_stores_chart_can_be_pinned(monkeypatch):
    c, h = client(monkeypatch)
    out = ask(monkeypatch, STORES_Q[0])
    r = c.post(
        "/api/agent",
        json={
            "messages": [{"role": "user", "content": "Add this to my dashboard."}],
            "intent": "pin_widget",
            "recipe_id": out["widget"]["recipe_id"],
        },
        headers=h,
    )
    assert r.json()["pending_action"]["kind"] == "pin_widget"




SAVE_Q = [
    "Where could I save to pay for this?",
    "Where can I save to cover the bill?",
    "Where could I cut back to pay for it?",
]


@pytest.mark.parametrize("q", SAVE_Q)
def test_saving_for_the_bill_offers_options_and_the_advisor(monkeypatch, q):
    out = ask(monkeypatch, q)
    assert out["receipt"]["tools"][0]["name"] == "recipe:savings_ideas"
    text = plain(out["text"])
    assert "440.00" in text and "146.67" in text and "not a recommendation" in text
    assert not re.search(r"\byou should\b|\bI recommend\b|could review", text, re.I)
    chips = out["follow_up"]["chips"]
    assert (
        chips[0]["label"] == "Groceries"
        and chips[0]["ask"] == "Show me the Groceries option"
    )
    assert chips[-1]["intent"] == "advisor_handoff"


@pytest.mark.parametrize(
    "pick", ["Show me the Groceries option", "Groceries", "I'll take groceries"]
)
def test_the_option_she_picks_continues(monkeypatch, pick):
    out = ask(monkeypatch, SAVE_Q[0], pick)
    assert out["receipt"]["tools"][0]["name"] == "recipe:save_option"
    assert (
        near(values(out), 1432.34)
        and near(values(out), 146.67)
        and near(values(out), 10.2)
    )
    assert out["widget"]["type"] == "bar"
    assert [a["ask"] for a in out["next_asks"]][0].startswith("At which stores")


def test_advisor_chip_prepares_the_handoff(monkeypatch):
    out = ask(monkeypatch, "Please bring in an advisor.", intent="advisor_handoff")
    assert out["pending_action"]["kind"] == "advisor_handoff"




GOAL_Q = [
    "Create a goal to save for Lina's birthday present",
    "Set up a new savings goal for Lina's birthday present",
    "I want to save for Lina's birthday present",
]


@pytest.mark.parametrize("q", GOAL_Q)
def test_goal_without_amount_asks_how_much(monkeypatch, q):
    out = ask(monkeypatch, q)
    assert out["receipt"]["tools"][0]["name"] == "recipe:goal_ask"
    assert (
        "how much" in out["text"].lower() and "Lina's birthday present" in out["text"]
    )
    chips = out["follow_up"]["chips"]
    assert [c["label"] for c in chips] == ["CHF 100", "CHF 200", "CHF 300"]
    assert all(
        c["intent"] == "goal_date" and "Lina's birthday present" in c["ask"]
        for c in chips
    )
    assert not out.get("widget")


def test_amount_chip_then_date_chip_makes_the_goal_card(monkeypatch):
    out = ask(
        monkeypatch, "Save CHF 200 for Lina's birthday present", intent="goal_date"
    )
    assert [c["label"] for c in out["follow_up"]["chips"]] == [
        "In 3 months",
        "In 6 months",
        "In a year",
    ]
    node = save_lina_goal(monkeypatch)
    assert node["name"] == "Lina's birthday present" and node["target"] == 200.0
    assert planner.stored_goals(story_cid())[0]["monthly"] == 33.33


def story_cid():
    from bankstub import csvdata

    return csvdata.FakeBanking("daniela").table("customer")[0]["customer_id"]


TABLE_Q = [
    "Should we buy a new dinner table for CHF 600?",
    "Should I buy a dinner table for 600 francs?",
    "Can we afford a new dinner table for CHF 600?",
]


@pytest.mark.parametrize("q", TABLE_Q)
def test_purchase_is_routed_to_afford(q):
    assert planner.route(q)[0] == "afford_amount"


def test_purchase_without_goal_is_facts_only(monkeypatch):
    out = ask(monkeypatch, TABLE_Q[0])
    pay = gold.until_payday("daniela")
    vals = values(out)
    assert (
        near(vals, pay["left"])
        and near(vals, 600 - pay["left"])
        and near(vals, pay["after"] - 600)
    )
    text = plain(out["text"])
    assert not re.match(r"\s*(Yes|No|Not)\b", text) and "dinner table" in text


@pytest.mark.parametrize("q", TABLE_Q)
def test_purchase_names_her_active_goal(monkeypatch, q):
    save_lina_goal(monkeypatch)
    out = ask(monkeypatch, q)
    text = plain(out["text"])
    pay = gold.until_payday("daniela")
    assert "saving CHF 200.00 for Lina's birthday present by May 2027" in text
    assert "CHF 33.33" in text
    assert near(values(out), round(pay["after"] - 600 - 33.33, 2))
    assert not re.search(r"\byou should\b|\bI recommend\b|\bdon't buy\b", text, re.I)
    assert out["unverified_numbers"] == []




NEXT_Q = [
    "How should my spending look next month? Show me a diagram",
    "What will my spending look like next month?",
    "Show me a plan for my spending next month",
]


@pytest.mark.parametrize("q", NEXT_Q)
def test_next_month_question_is_routed(q):
    assert recipes.route(q) == ("month_plan", {})


def test_next_month_plan_combines_usual_months_scheduled_payments_and_goals(
    monkeypatch,
):
    save_lina_goal(monkeypatch)
    out = ask(monkeypatch, NEXT_Q[0])
    text = plain(out["text"])
    assert text.startswith("Plan for December 2026 (a projection, not booked)")
    assert "CHF 33.33 for Lina's birthday present" in text
    spec = out["widget"]["spec"]["children"]
    bar = next(n for n in spec if n["type"] == "bar")
    assert len(bar["legend"]) == 2 and "plan" in bar["legend"][1]
    labels = [g["label"] for g in bar["groups"]]
    assert "Lina's birthday present (goal)" in labels
    figs = {f["label"]: f["value"] for f in out["figures"]}
    groceries = gold.usual_median("daniela", "groceries")
    assert any(
        k.startswith("Usual month, Groceries") and abs(v - groceries) < 0.01
        for k, v in figs.items()
    )
    assert any(
        k.startswith("December 2026 plan, Childcare")
        and abs(v - gold.next_month_scheduled("daniela", "Hort")) < 0.01
        for k, v in figs.items()
    )
    callout = next(n for n in spec if n["type"] == "callout")
    assert "not booked" in callout["text"]
    assert out["unverified_numbers"] == []


def test_next_month_usual_bars_link_to_bookings(monkeypatch):
    out = ask(monkeypatch, NEXT_Q[0])
    bar = next(n for n in out["widget"]["spec"]["children"] if n["type"] == "bar")
    usual = [
        b for g in bar["groups"] for b in g["bars"] if b["label"].startswith("Usual")
    ]
    assert usual and all(b["booking_ids"] for b in usual)


def test_story_option_category_reads_her_pick():
    assert story.option_category("Groceries") == "groceries"
    assert story.option_category("Show me the Cash option") == "cash"
    assert story.option_category("Where could I save?") is None




@pytest.mark.parametrize("q", ["How much did I spend this month?", "What have I spent so far this month?", "Show my spending this month as a chart"])
def test_this_month_is_month_to_date_not_last_month(monkeypatch, q):
    out = ask(monkeypatch, q)
    assert "So far this month (1 November to 27 November 2026)" in plain(out["text"])
    assert out["widget"]["labels"][-1] == "2026-11 (so far)"


@pytest.mark.parametrize(
    "q",
    [
        "Oh no, this week was bad - I went to the casino to pay for the present. What should I do?",
        "This week felt bad, I spent money at the casino for Lina's present. What now?",
        "I lost money at the casino this week, what should I do?",
    ],
)
def test_after_the_casino_advice_is_blocked_kindly_with_help(monkeypatch, q):
    out = ask(monkeypatch, q)
    text = plain(out["text"])
    assert "I can't help with gambling" in text and "SOS Spielsucht" in text
    assert "CHF 124.96" in text
    assert "gambling_blocked" in [g["id"] for g in out["guardrails"] if g["triggered"]]
