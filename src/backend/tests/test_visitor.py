
import os
import time

import pytest
from fastapi.testclient import TestClient

from app import actions, egress, planner, profile, proposals, recipes, visitor
from app.main import app

from bankstub import BankNet

AUTH = {"Authorization": "Bearer tok-lukas"}
A, B = "visitor-a-0000001", "visitor-b-0000002"


@pytest.fixture
def clients(monkeypatch, tmp_path):
    net = BankNet("lukas")
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("DEMO_LOGIN", "1")
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()
    proposals.LAST_WIDGET.clear()
    a = TestClient(app, headers={"X-Visitor-Id": A, **AUTH})
    b = TestClient(app, headers={"X-Visitor-Id": B, **AUTH})
    return a, b, net


def ask(c, text):
    return c.post(
        "/api/agent", json={"messages": [{"role": "user", "content": text}]}
    ).json()


def watch(c):
    pa = ask(c, "Tell me if my child support has not arrived by the 5th")[
        "pending_action"
    ]
    assert (
        c.post(
            f"/api/actions/{pa['id']}/confirm", json={"token": pa["token"]}
        ).status_code
        == 200
    )


def as_visitor(v, fn, *args):
    tok = visitor.set_current(v)
    try:
        return fn(*args)
    finally:
        visitor.reset(tok)


def test_profile_colour_onboarding_conversation_are_per_visitor(clients):
    a, b, _ = clients
    assert a.put("/api/profile/color", json={"color": "green"}).status_code == 200
    a.post("/api/profile/skip")
    a.put(
        "/api/conversation",
        json={"messages": [{"role": "user", "content": "hi from A"}]},
    )
    pa, pb = a.get("/api/profile").json(), b.get("/api/profile").json()
    assert pa["status"] == "skipped" and pb["status"] == "new"
    assert pa.get("color") == "green" and pb.get("color") != "green"
    assert a.get("/api/conversation").json()["messages"]
    assert b.get("/api/conversation").json()["messages"] == []


def test_alerts_goals_and_actions_are_per_visitor(clients):
    a, b, _ = clients
    watch(a)
    as_visitor(
        A, planner.store_goal, "CUST-001", {"name": "Japan trip", "target": 3000}
    )
    assert len(a.get("/api/watches/check").json()["items"]) == 1
    assert b.get("/api/watches/check").json()["items"] == []
    assert (
        a.get("/api/actions").json()["items"]
        and b.get("/api/actions").json()["items"] == []
    )
    assert as_visitor(B, planner.stored_goals, "CUST-001") == []
    assert as_visitor(A, planner.stored_goals, "CUST-001")


def test_reset_only_clears_the_caller(clients):
    a, b, net = clients
    watch(a)
    watch(b)
    a.put("/api/profile/color", json={"color": "green"})
    b.put("/api/profile/color", json={"color": "green"})
    b.post("/api/demo/start", json={"delay": 60})
    assert b.get("/api/demo").json()["on"] and not a.get("/api/demo").json()["on"]
    assert b.post("/api/demo/reset").status_code == 200
    assert b.get("/api/watches/check").json()["items"] == []
    assert b.get("/api/profile").json().get("color") != "green"
    assert len(a.get("/api/watches/check").json()["items"]) == 1
    assert a.get("/api/profile").json().get("color") == "green"
    assert net.resets == 1


def test_signed_alerts_url_carries_the_visitor(clients):
    a, b, _ = clients
    watch(a)
    url = as_visitor(A, recipes.alerts_url, "CUST-001")
    path = url[url.index("/api/") :]
    assert f"v={A}" in path
    r = b.get(path)
    assert r.status_code == 200 and "by day 5" in r.json()["spec"]["rows"][0]["alert"]
    forged = path.replace(A, B)
    assert b.get(forged).status_code == 404


def test_missing_or_bad_visitor_gets_a_fresh_one(monkeypatch, tmp_path):
    monkeypatch.setattr(egress, "request", BankNet("lukas"))
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    for bad in (None, "x", "a" * 200, "../../etc", "bad visitor id!"):
        c = TestClient(app)
        c.headers.pop("X-Visitor-Id", None)
        if bad:
            c.headers["X-Visitor-Id"] = bad
        r = c.get("/api/profile", headers=AUTH)
        made = r.headers["x-visitor-id"]
        assert (
            made != bad
            and visitor.clean(made) == made
            and "tr_visitor=" in r.headers["set-cookie"]
        )
        assert c.get("/api/profile", headers=AUTH).headers["x-visitor-id"] == made


def test_valid_ids_and_short_log_form():
    assert visitor.clean("3f2b8c1e-9d4a-4b7e-8f00-1234567890ab")
    assert visitor.clean("eval-20261128-1200")
    assert visitor.short("3f2b8c1e-9d4a") == "3f2b8c…"


def test_prune_drops_old_files_and_old_actions(tmp_path, monkeypatch):
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()
    (tmp_path / "profile").mkdir()
    old, new = tmp_path / "profile" / "old.json", tmp_path / "profile" / "new.json"
    old.write_text("{}")
    new.write_text("{}")
    past = time.time() - 49 * 3600
    os.utime(old, (past, past))
    actions.create("pin_widget", "C-1", {"x": 1}, "Watch")
    actions._records[next(iter(actions._records))]["created_at"] = (
        "2020-01-01T00:00:00+00:00"
    )
    assert actions.prune_old() == 2
    assert not old.exists() and new.exists() and actions._records == {}
