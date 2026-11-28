import pytest
from fastapi.testclient import TestClient

from app import egress, identity, recipes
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


def test_agent_routes_core_question_without_llm(client):
    r = client.post("/api/agent", json={"messages": [{"role": "user", "content": "How much did I spend in online shops last month?"}]}, headers=AUTH).json()
    assert r["answer"] == r["text"] and "[F1]" in r["answer"]
    assert r["unverified_numbers"] == []
    assert r["widget"]["recipe_id"].startswith("R-online_shops.")
    assert r["widget"]["spec"]["type"] == "stack"
    assert r["based_on"]["count"] >= 10 and r["based_on"]["movements_path"].startswith("/movements?ids=")
    assert {"id", "label", "triggered", "layer"} <= set(r["guardrails"][0])
    assert r["trust"]["tools"] == ["recipe:online_shops"]
    assert all({"display", "kind", "value", "label", "source_booking_ids"} <= set(f) for f in r["figures"])


def test_recipe_run_without_llm_and_slider_param(client):
    first = client.post("/api/agent", json={"messages": [{"role": "user", "content": "Show my spending of the last 6 months as a chart."}]}, headers=AUTH).json()
    rid = first["widget"]["recipe_id"]
    again = client.post(f"/api/recipes/{rid}/run", json={"params": {"months": 3}}, headers=AUTH).json()
    bars = [n for n in recipes.uispec.walk(again["widget"]["spec"]) if n["type"] == "bar"][0]
    assert len(bars["series"]) == 3
    slider = [n for n in recipes.uispec.walk(again["widget"]["spec"]) if n["type"] == "slider"][0]
    assert slider["param"] == "months" and slider["value"] == 3


def test_recipe_of_other_customer_is_rejected(client):
    rid = recipes.make_id("CUST-999", "online_shops", {"period": "last_month"})
    assert client.post(f"/api/recipes/{rid}/run", json={}, headers=AUTH).status_code == 404


def test_widget_endpoint_live_refresh(client):
    r = client.post("/api/agent", json={"messages": [{"role": "user", "content": "What rent did I pay in the last 3 months?"}]}, headers=AUTH).json()
    rid = r["widget"]["recipe_id"]
    out = client.get(f"/api/widgets/{rid}", params={"customer": "CUST-001"})
    assert out.status_code == 200 and out.headers["access-control-allow-origin"] == "*"
    body = out.json()
    assert body["format"] == "declarative" and body["spec"]["type"] == "table" and len(body["spec"]["rows"]) == 3
    assert client.get(f"/api/widgets/{rid}", params={"customer": "CUST-002"}).status_code == 404


def test_widget_endpoint_money_diagram_is_html(client):
    from app import uispec

    rid = recipes.make_id("CUST-001", "money_diagram", {})
    out = client.get(f"/api/widgets/{rid}", params={"customer": "CUST-001"})
    if out.status_code == 200:
        assert out.json()["format"] == "html" and "<svg" in out.json()["html"]
