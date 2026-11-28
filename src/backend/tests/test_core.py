import io
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import egress, ledger, settings, validator
from app.main import app

BOOKINGS = [
    {
        "booking_id": "BK-1",
        "booking_date": "2026-10-03",
        "booking_text": "Zalando",
        "amount": -80.0,
        "transaction_type": "debit_card",
        "account_id": "ACC-PRIV",
    },
    {
        "booking_id": "BK-2",
        "booking_date": "2026-10-15",
        "booking_text": "Zalando",
        "amount": -20.5,
        "transaction_type": "debit_card",
        "account_id": "ACC-PRIV",
    },
    {
        "booking_id": "BK-3",
        "booking_date": "2026-11-02",
        "booking_text": "Miete",
        "amount": -1500.0,
        "transaction_type": "standing_order",
        "account_id": "ACC-PRIV",
    },
    {
        "booking_id": "BK-4",
        "booking_date": "2026-11-25",
        "booking_text": "Lohn",
        "amount": 4200.0,
        "transaction_type": "salary",
        "account_id": "ACC-PRIV",
    },
    {
        "booking_id": "BK-5",
        "booking_date": "2026-11-26",
        "booking_text": "Sparen",
        "amount": -300.0,
        "transaction_type": "account_transfer",
        "account_id": "ACC-PRIV",
    },
]


def rows():
    return [ledger.normalize_booking(b) for b in BOOKINGS]


def test_compute_sum_and_group_by_month():
    sel = ledger.select(rows(), "debit", exclude_types=ledger.TRANSFER_TYPES)
    res = ledger.compute(sel, "sum", "month", "debit")
    assert res["total"] == 1600.5
    assert [g["key"] for g in res["groups"]] == ["2026-10", "2026-11"]
    assert res["groups"][0]["value"] == 100.5
    assert res["groups"][0]["booking_ids"] == ["BK-1", "BK-2"]
    assert res["booking_ids"] == ["BK-1", "BK-2", "BK-3"]


def test_compute_credit_count_avg():
    cr = ledger.select(rows(), "credit")
    assert ledger.compute(cr, "count")["total"] == 1
    assert (
        ledger.compute(ledger.select(rows(), "debit"), "avg", direction="debit")[
            "total"
        ]
        == 475.12
    )


def test_validator_requires_explicit_matching_reference():
    led = ledger.Ledger()
    fid = led.add_figure("Online shops", 100.5, booking_ids=["BK-1", "BK-2"])
    res = validator.validate(
        "You spent CHF 100.5 [F1] online, CHF 100.50 without marker, 3 months ago CHF 999.00 on 2026-10-03.",
        led.figures,
        ["last 3 months"],
    )
    assert "CHF 100.50 [F1]" in res["text"]
    assert res["unverified"] == ["CHF 999.00"]
    assert res["used"] == [fid]


def test_validator_no_blanket_exemptions_and_swiss_format():
    led = ledger.Ledger()
    led.add_figure("Rent", 1640.0)
    res = validator.validate("You made 7 payments, CHF5000.00 left, 5k saved. Rent CHF 1,640.0 [F1].", led.figures, [])
    assert res["unverified"] == ["7", "CHF5000.00", "5k"]
    assert "CHF 1'640.00 [F1]" in res["text"]
    wrong = validator.validate("Debt CHF 4200 [F1]", [{"id": "F1", "value": -4200.0, "unit": "CHF"}], [])
    assert wrong["unverified"] == []
    neg = validator.validate("Debt -4200 [F1]", [{"id": "F1", "value": 4200.0, "unit": "CHF"}], [])
    assert neg["unverified"] == ["-4200"]
    wrong_marker = validator.validate("Fee CHF 77.8 [F2] [F1]", [{"id": "F1", "value": 1640.0, "unit": "CHF"}, {"id": "F2", "value": 77.8, "unit": "CHF"}], [])
    assert wrong_marker["text"] == "Fee CHF 77.80 [F2]" and wrong_marker["unverified"] == []


def test_egress_allowlist_blocks_other_hosts(monkeypatch):
    monkeypatch.setenv("BANKING_API_BASE_URL", "http://banking-api:8000/api")
    egress.blocked.clear()
    with pytest.raises(egress.EgressBlocked):
        egress.check("https://api.openai.com/v1/chat/completions")
    assert egress.blocked["api.openai.com"] == 1
    assert egress.check("http://banking-api:8000/api/accounts") == "banking-api:8000"
    hosts = [h["host"] for h in egress.report()["allowed"]]
    assert "banking-api:8000" in hosts and "gateway.keera.ch" in hosts


class FakeNet:
    def __init__(self, llm_script=None):
        self.llm_script = list(llm_script or [])
        self.uploads = []

    async def __call__(self, method, url, timeout=60, **kw):
        egress.check(url)
        req = httpx.Request(method, url)

        def ok(data, status=200):
            return httpx.Response(status, json=data, request=req)

        path = url.split("/api", 1)[-1] if "banking-api" in url else url
        if "/auth/login" in url:
            return ok({"token": "tok-daniela", "customer_id": "CUST-003"})
        if url.endswith("/customer"):
            return ok(
                {
                    "customer_id": "CUST-003",
                    "first_name": "Daniela",
                    "last_name": "Rüegg",
                }
            )
        if url.endswith("/system/info"):
            return ok({"today": "2026-11-27"})
        if url.endswith("/documents") and method == "POST":
            self.uploads.append(kw["files"]["file"][0])
            return ok({"id": "DOC-1", "filename": kw["files"]["file"][0]}, 201)
        if url.endswith("/convert"):
            return ok(
                {"markdown": "Zahnarztpraxis\nBetrag: CHF 214.50\nFällig: 05.12.2026\n"}
            )
        if "/bookings" in url:
            ids = (kw.get("params") or {}).get("ids")
            q = (kw.get("params") or {}).get("q")
            items = [
                b
                for b in BOOKINGS
                if (not ids or b["booking_id"] in ids.split(","))
                and (not q or q in b["booking_text"])
            ]
            return ok(
                {"items": items, "total": len(items), "sum_credit": 0, "sum_debit": 0}
            )
        if url.endswith("/cards"):
            return ok({"items": []})
        if "chat/completions" in url:
            return ok({"choices": [{"message": self.llm_script.pop(0)}]})
        return (
            ok({"items": [], "total": 0})
            if "/documents" not in url
            else ok({"items": []})
        )


@pytest.fixture
def client(monkeypatch):
    net = FakeNet()
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    c = TestClient(app)
    c.net = net
    return c


def auth():
    return {"Authorization": "Bearer tok-daniela"}


def test_session_and_health(client, monkeypatch):
    assert client.get("/api/health").json() == {"status": "ok", "demo": False}
    assert client.post("/api/session", json={"username": "daniela"}).status_code == 403
    monkeypatch.setenv("DEMO_LOGIN", "1")
    r = client.post("/api/session", json={"username": "daniela"})
    assert (
        r.status_code == 200
        and r.json()["token"] == "tok-daniela"
        and r.json()["today"] == "2026-11-27"
    )
    assert client.post("/api/session", json={"username": "evil"}).status_code == 404
    assert len(client.get("/api/personas").json()) == 4


def test_upload_rotates_photo_runs_ocr_and_returns_fields(client):
    img = Image.new("RGB", (200, 100), "white")
    exif = img.getexif()
    exif[274] = 6
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    r = client.post(
        "/api/documents",
        headers=auth(),
        files={"file": ("IMG_0001.JPG", buf.getvalue(), "image/jpeg")},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["document"]["id"] == "DOC-1" and body["ocr"]["ok"]
    assert {"label": "Betrag", "value": "CHF 214.50"} in body["loose_fields"]
    assert body["doc_id"] == "DOC-1" and body["doc_type"] and isinstance(body["fields"], list) and body["duplicate_of"] is None
    sent = client.net.uploads[0]
    assert sent.endswith(".jpg")


def test_upload_limits_and_auth(client):
    big = b"0" * (settings.MAX_UPLOAD_BYTES + 1)
    assert (
        client.post(
            "/api/documents",
            headers=auth(),
            files={"file": ("a.pdf", big, "application/pdf")},
        ).status_code
        == 413
    )
    assert (
        client.post(
            "/api/documents", files={"file": ("a.pdf", b"x", "application/pdf")}
        ).status_code
        == 401
    )


def test_agent_without_key_is_clean_and_flags_guardrails(client):
    r = client.post(
        "/api/agent",
        headers=auth(),
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "Should I take out a small loan to pay all my bills?",
                }
            ]
        },
    )
    assert r.status_code == 200
    d = r.json()
    assert "cannot recommend or promote loans" in d["text"]
    plain = client.post("/api/agent", headers=auth(), json={"messages": [{"role": "user", "content": "How much at Zalando?"}]}).json()
    assert plain["configured"] is False and "Apertus not configured" in plain["text"]
    assert client.post("/api/chat", json={"messages": []}).status_code in (404, 405)
    trig = {g["id"] for g in d["guardrails"] if g["triggered"]}
    assert {"no_credit_promotion", "debt_counselling_hint"} <= trig


def test_agent_tool_loop_with_compute_and_validator(client, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test")
    call = {
        "id": "c1",
        "function": {
            "name": "compute",
            "arguments": json.dumps(
                {"label": "Zalando spend", "q": "Zalando", "direction": "debit", "from": "2026-10-01", "to": "2026-10-31"}
            ),
        },
    }
    plan_none = {"content": "", "tool_calls": [{"id": "p", "type": "function", "function": {"name": "no_recipe", "arguments": "{}"}}]}
    client.net.llm_script = [
        plan_none,
        {"content": "", "tool_calls": [call]},
        {"content": "You spent CHF 100.50 [F1] at Zalando, not CHF 77.00."},
    ]
    r = client.post(
        "/api/agent",
        headers=auth(),
        json={"messages": [{"role": "user", "content": "List my Zalando bookings"}]},
    )
    d = r.json()
    assert d["configured"] is True
    assert d["figures"][0]["value"] == 100.5 and d["figures"][0]["source_booking_ids"]
    assert d["unverified_numbers"] == ["CHF 77.00"]
    assert d["receipt"]["tools"][0]["name"] == "compute"
    assert "untraced_number_flagged" in {
        g["id"] for g in d["guardrails"] if g["triggered"]
    }


def test_bookings_proxy(client):
    r = client.get("/api/bookings?ids=BK-1,BK-2", headers=auth())
    assert r.json()["sum"] == -100.5
