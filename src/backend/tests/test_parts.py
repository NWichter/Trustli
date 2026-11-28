
from fastapi.testclient import TestClient

from app import egress
from app.main import app

from bankstub import BankNet


def test_left_until_payday_has_parts_that_add_up(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(egress, "request", BankNet("daniela"))
    r = (
        TestClient(app)
        .post(
            "/api/agent",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Will my money last this month, until payday?",
                    }
                ]
            },
            headers={"Authorization": "Bearer tok-daniela"},
        )
        .json()
    )
    left = next(f for f in r["figures"] if f["label"].startswith("Left until payday"))
    parts = left["parts"]
    assert (
        parts[0]["label"].startswith("Balance today")
        and parts[0]["source"] == "accounts"
    )
    assert len(parts) > 2 and all(p["value"] < 0 for p in parts[1:])
    assert abs(sum(p["value"] for p in parts) - left["value"]) < 0.01
