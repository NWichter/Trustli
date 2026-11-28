from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import actions, egress, insights, profile, proposals, tone
from app.main import app

from bankstub import BankNet


@pytest.fixture
def make_client(monkeypatch, tmp_path):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()
    proposals.LAST_WIDGET.clear()
    insights.clear_cache()
    tone.clear()

    def build(persona: str):
        monkeypatch.setattr(egress, "request", BankNet(persona))
        return TestClient(app), {"Authorization": f"Bearer tok-{persona}"}

    return build


def test_colour_is_stored_per_customer(make_client):
    c, h = make_client("daniela")
    assert c.get("/api/profile", headers=h).json()["color"] is None
    assert c.put("/api/profile/color", headers=h, json={"color": "plum"}).json()["color"] == "plum"
    assert c.get("/api/profile", headers=h).json()["color"] == "plum"
    assert c.put("/api/profile/color", headers=h, json={"color": "#ff0000"}).status_code == 422
    c2, h2 = make_client("lukas")
    assert c2.get("/api/profile", headers=h2).json()["color"] is None


def test_seen_markers(make_client):
    c, h = make_client("daniela")
    assert c.post("/api/profile/seen", headers=h, json={"key": "trust_hint"}).json()["seen"] == ["trust_hint"]
    assert c.post("/api/profile/seen", headers=h, json={"key": "other"}).status_code == 422


def test_trust_hint_flag_survives_and_reset_clears_it(make_client):
    c, h = make_client("daniela")
    assert "trust_hint" not in c.get("/api/profile", headers=h).json()["seen"]
    c.post("/api/profile/seen", headers=h, json={"key": "trust_hint"})
    c.post("/api/profile/seen", headers=h, json={"key": "intro"})
    assert "trust_hint" in c.get("/api/profile", headers=h).json()["seen"]
    out = c.delete("/api/profile", headers=h).json()
    assert "trust_hint" not in out["seen"]
    assert "trust_hint" not in c.get("/api/profile", headers=h).json()["seen"]
    assert "intro" in out["seen"]


def test_overview_needs_confirmation_and_can_be_turned_off(make_client):
    c, h = make_client("daniela")
    assert profile.is_overview_request("Please give me a short overview every time I come in")
    assert not profile.is_overview_request("What changed this month?")
    pa = c.post("/api/actions", headers=h, json={"kind": "set_overview"}).json()
    assert pa["kind"] == "set_overview"
    assert c.get("/api/profile", headers=h).json()["overview"] is False
    r = c.post(f"/api/actions/{pa['id']}/confirm", headers=h, json={"token": pa["token"]})
    assert r.status_code == 200, r.text
    assert c.get("/api/profile", headers=h).json()["overview"] is True
    assert c.post("/api/actions", headers=h, json={"kind": "set_overview"}).status_code == 409
    assert c.delete("/api/profile/overview", headers=h).json()["overview"] is False


def test_overview_request_in_chat_becomes_a_card(make_client):
    c, h = make_client("daniela")
    r = c.post("/api/agent", headers=h, json={"messages": [{"role": "user", "content": "Give me a short overview every time I come in"}]})
    assert r.json()["pending_action"]["kind"] == "set_overview"


def test_follow_up_fits_the_question_and_comes_once(make_client):
    c, h = make_client("daniela")
    out = {"configured": True, "guardrails": []}
    fu = profile.follow_up("cid", "How much did I spend on my trip to Rome?", out)
    assert fu and fu["id"] == "goal_saving" and fu["text"].startswith("Is this something you're saving for")
    assert [c["label"] for c in fu["chips"]] == ["Emergency fund", "A trip", "Something else"]
    assert profile.follow_up("cid", "And the hotel for the trip?", out) is None
    pay = profile.follow_up("cidp", "Check my month", out, 4600.0)
    assert pay and pay["id"] == "payday_alert" and pay["chips"][0]["watch"] == {"type": "balance_below", "amount": 450, "label": "Low balance"}
    assert profile.follow_up("cidq", "Check my month", out, 0.0) is None
    assert profile.follow_up("cid2", "What is my balance?", out) is None
    assert profile.follow_up("cid3", "Trip costs?", {**out, "pending_action": {"id": "x"}}) is None
    refused = {**out, "guardrails": [{"id": "off_topic_refused", "triggered": True}]}
    assert profile.follow_up("cid4", "Trip costs?", refused) is None


def test_tone_is_calm_for_a_tight_budget_only(make_client, monkeypatch):
    import asyncio

    from app.banking import Banking

    async def lvl(persona):
        net = BankNet(persona)
        monkeypatch.setattr(egress, "request", net)
        tone.clear()
        return await tone.level(Banking("tok-" + persona), "2026-11-27", "c-" + persona)

    assert asyncio.run(lvl("daniela")) == "calm"
    assert asyncio.run(lvl("lukas")) == ""
    assert "calm" in tone.hint("calm").lower()
    assert tone.hint("") == ""


def test_visuals_preference_in_profile():
    out = profile.clean_answers({"tone": ["visuals", "short"]})
    assert out["tone"] == ["visuals", "short"]
    assert "with charts" in profile.memory_entries(out)["tone"][0]
