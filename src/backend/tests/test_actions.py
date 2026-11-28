import pytest
from fastapi.testclient import TestClient

from app import actions, egress, proposals
from app.main import app

from bankstub import ROOT, BankNet

AUTH = {"Authorization": "Bearer tok-lukas"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    net = BankNet("lukas")
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()
    proposals.LAST_WIDGET.clear()
    c = TestClient(app)
    c.net = net
    return c


def ask(client, text, **extra):
    return client.post(
        "/api/agent",
        json={"messages": [{"role": "user", "content": text}], **extra},
        headers=AUTH,
    ).json()


def demo_text(folder, name):
    from pypdf import PdfReader

    path = ROOT / "starter" / "resources" / "Demodaten" / "Dokumente" / folder / name
    return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)


def confirm(client, pa):
    return client.post(
        f"/api/actions/{pa['id']}/confirm", json={"token": pa["token"]}, headers=AUTH
    )


def test_pin_widget_with_token_and_mock_api_write(client):
    first = ask(client, "How much did I spend in online shops last month?")
    rid = first["widget"]["recipe_id"]
    r = ask(client, "Add to dashboard", intent="pin_widget", recipe_id=rid)
    pa = r["pending_action"]
    assert (
        pa["kind"] == "pin_widget"
        and pa["token"]
        and pa["expires_at"]
        and pa["reversible"] is True
    )
    assert "Home" in pa["title"] and any(f["label"] == "Based on" for f in pa["fields"])
    assert any(
        g["id"] == "action_confirmation_required"
        and g["layer"] == "human_in_the_loop"
        and g["triggered"]
        for g in r["guardrails"]
    )
    assert client.net.created_widgets == []
    bad = client.post(
        f"/api/actions/{pa['id']}/confirm", json={"token": "x" * 40}, headers=AUTH
    )
    assert bad.status_code == 403 and client.net.created_widgets == []
    ok = confirm(client, pa).json()
    assert (
        ok["status"] == "confirmed"
        and ok["open_path"] == "/dashboard/DASH-01"
        and ok["result"]["widget_id"] == "W-0001"
    )
    w = client.net.created_widgets[0]
    assert (
        w["type"] == "custom"
        and w["custom"]["format"] == "declarative"
        and w["custom"]["created_by"] == "Team Latent"
    )
    assert (
        w["custom"]["refresh"]["mode"] == "endpoint"
        and rid in w["custom"]["refresh"]["url"]
        and "customer=CUST-001" in w["custom"]["refresh"]["url"]
    )
    assert w["custom"]["source"]["booking_ids"] and w["custom"]["prompt"]
    assert confirm(client, pa).status_code == 409
    log = client.get("/api/actions", headers=AUTH).json()["items"]
    assert log[0]["status"] == "confirmed" and log[0]["confirmed_at"]


def test_pin_without_recipe_uses_last_widget(client):
    ask(client, "Show me my payments due in the next 30 days as a widget.")
    r = ask(client, "Add to dashboard", intent="pin_widget")
    assert r["pending_action"]["kind"] == "pin_widget"
    assert confirm(client, r["pending_action"]).status_code == 200


def test_token_is_bound_to_payload_customer_and_expiry(client):
    pa = actions.create(
        "save_rule", "CUST-001", {"pattern": "x", "category": "taxes"}, "t"
    )
    assert confirm(client, pa).status_code == 200
    pb = actions.create(
        "save_rule", "CUST-001", {"pattern": "y", "category": "taxes"}, "t"
    )
    actions._records[pb["id"]]["payload"]["pattern"] = "tampered"
    assert confirm(client, pb).status_code == 403
    pc = actions.create(
        "save_rule", "CUST-002", {"pattern": "z", "category": "taxes"}, "t"
    )
    assert confirm(client, pc).status_code == 404
    pd = actions.create(
        "save_rule", "CUST-001", {"pattern": "w", "category": "taxes"}, "t"
    )
    actions._records[pd["id"]]["expires_at"] = "2020-01-01T00:00:00+00:00"
    assert confirm(client, pd).status_code == 409
    assert actions._records[pd["id"]]["status"] == "expired"


def test_cancel(client):
    pa = actions.create("create_dashboard", "CUST-001", {"name": "Trip"}, "t")
    assert (
        client.post(f"/api/actions/{pa['id']}/cancel", headers=AUTH).json()["status"]
        == "cancelled"
    )
    assert confirm(client, pa).status_code == 409


def test_payment_proposal_only_opens_prefilled_form(client):
    from app import docstore

    docstore.remember(
        "tok-lukas",
        "DOC-9",
        "Mahnung.pdf",
        demo_text("P3_Daniela_Ruegg", "Mahnung_Zahnarzt_Lina_Daniela_Rueegg.pdf"),
        "h",
    )
    r = client.post(
        "/api/actions",
        json={"kind": "payment_proposal", "document_id": "DOC-9"},
        headers=AUTH,
    )
    assert r.status_code == 200, r.text
    pa = r.json()
    assert pa["kind"] == "payment_proposal" and "nothing is executed" in pa["note"]
    assert any(
        f["label"] == "Amount" and "440.00" in f["value"] and f["source"]["document"]
        for f in pa["fields"]
    )
    out = confirm(client, pa).json()
    assert (
        out["open_path"].startswith("/payments/new?")
        and "amount=440.00" in out["open_path"]
        and "iban=CH" in out["open_path"]
    )
    assert out["result"]["executed"] is False
    assert not [c for c in client.net.calls if c[0] == "POST" and "/payments" in c[1]]


def test_payment_proposal_rejects_documents_without_payment_fields(client):
    from app import docstore

    docstore.remember(
        "tok-lukas",
        "DOC-8",
        "Lohn.pdf",
        demo_text("P1_Lukas_Meier", "Lohnabrechnung_2026-11_Lukas_Meier.pdf"),
        "h2",
    )
    r = client.post(
        "/api/actions",
        json={"kind": "payment_proposal", "document_id": "DOC-8"},
        headers=AUTH,
    )
    assert r.status_code == 422


def test_advisor_handoff_uses_profile_and_sends_nothing(client):
    r = ask(client, "Bring in an advisor", intent="advisor_handoff")
    pa = r["pending_action"]
    assert pa["kind"] == "advisor_handoff" and any(
        "Nadine Frei" in f["value"] for f in pa["fields"]
    )
    out = confirm(client, pa).json()
    assert out["result"]["sent"] is False and out["result"]["mock"] is True


def test_watch_from_plain_language_and_check(client):
    r = ask(client, "Tell me if my child support has not arrived by the 5th.")
    pa = r["pending_action"]
    assert pa["kind"] == "create_watch" and "day 5" in pa["after"]
    assert client.get("/api/watches/check", headers=AUTH).json()["items"] == []
    confirm(client, pa)
    check = client.get("/api/watches/check", headers=AUTH).json()
    assert len(check["items"]) == 1 and check["items"][0]["status"] in (
        "ok",
        "triggered",
    )
    assert check["items"][0]["rule"]["type"] == "expected_credit"
    listing = client.get(
        "/api/actions", params={"kind": "create_watch"}, headers=AUTH
    ).json()["items"]
    assert listing[0]["status"] == "confirmed"


def test_watch_rules_are_deterministic():
    from app import watches

    assert (
        watches.parse("Let me know when my balance falls below CHF 1'000")["amount"]
        == 1000.0
    )
    assert watches.parse("tell me about payments over 500")["type"] == "payment_over"
    assert watches.parse("How are you?") is None
    with pytest.raises(ValueError):
        watches.validate({"type": "run_code"})


def test_save_rule_and_dashboard_kinds(client):
    pa = client.post(
        "/api/actions",
        json={
            "kind": "save_rule",
            "pattern": "Fitnesspark",
            "category": "subscriptions_media",
        },
        headers=AUTH,
    ).json()
    assert confirm(client, pa).json()["status"] == "confirmed"
    pd = client.post(
        "/api/actions", json={"kind": "create_dashboard", "name": "Trip"}, headers=AUTH
    ).json()
    assert confirm(client, pd).json()["open_path"] == "/dashboard/DASH-02"
    assert (
        client.post("/api/actions", json={"kind": "bogus"}, headers=AUTH).status_code
        == 422
    )


def test_watch_card_is_readable_and_duplicates_are_refused(client):
    sentence = "Tell me if my child support has not arrived by the 5th"
    pa = ask(client, sentence)["pending_action"]
    assert pa["kind"] == "create_watch"
    rule = next(f["value"] for f in pa["fields"] if f["label"] == "Rule")
    assert "|" not in rule and "child support" in rule.lower()
    assert confirm(client, pa).status_code == 200
    again = ask(client, sentence)
    assert again["pending_action"] is None and "already have this alert" in again["text"]


def test_dashboard_update_rename_remove_standard_widget_and_prepared_wording(client):
    client.net.dashboards[0]["widgets"] = [
        {"id": "W-1", "type": "pending_payments", "position": {"col": 0, "row": 0, "width": 1, "height": 1}},
        {"id": "W-2", "type": "account_balances", "title": "Balances", "position": {"col": 1, "row": 0, "width": 1, "height": 1}},
    ]
    import asyncio
    import json as _json
    from app import proposals
    from app.banking import Banking

    from app import identity

    cid = asyncio.run(identity.customer_id("tok-lukas"))
    pa = asyncio.run(proposals.dashboard_change(Banking("tok-lukas"), cid, None, "My money", "pending payments", None, None))
    assert pa["kind"] == "update_dashboard"
    labels = {f["label"]: f["value"] for f in pa["fields"]}
    assert labels["New name"] == "My money" and labels["Remove widget"] == "pending payments"
    assert "only after you confirm" in pa["after"]
    out = confirm(client, pa)
    assert out.status_code == 200
    body = client.net.patches[-1]
    assert body["name"] == "My money" and [w["id"] for w in body["widgets"]] == ["W-2"]


def test_dashboard_update_unknown_widget_lists_what_exists(client):
    import asyncio
    from app import proposals
    from app.actions import ActionError
    from app.banking import Banking

    client.net.dashboards[0]["widgets"] = [{"id": "W-2", "type": "account_balances", "position": {}}]
    with pytest.raises(ActionError) as exc:
        asyncio.run(proposals.dashboard_change(Banking("tok-lukas"), "CUST", None, None, "dentist", None, None))
    assert "account balances" in exc.value.detail


def _watch_confirmed(client):
    pa = ask(client, "Tell me if my child support has not arrived by the 5th")["pending_action"]
    assert confirm(client, pa).status_code == 200


def test_alerts_widget_endpoint_empty_and_triggered(client):
    from app import recipes
    from conftest import TEST_VISITOR as visitor_id

    cid = client.get("/api/watches/check", headers=AUTH).json() and "CUST-001"
    url = "/api/widgets/alerts"
    assert client.get(url, params={"customer": cid, "t": "bad"}).status_code == 404
    vid = visitor_id
    t = recipes.alerts_sig(cid, vid)
    assert client.get(url, params={"customer": cid, "v": "someone-else", "t": t}).status_code == 404
    r = client.get(url, params={"customer": cid, "v": vid, "t": t})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"
    spec = r.json()["spec"]
    assert spec["type"] == "table" and "No alerts set" in spec["rows"][0]["alert"]
    _watch_confirmed(client)
    client.get("/api/watches/check", headers=AUTH)
    spec = client.get(url, params={"customer": cid, "v": vid, "t": t}).json()["spec"]
    assert [c["key"] for c in spec["columns"]] == ["status", "alert", "when"]
    assert len(spec["rows"]) == 1 and spec["rows"][0]["status"] in ("Triggered", "OK")
    assert "by day 5" in spec["rows"][0]["alert"]


def test_alerts_widget_sorts_triggered_first():
    from datetime import date
    from app import watches

    rule = {"type": "expected_credit", "q": "Lohn", "by_day": 5, "label": "salary"}
    res = [
        {"status": "ok", "rule": rule, "message": "Arrived on 2026-11-03: CHF 1", "booking_ids": ["BK-1"]},
        {"status": "triggered", "rule": {**rule, "label": "child support"}, "message": "x", "booking_ids": []},
    ]
    rows = watches.alerts_custom(res, date(2026, 11, 27))["spec"]["rows"]
    assert [r["status"] for r in rows] == ["Triggered", "OK"]
    assert rows[1]["_booking_ids"] == ["BK-1"] and rows[1]["when"] == "arrived 2026-11-03"
    assert rows[0]["when"].startswith("overdue since")
    twice = watches.alerts_custom([res[1], res[1]], date(2026, 11, 27))["spec"]["rows"]
    assert len(twice) == 1


def test_pin_alerts_widget_via_chat_and_no_duplicate(client):
    pa = ask(client, "Show my alerts on my dashboard")["pending_action"]
    assert pa["kind"] == "pin_alerts_widget" and "alerts on the dashboard" in pa["title"]
    out = confirm(client, pa).json()
    assert out["status"] == "confirmed"
    w = client.net.created_widgets[-1]
    assert w["title"] == "TrustRoom · Alerts" and w["custom"]["created_by"] == "Team Latent"
    assert w["custom"]["prompt"] and w["custom"]["refresh"]["mode"] == "endpoint"
    assert "/api/widgets/alerts?customer=" in w["custom"]["refresh"]["url"] and "&t=" in w["custom"]["refresh"]["url"]
    client.net.dashboards[0]["widgets"] = [w]
    again = ask(client, "Show my alerts on my dashboard")
    assert again["pending_action"] is None and "already shown" in again["text"]
    r = client.post("/api/actions", json={"kind": "pin_alerts_widget"}, headers=AUTH)
    assert r.status_code == 409


def test_demo_reset_is_hidden_without_demo_mode(client, monkeypatch):
    monkeypatch.delenv("DEMO_LOGIN", raising=False)
    assert client.post("/api/demo/reset").status_code == 404


def test_demo_reset_clears_trustroom_data_and_resets_bank(client, monkeypatch, tmp_path):
    from app import docstore, identity

    monkeypatch.setenv("DEMO_LOGIN", "1")
    from app import visitor

    for _ in range(2):
        actions.create("pin_widget", "C-1", {"x": 1}, "Watch")
    other = visitor.set_current("other-visitor-0002")
    keep = actions.create("pin_widget", "C-1", {"x": 2}, "Watch")
    proposals.LAST_WIDGET[visitor.scope("C-1")] = {"x": 2}
    visitor.reset(other)
    docstore.remember("tok", "DOC-1", "a.pdf", "text", "abc")
    identity._tokens["C-1"] = "tok"
    proposals.LAST_WIDGET[visitor.scope("C-1")] = {"x": 1}
    assert client.get("/api/health").json() == {"status": "ok", "demo": True}
    r = client.post("/api/demo/reset")
    assert r.status_code == 200 and r.json() == {"status": "ok", "cleared": 2}
    assert actions.listing("C-1") == []
    assert docstore.known_hash("tok", "abc") is None and not identity._tokens
    assert list(proposals.LAST_WIDGET) == ["C-1|other-visitor-0002"]
    other = visitor.set_current("other-visitor-0002")
    assert [a["id"] for a in actions.listing("C-1")] == [keep["id"]]
    visitor.reset(other)
    assert client.net.resets == 1


def test_advisor_handoff_retries_one_bank_failure(client, monkeypatch):
    import httpx

    real = client.net

    state = {"n": 0}

    async def flaky(method, url, **kw):
        if url.endswith("/customer") and state["n"] == 0:
            state["n"] += 1
            return httpx.Response(503, request=httpx.Request(method, url))
        return await real(method, url, **kw)

    from app import egress, identity

    identity.clear()
    monkeypatch.setattr(egress, "request", flaky)
    r = ask(client, "Bring in an advisor", intent="advisor_handoff")
    assert r["pending_action"]["kind"] == "advisor_handoff" and state["n"] == 1
