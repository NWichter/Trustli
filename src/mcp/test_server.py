"""MCP server tests: tool listing and tools against a mocked banking API.

Run from src/mcp: python -m pytest test_server.py
"""

import json

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

import server
from app import egress

BOOKINGS = [
    {
        "booking_id": "BK-1",
        "booking_date": "2026-10-03",
        "booking_text": "Miete Oktober",
        "counterparty_name": "Immo AG",
        "amount": -1500.0,
        "transaction_type": "standing_order",
        "account_id": "ACC-PRIV",
    },
    {
        "booking_id": "BK-2",
        "booking_date": "2026-11-03",
        "booking_text": "Miete November",
        "counterparty_name": "Immo AG",
        "amount": -1500.0,
        "transaction_type": "standing_order",
        "account_id": "ACC-PRIV",
    },
    {
        "booking_id": "BK-3",
        "booking_date": "2026-11-05",
        "booking_text": "Einkauf",
        "counterparty_name": "Migros",
        "amount": -80.5,
        "transaction_type": "debit_card",
        "account_id": "ACC-PRIV",
    },
]

CALLS: list[tuple[str, str, str]] = []


def fake_banking(path: str, params: dict, auth: str) -> dict:
    if path == "/accounts":
        return {
            "items": [
                {
                    "account_id": "ACC-PRIV",
                    "name": "Privat",
                    "type": "checking",
                    "current_balance": 1234.5,
                    "iban": "CH00 0000",
                }
            ]
        }
    if path == "/system/info":
        return {"today": "2026-11-27"}
    if path == "/bookings":
        q = (params.get("q") or "").lower()
        rows = [b for b in BOOKINGS if q in (b["booking_text"] + b["counterparty_name"]).lower()]
        return {"items": rows, "total": len(rows)}
    if path == "/cards":
        return {"items": []}
    if path == "/upcoming-payments":
        return {
            "items": [
                {
                    "due_date": "2026-12-01",
                    "payee_name": "Immo AG",
                    "amount_chf": 1500.0,
                    "type": "standing_order",
                }
            ]
        }
    return {}


@pytest.fixture(autouse=True)
def mock_banking(monkeypatch):
    CALLS.clear()

    async def fake_request(method, url, timeout=60, **kwargs):
        host = egress.check(url)
        auth = kwargs.get("headers", {}).get("Authorization", "")
        path = url.split("/api", 1)[1]
        CALLS.append((host, path, auth))
        if auth != "Bearer tok":
            return httpx.Response(401, json={"detail": "no"})
        return httpx.Response(
            200, content=json.dumps(fake_banking(path, kwargs.get("params", {}), auth))
        )

    monkeypatch.setattr(egress, "request", fake_request)
    monkeypatch.setenv("BANKING_API_BASE_URL", "http://banking-api:8000/api")


async def test_lists_tools():
    async with Client(server.mcp) as c:
        names = {t.name for t in await c.list_tools()}
    assert names == {
        "get_accounts",
        "get_bookings",
        "get_upcoming_payments",
        "compute_spending",
        "categorize_bookings",
        "classify_document",
    }


async def test_get_accounts():
    async with Client(server.mcp) as c:
        res = await c.call_tool("get_accounts", {"token": "tok"})
    assert res.data["accounts"][0]["balance_chf"] == 1234.5
    assert CALLS[0][0] == "banking-api:8000"


async def test_compute_spending_has_booking_ids():
    async with Client(server.mcp) as c:
        res = await c.call_tool(
            "compute_spending",
            {
                "token": "tok",
                "date_from": "2026-10-01",
                "date_to": "2026-11-30",
                "group_by": "month",
                "q": "Miete",
            },
        )
    assert res.data["total"] == 3000.0
    assert any(f["source_booking_ids"] == ["BK-1"] for f in res.data["figures"])


async def test_categorize_and_upcoming():
    async with Client(server.mcp) as c:
        cat = await c.call_tool("categorize_bookings", {"token": "tok"})
        up = await c.call_tool("get_upcoming_payments", {"token": "tok"})
    assert cat.data["total"] == 3
    assert cat.data["bookings"][0]["booking_id"] == "BK-1"
    assert up.data["total_chf"] == 1500.0


async def test_bad_token_and_missing_token_fail():
    async with Client(server.mcp) as c:
        with pytest.raises(ToolError):
            await c.call_tool("get_accounts", {"token": "wrong"})
        with pytest.raises(ToolError):
            await c.call_tool("get_accounts", {})


async def test_egress_only_banking_api():
    assert set(egress.allowed_hosts().values()) == {"banking-api"}
    with pytest.raises(egress.EgressBlocked):
        egress.check("https://example.com/x")


async def test_classify_document():
    async with Client(server.mcp) as c:
        res = await c.call_tool(
            "classify_document",
            {"text": "Lohnabrechnung Januar Bruttolohn 8000.00 Nettolohn 6500.00 AHV"},
        )
    assert res.data["classification"]["doc_type"] == "payslip"
