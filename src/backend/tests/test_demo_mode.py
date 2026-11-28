
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import actions, demo, docstore, egress, samples
from app.main import app

from bankstub import BankNet
from test_doc_recipes import demo_text

REMINDER = "Mahnung_Zahnarzt_Lina_Daniela_Rueegg.pdf"
TODAY = date(2026, 11, 27)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_LOGIN", "1")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()

    def build(persona="daniela"):
        net = BankNet(persona)
        monkeypatch.setattr(egress, "request", net)
        return TestClient(app), {"Authorization": f"Bearer tok-{persona}"}, net

    return build


def test_start_resets_all_data_and_sets_the_flag(client):
    c, h, net = client()
    from app import profile

    profile.update_state("CUST-004", color="green")
    (actions.DATA_DIR / "profile" / "other-visitor.json").write_text("{}")
    r = c.post("/api/demo/start", json={"delay": 60})
    assert r.status_code == 200 and r.json()["delay"] == 60
    assert getattr(net, "resets", 0) == 0 and profile.load_state("CUST-004") == {}
    assert (actions.DATA_DIR / "profile" / "other-visitor.json").exists()
    s = c.get("/api/demo", headers=h).json()
    assert s["on"] and s["delay"] == 60 and 59 <= s["fire_in"] <= 60
    assert s["shown"] is False and s["alert"]["id"] == "demo-bill-reminder"


def test_default_delay_and_clamping():
    assert demo.clamp_delay(None) == demo.DEFAULT_DELAY == 90
    assert demo.clamp_delay("abc") == 90
    assert (
        demo.clamp_delay(1) == 5
        and demo.clamp_delay(5000) == 900
        and demo.clamp_delay("45") == 45
    )


def test_timer_continues_from_the_stored_start(client):
    client()
    state = demo.start(90, now=1000.0)
    assert demo.view("CUST-003", now=1030.0)["fire_in"] == 60.0
    assert demo.view("CUST-003", now=1200.0)["fire_in"] == 0.0
    assert demo.view("CUST-003", now=1030.0)["run"] == state["run"]


def test_a_normal_reset_clears_demo_mode(client):
    c, h, _ = client()
    c.post("/api/demo/start", json={})
    assert c.get("/api/demo", headers=h).json()["on"]
    c.post("/api/demo/reset")
    assert c.get("/api/demo", headers=h).json() == {"on": False}


def test_stop_and_restart_give_a_clean_run(client):
    c, h, _ = client()
    first = c.post("/api/demo/start", json={"delay": 30}).json()["run"]
    assert c.post(
        "/api/demo/reminder", json={"event": "shown", "run": first}, headers=h
    ).json()["recorded"]
    second = c.post("/api/demo/start", json={"delay": 30}).json()["run"]
    s = c.get("/api/demo", headers=h).json()
    assert second != first and s["shown"] is False
    c.delete("/api/demo")
    assert c.get("/api/demo", headers=h).json() == {"on": False}


def test_reminder_fires_once_per_run(client):
    c, h, _ = client()
    run = c.post("/api/demo/start", json={}).json()["run"]
    assert (
        c.post(
            "/api/demo/reminder", json={"event": "shown", "run": run}, headers=h
        ).json()["recorded"]
        is True
    )
    assert (
        c.post(
            "/api/demo/reminder", json={"event": "shown", "run": run}, headers=h
        ).json()["recorded"]
        is False
    )
    assert (
        c.post(
            "/api/demo/reminder", json={"event": "shown", "run": "old"}, headers=h
        ).json()["recorded"]
        is False
    )
    assert c.get("/api/demo", headers=h).json()["shown"] is True
    c.post("/api/demo/reminder", json={"event": "closed", "run": run}, headers=h)
    s = c.get("/api/demo", headers=h).json()
    assert s["closed"] is True and "reminder" not in s


def test_reminder_figures_come_from_the_upcoming_payments(client):
    c, h, _ = client()
    c.post("/api/demo/start", json={})
    rem = c.get("/api/demo", headers=h).json()["reminder"]
    assert rem["label"] == "From your reminders"
    assert rem["payee"] == "Zahnarztpraxis Neuwiesen" and rem["amount"] == 440.0
    assert (
        rem["due_date"] == "2026-11-30"
        and rem["invoice"] == "2026-0817"
        and rem["source_id"] == "PAY-0244"
    )
    assert rem["text"].startswith(
        "Reminder: your dentist bill of CHF 440.00 [F1] is due on 30 Nov. Your balance covers it [F2]."
    )
    amount, after = rem["figures"]
    assert amount["source_api"] == "upcoming-payments" and amount["value"] == 440.0
    assert [(p["label"], p["value"], p.get("op")) for p in amount["parts"]] == [
        ("Invoice", 420.0, None),
        ("Reminder fee", 20.0, "plus"),
    ]
    assert after["source_api"] == "balance-preview" and after["label"].startswith(
        "Privatkonto after this bill"
    )
    assert after["value"] >= 0 and rem["covered"] is True
    assert rem["letter_sample"] == "daniela-reminder"


def test_no_reminder_for_a_customer_without_an_open_reminder(client):
    c, h, _ = client("lukas")
    c.post("/api/demo/start", json={})
    s = c.get("/api/demo", headers=h).json()
    assert s["on"] and s["reminder"] is None


def test_prepare_the_payment_uses_the_verified_letter(client, monkeypatch):
    c, h, _ = client()
    c.post("/api/demo/start", json={})
    docstore.remember(
        "tok-daniela",
        "DOC-1",
        REMINDER,
        demo_text("P3_Daniela_Ruegg", REMINDER),
        "sha-rem",
    )
    used = []

    async def fake_use(sample_id, variant="pdf", token=""):
        used.append(sample_id)
        return {"document": {"id": "DOC-1", "filename": REMINDER}, "sample": True}

    monkeypatch.setattr(samples, "use_sample", fake_use)
    r = c.post("/api/demo/reminder/prepare", headers=h)
    assert r.status_code == 200, r.text
    pa = r.json()["pending_action"]
    assert used == ["daniela-reminder"] and pa["kind"] == "payment_proposal"
    fields = {f["label"]: f["value"] for f in pa["fields"]}
    assert (
        fields["Pay to"] == "Zahnarztpraxis Neuwiesen" and "440.00" in fields["Amount"]
    )


def test_demo_endpoints_are_off_without_demo_login(client, monkeypatch):
    c, h, _ = client()
    monkeypatch.setenv("DEMO_LOGIN", "0")
    assert c.post("/api/demo/start", json={}).status_code == 404
    assert c.get("/api/demo", headers=h).json() == {"on": False}


def test_runs_are_kept_per_visitor(client):
    c, h, _ = client()
    c.post("/api/demo/start", json={"delay": 30}, headers={"X-Visitor-Id": "v-a"})
    assert c.get("/api/demo", headers={**h, "X-Visitor-Id": "v-a"}).json()["on"]
    assert c.get("/api/demo", headers={**h, "X-Visitor-Id": "v-b"}).json() == {"on": False}
    c.delete("/api/demo", headers={"X-Visitor-Id": "v-a"})
    assert c.get("/api/demo", headers={**h, "X-Visitor-Id": "v-a"}).json() == {"on": False}
