import re

import pytest
from fastapi.testclient import TestClient

from app import docstore, egress
from app.main import app

from bankstub import ROOT, BankNet


def demo_text(folder, name):
    from pypdf import PdfReader

    path = ROOT / "starter" / "resources" / "Demodaten" / "Dokumente" / folder / name
    return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)


def ask(persona, question, folder=None, name=None, monkeypatch=None):
    net = BankNet(persona)
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    token = f"tok-{persona}"
    body = {"messages": [{"role": "user", "content": question}]}
    if name:
        docstore.remember(token, "DOC-1", name, demo_text(folder, name), "sha-" + name)
        body["document_id"] = "DOC-1"
    r = TestClient(app).post(
        "/api/agent", json=body, headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 200, r.text
    return r.json()


def plain(text):
    return re.sub(r"\s*\[F\d+\]", "", text)


def test_reminder_amount_deadline_and_open_payment(monkeypatch):
    r = ask(
        "daniela",
        "How much do I have to pay for this reminder and by when? Did I already pay it?",
        "P3_Daniela_Ruegg",
        "Mahnung_Zahnarzt_Lina_Daniela_Rueegg.pdf",
        monkeypatch,
    )
    t = plain(r["answer"])
    assert (
        "CHF 440.00" in t
        and "30.11.2026" in t
        and "scheduled but not paid yet (due 30.11.2026)" in t
        and r["unverified_numbers"] == []
    )
    assert any(f["value"] == 440.0 and f["source_document"] for f in r["figures"])
    assert r["widget"]["spec"]["children"][0]["type"] == "doc_card"


def test_notice_period_to_end_of_march(monkeypatch):
    r = ask(
        "jana",
        "Can I cancel my flat at the end of March? What notice period applies?",
        "P2_Jana_Widmer",
        "Mietvertrag_Wohnung_Moserstrasse22_Jana_Widmer.pdf",
        monkeypatch,
    )
    t = plain(r["answer"])
    assert (
        "3 months" in t
        and "31.03.2027" in t
        and "31.12.2026" in t
        and r["unverified_numbers"] == []
    )


def test_policy_benefit_for_gym(monkeypatch):
    r = ask(
        "lukas",
        "Do I get money back for my gym membership?",
        "P1_Lukas_Meier",
        "Versicherungspolice_2027_Mythen_Lukas_Meier.pdf",
        monkeypatch,
    )
    t = plain(r["answer"])
    assert "50 %" in t and "CHF 250.00" in t and r["unverified_numbers"] == []


def test_rent_share_from_account(monkeypatch):
    r = ask(
        "jana",
        "How much of my salary goes to rent?",
        "P2_Jana_Widmer",
        "Mietvertrag_Wohnung_Moserstrasse22_Jana_Widmer.pdf",
        monkeypatch,
    )
    vals = {f["value"] for f in r["figures"]}
    assert 1390.0 in vals and any(abs(v - 24.31) < 0.05 for v in vals)
    assert r["unverified_numbers"] == []


def test_payslip_matches_account(monkeypatch):
    r = ask("lukas", "Does the salary on this payslip match what I received on my account?", "P1_Lukas_Meier", "Lohnabrechnung_2026-11_Lukas_Meier.pdf", monkeypatch)
    t = plain(r["answer"])
    assert t.startswith("Yes, they match") and "8'742.35" in t and r["unverified_numbers"] == []
    assert r["based_on"]["booking_ids"]


def test_interest_statement_matches_loan_transactions(monkeypatch):
    r = ask("marco", "Does the interest on the statement match the debits on my account?", "P4_Marco_Baumann", "Zinsausweis_Hypothek_2025_Baumann.pdf", monkeypatch)
    t = plain(r["answer"])
    assert "match" in t and "8'673.38" in t and r["unverified_numbers"] == []


def test_child_allowance_question_is_answered_from_the_payslip(monkeypatch):
    r = ask(
        "daniela",
        "Is the child allowance included in my salary?",
        "P3_Daniela_Ruegg",
        "Lohnabrechnung_2026-11_Daniela_Rueegg.pdf",
        monkeypatch,
    )
    t = plain(r["answer"])
    assert t.startswith("Yes, the child allowance of CHF 215.00 is included in the payout of CHF 3'002.12")
    assert r["unverified_numbers"] == []
    assert any(f["value"] == 215.0 and f["source_document"] for f in r["figures"])


def test_renewal_offer_without_reply_moves_to_saron(monkeypatch):
    r = ask(
        "marco",
        "What happens if I don't answer the offer by 15 December?",
        "P4_Marco_Baumann",
        "Verlaengerungsofferte_Festhypothek_0880-4471.02_Baumann.pdf",
        monkeypatch,
    )
    t = plain(r["answer"])
    assert "automatically" in t and "SARON" in t and "01.04.2027" in t
    assert r["unverified_numbers"] == []
    assert any(f.get("source_quote") and f["source_document"] for f in r["figures"])


def test_route_doc_offer_questions():
    from app import docrecipes

    for q in ("What happens if I don't reply?", "Was passiert, wenn ich nicht antworte?", "What is the deadline?"):
        assert docrecipes.route_doc(q, "renewal_offer") == ("doc_offer_default", {})
    assert docrecipes.route_doc("Does the offer match what I pay?", "renewal_offer") == ("contract_vs_reality", {})
