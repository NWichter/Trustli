import pytest
from fastapi.testclient import TestClient

from app import egress
from app.main import app

from bankstub import BankNet

AUTH = {"Authorization": "Bearer tok-lukas"}


@pytest.fixture
def client(monkeypatch):
    net = BankNet("lukas")
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    c = TestClient(app)
    c.net = net
    return c


def _widget_id(client, text):
    r = client.post("/api/agent", json={"messages": [{"role": "user", "content": text}]}, headers=AUTH).json()
    return r["widget"]["recipe_id"]


def test_explain_monthly_spending(client):
    rid = _widget_id(client, "Show me my monthly spending over the last 6 months as a chart")
    out = client.get(f"/api/widgets/{rid}/explain", headers=AUTH)
    assert out.status_code == 200
    body = out.json()
    assert body["kind"] == "recipe"
    assert body["planned"]["call"] == "run_recipe(spending_by_month, months=6)"
    assert body["data"]["bookings"] > 0 and body["data"]["period"]["text"]
    assert body["data"]["accounts"]
    assert "without transfers" in body["rule"]
    assert body["model"]["name"] == "Apertus 8B"
    assert len(body["guardrails"]) >= 5 and "without the model" in body["refresh"]


def test_explain_needs_token_and_own_customer(client):
    rid = _widget_id(client, "Show me my monthly spending over the last 6 months as a chart")
    assert client.get(f"/api/widgets/{rid}/explain").status_code == 401
    assert client.get("/api/widgets/R-spending_by_month.e30.000000000000/explain", headers=AUTH).status_code == 404
    assert client.get("/api/widgets/nonsense/explain", headers=AUTH).status_code == 404


def test_explain_alerts_widget(client):
    body = client.get("/api/widgets/alerts/explain", headers=AUTH).json()
    assert body["kind"] == "alerts" and "rules" in body["data"] and body["rule"]


def test_footnote_names_booking_count(client):
    rid = _widget_id(client, "Show me my monthly spending over the last 6 months as a chart")
    out = client.get(f"/api/widgets/{rid}", params={"customer": "CUST-001"}).json()
    assert "Built by TrustRoom from " in (out["html"] if out["format"] == "html" else out["spec"]["footnote"])
    assert "How it's built" in (out["html"] if out["format"] == "html" else out["spec"]["footnote"])


def test_pinned_widget_keeps_original_question(client):
    q = "Show me my monthly spending over the last 6 months as a chart"
    rid = _widget_id(client, q)
    r = client.post(
        "/api/agent",
        json={"messages": [{"role": "user", "content": "Add this to my dashboard."}], "intent": "pin_widget", "recipe_id": rid},
        headers=AUTH,
    ).json()
    pa = r["pending_action"]
    out = client.post(f"/api/actions/{pa['id']}/confirm", json={"token": pa["token"]}, headers=AUTH)
    assert out.status_code == 200
    assert client.net.created_widgets[-1]["custom"]["prompt"] == q
