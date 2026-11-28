from app.agent import text_tool_calls
from app.tools import fill_months


def test_text_tool_call_is_recovered():
    calls = text_tool_calls('{"compute": {"label": "x", "q": "Miete"}}')
    assert calls[0]["function"]["name"] == "compute"
    assert text_tool_calls("Hello there") == []
    assert text_tool_calls('{"foo": 1}') == []


def test_fill_months_adds_empty_months():
    out = fill_months([{"key": "2026-10", "value": 5.0, "count": 1, "booking_ids": ["BK-1"]}], "2026-09-01", "2026-11-27")
    assert [g["key"] for g in out] == ["2026-09", "2026-10", "2026-11"]
    assert out[0]["value"] == 0.0 and out[2]["count"] == 0


import pytest

from app import docstore
from app.ledger import Ledger
from app.tools import ToolRunner


class StubBank:
    def __init__(self, bookings, cards=(), card_tx=()):
        self.bookings, self.cards, self.card_tx = bookings, list(cards), list(card_tx)

    async def get(self, path, params=None):
        if path == "/accounts":
            return {"items": [{"account_id": "ACC-SAV", "iban": "CH00 0000 0000 0000 0001 1"}]}
        if path == "/cards":
            return {"items": self.cards}
        return {"items": []}

    async def all_pages(self, path, params=None, key="items"):
        if path == "/bookings":
            return self.bookings, {}
        return self.card_tx, {}


def bk(i, amount, typ="debit_card", text="Shop", iban=""):
    return {"booking_id": i, "booking_date": "2026-10-05", "booking_text": text, "amount": amount,
            "transaction_type": typ, "account_id": "ACC-PRIV", "counterparty_iban": iban}


@pytest.mark.asyncio
async def test_spending_excludes_own_transfers_and_nets_refunds():
    runner = ToolRunner("t", Ledger(), "2026-11-27")
    runner.bank = StubBank(
        [bk("BK-1", -100.0), bk("BK-2", 40.0, "incoming_transfer", "Refund Shop"), bk("BK-3", -1400.0, "standing_order", "Sparen", "CH0000000000000000011"),
         bk("BK-4", 4000.0, "salary", "Lohn")]
    )
    out = await runner.run("compute", {"label": "Shop", "spending": True, "q": "Shop", "from": "2026-10-01", "to": "2026-10-31"})
    assert out["total"] == 60.0


@pytest.mark.asyncio
async def test_card_purchases_only_for_matching_account():
    cards = [{"card_id": "CARD-VISA", "type": "credit", "linked_account": "ACC-PRIV"}]
    tx = [{"card_transaction_id": "CTX-1", "transaction_date": "2026-10-04", "merchant_name": "Digitec", "amount_chf": 50.0, "card_id": "CARD-VISA"}]
    runner = ToolRunner("t", Ledger(), "2026-11-27")
    runner.bank = StubBank([], cards, tx)
    assert (await runner.run("compute", {"label": "a", "spending": True, "account": "ACC-TAX", "from": "2026-10-01", "to": "2026-10-31"}))["total"] == 0.0
    assert (await runner.run("compute", {"label": "b", "spending": True, "account": "ACC-PRIV", "from": "2026-10-01", "to": "2026-10-31"}))["total"] == 50.0


@pytest.mark.asyncio
async def test_cite_document_needs_whole_amount_and_tool_errors_are_contained(monkeypatch):
    async def fake_get(token, doc_id):
        return {"filename": "x.pdf", "text": "Total: CHF 5000.00 bis 30.11."}

    monkeypatch.setattr(docstore, "get", fake_get)
    runner = ToolRunner("t", Ledger(), "2026-11-27")
    assert "error" in await runner.run("cite_document_figure", {"document_id": "D", "label": "x", "value": 500})
    assert "figure_id" in await runner.run("cite_document_figure", {"document_id": "D", "label": "x", "value": 5000})
    assert "error" in await runner.run("cite_document_figure", {"document_id": "D", "label": "x", "value": "oops"})


@pytest.mark.asyncio
async def test_unknown_tool_arguments_are_ignored():
    runner = ToolRunner("t", Ledger(), "2026-11-27")
    runner.bank = StubBank([bk("BK-1", -100.0)])
    out = await runner.run("compute", {"label": "x", "limit": 5, "foo": "bar", "from": "2026-10-01", "to": "2026-10-31"})
    assert "total" in out
