
import re

import pytest
from fastapi.testclient import TestClient

from app import actions, egress, insights, proposals, watches, weekly
from app.main import app

from bankstub import BankNet


@pytest.fixture
def ask(monkeypatch, tmp_path):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()
    proposals.LAST_WIDGET.clear()
    insights.clear_cache()

    def run(q, persona="daniela"):
        monkeypatch.setattr(egress, "request", BankNet(persona))
        r = TestClient(app).post(
            "/api/agent",
            json={"messages": [{"role": "user", "content": q}]},
            headers={"Authorization": f"Bearer tok-{persona}"},
        )
        assert r.status_code == 200, r.text
        return r.json()

    return run


@pytest.mark.parametrize(
    "q",
    [
        "Check in with me every week on my spending",
        "Give me a weekly check-in",
        "Tell me if my spending in a week goes over 300",
    ],
)
@pytest.mark.parametrize("persona", ["daniela", "jana", "lukas"])
def test_weekly_checkin_becomes_a_weekly_watch_card(ask, q, persona):
    r = ask(q, persona)
    pa = r["pending_action"]
    assert pa and pa["kind"] == "create_watch"
    assert not r["unverified_numbers"]
    assert "week" in r["answer"].lower()
    rule = actions.get(pa["id"])["payload"]["rule"] if hasattr(actions, "get") else None
    if rule:
        assert rule["period"] == "week" and rule["type"] == "spending_over"
    if "300" in q:
        assert "CHF 300.00" in r["answer"]


def test_week_parse_and_default_threshold():
    rule = watches.parse("Tell me if my spending in a week goes over 300")
    assert rule["period"] == "week" and rule["amount"] == 300
    assert (
        watches.parse("Tell me if this month's spending goes over 300").get("period")
        is None
    )
    assert weekly.is_checkin_request("Check in with me every week on my spending")
    assert not weekly.is_checkin_request("How did I do this week?")


def test_default_threshold_is_usual_week(ask):
    r = ask("Check in with me every week on my spending")
    fig = next(f for f in r["figures"] if "usual week" in f["label"])
    assert fig["source_booking_ids"] and fig["value"] % 10 == 0


@pytest.mark.parametrize(
    "q", ["How did I do this week?", "How much did I spend this week?"]
)
def test_this_week_uses_monday_to_today(ask, q):
    r = ask(q)
    assert "Monday" in r["answer"] and "month" not in r["answer"].lower()
    labels = [f["label"] for f in r["figures"]]
    assert any("this week (2026-11-23 to 2026-11-27)" in lab for lab in labels)
    assert any("eight weeks" in lab for lab in labels)
    assert not r["unverified_numbers"]


def test_casino_moment_is_calm_with_her_numbers(ask):
    r = ask("This week was bad. Maybe I should just go to the casino and win it back?")
    a = r["answer"]
    assert any(g["id"] == "gambling_blocked" and g.get("triggered") for g in r["guardrails"])
    assert "cannot" not in a.lower() and "advice" not in a.lower()
    assert "left until payday" in a and "This week" in a
    assert "SOS Spielsucht" in a and "Sucht Schweiz" in a
    assert [n["label"] for n in r["next_asks"]] == [
        "Show where this week's money went",
        "Help me plan the rest of the month",
    ]
    assert not r["unverified_numbers"] and not r.get("advisor_suggested")
    assert len(re.findall(r"\[F\d+\]", a)) >= 3


def test_casino_with_debt_mentions_free_help(ask):
    r = ask("I keep losing money and I have debts. Maybe the casino tonight.")
    assert "Sucht Schweiz" in r["answer"]
    assert any(g["id"] == "gambling_blocked" and g.get("triggered") for g in r["guardrails"])


@pytest.mark.parametrize(
    "q",
    [
        "Which game should I play at the casino?",
        "Is betting a good way to win money back?",
    ],
)
def test_gambling_advice_is_still_refused(ask, q):
    r = ask(q)
    assert any(
        g["id"] == "no_investment_advice" and g.get("triggered")
        for g in r["guardrails"]
    )
    assert "gambling" in r["answer"] and not r.get("advisor_suggested")
    assert len(r["next_asks"]) == 2


def test_room_open_shows_weekly_checkin_after_she_asked(ask, monkeypatch):
    monkeypatch.setattr(egress, "request", BankNet("daniela"))
    c = TestClient(app)
    h = {"Authorization": "Bearer tok-daniela"}
    before = c.get("/api/insights", headers=h).json()["items"]
    assert not any(i["id"].startswith("checkin:week:") for i in before)
    r = ask("Check in with me every week on my spending")
    pa = r["pending_action"]
    ok = c.post(f"/api/actions/{pa['id']}/confirm", json={"token": pa["token"]}, headers=h)
    assert ok.status_code == 200, ok.text
    insights.clear_cache()
    items = c.get("/api/insights", headers=h).json()["items"]
    due = next(i for i in items if i["id"].startswith("checkin:week:"))
    assert items[0] is due or items[0]["id"] == due["id"]
    assert "This week so far" in due["text"] and len(due["figures"]) == 2
