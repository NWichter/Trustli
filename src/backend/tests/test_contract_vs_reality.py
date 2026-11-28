import re

import pytest
from fastapi.testclient import TestClient

from app import docstore, egress
from app.main import app

from bankstub import BankNet
from test_doc_recipes import demo_text, plain

POLICY = ("lukas", "P1_Lukas_Meier", "Versicherungspolice_2027_Mythen_Lukas_Meier.pdf")
RENT = ("jana", "P2_Jana_Widmer", "Mietvertrag_Wohnung_Moserstrasse22_Jana_Widmer.pdf")
RATES = ("daniela", "P3_Daniela_Ruegg", "Ratenvertrag_Waschmaschine_Daniela_Rueegg.pdf")
OFFER = (
    "marco",
    "P4_Marco_Baumann",
    "Verlaengerungsofferte_Festhypothek_0880-4471.02_Baumann.pdf",
)
FRAME = ("marco", "P4_Marco_Baumann", "Hypothekarvertrag_HY-8820-0414_Baumann.pdf")
PAYSLIP = ("lukas", "P1_Lukas_Meier", "Lohnabrechnung_2026-11_Lukas_Meier.pdf")


def compare(case, question, monkeypatch, tweak=None, mangle=None):
    persona, folder, name = case
    net = BankNet(persona)
    if tweak:
        tweak(net)
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    token = f"tok-{persona}"
    text = demo_text(folder, name)
    docstore.remember(
        token, "DOC-1", name, mangle(text) if mangle else text, "sha-" + name
    )
    r = TestClient(app).post(
        "/api/agent",
        json={
            "messages": [{"role": "user", "content": question}],
            "document_id": "DOC-1",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    return r.json()


def tables(r):
    return [n for n in r["widget"]["spec"]["children"] if n["type"] == "table"]


def rows(r, index=0):
    figs = {f["id"]: f for f in r["figures"]}
    return [
        [figs[c["fig"]]["value"] if isinstance(c, dict) else c for c in row["cells"]]
        for row in tables(r)[index]["rows"]
    ]


def test_policy_against_premium_payments(monkeypatch):
    r = compare(POLICY, "Compare my policy with my payments", monkeypatch)
    t = plain(r["answer"])
    assert r["widget"]["recipe_id"].startswith("R-contract_vs_reality.")
    assert r["unverified_numbers"] == []
    assert "22.50" in t and "489.90" in t and "467.40" in t and "270.00" in t
    assert "already carries the new amount" in t and "30.11.2026" in t
    table = rows(r)
    assert [row[1:] for row in table[:6]] == [[467.4, 467.4, 0.0]] * 6
    assert table[6][1:] == [489.9, 489.9, 0.0]
    assert (
        table[0][0] == "Jul 2026"
        and table[5][0] == "Dec 2026"
        and table[6][0] == "Jan 2027"
    )
    figs = {f["id"]: f for f in r["figures"]}
    first = [c["fig"] for c in tables(r)[0]["rows"][0]["cells"] if isinstance(c, dict)]
    assert (
        figs[first[0]]["source_document"] and "467.40" in figs[first[0]]["source_quote"]
    )
    assert (
        figs[first[1]]["source_booking_ids"] and tables(r)[0]["rows"][0]["booking_ids"]
    )
    assert r["advisor_suggested"] is False
    assert "recommend" not in t.lower().replace("not a recommendation", "")


def test_policy_scheduled_payment_with_old_amount(monkeypatch):
    def tweak(net):
        for row in net.bank.table("upcoming_payments"):
            if "Mythen" in row["payee_name"]:
                row["amount"] = 467.4

    r = compare(POLICY, "Does my policy match what I actually pay?", monkeypatch, tweak)
    t = plain(r["answer"])
    assert "still debits the old amount" in t and "22.50" in t
    assert rows(r)[6][1:] == [489.9, 467.4, -22.5]


def test_rental_contract_against_rent_payments(monkeypatch):
    r = compare(RENT, "Does my contract match what I actually pay?", monkeypatch)
    t = plain(r["answer"])
    assert r["unverified_numbers"] == [] and "1'390.00" in t and "239.00" in t
    table = rows(r)
    rent = [row for row in table if str(row[0]).startswith("Rent paid")]
    assert len(rent) == 6 and all(row[1:] == [1390.0, 1390.0, 0.0] for row in rent)
    assert rent[-1][0] == "Rent paid 28.10.2026"
    so = [row for row in table if str(row[0]).startswith("Standing order")]
    assert so and so[0][1:] == [1390.0, 1390.0, 0.0]
    dep = [row for row in table if str(row[0]).startswith("Deposit insurance")]
    assert [row[1:] for row in dep] == [[239.0, 239.0, 0.0]] * 2


def test_rent_differs_from_contract(monkeypatch):
    def tweak(net):
        for row in net.bank.table("bookings"):
            if row["booking_id"] == "BK-02168":
                row["amount"] = -1350.0

    r = compare(RENT, "Does my contract match what I actually pay?", monkeypatch, tweak)
    t = plain(r["answer"])
    assert (
        "differ from the contract" in t
        and "40.00" in t
        and r["unverified_numbers"] == []
    )
    assert rows(r)[5][1:] == [1390.0, 1350.0, -40.0]


def test_instalment_contract_against_paid_instalments(monkeypatch):
    r = compare(RATES, "Compare this contract with my payments", monkeypatch)
    t = plain(r["answer"])
    assert r["unverified_numbers"] == []
    assert "24 instalments of CHF 77.80" in t and "311.20" in t and "05.03.2027" in t
    table = rows(r)
    assert [row[1:] for row in table[:6]] == [[77.8, 77.8, 0.0]] * 6
    assert table[6][1:] == [1556.0, 1556.0, 0.0]
    assert "exactly on schedule" in t


def test_renewal_offer_against_booked_interest(monkeypatch):
    r = compare(OFFER, "Compare my offer with my payments", monkeypatch)
    t = plain(r["answer"])
    assert r["unverified_numbers"] == []
    assert r["advisor_suggested"] is True and "advisor" in r["advisor_reason"].lower()
    table = rows(r)
    assert table[0][1:] == [3325.0, 3325.0, 0.0]
    by = {row[0].split(" - ")[0]: row[1:] for row in table[1:]}
    assert by["SARON-Hypothek (Rahmen 3 Jahre)"] == [2800.0, 3325.0, -525.0]
    assert by["Festhypothek 2 Jahre"] == [3920.0, 3325.0, 595.0]
    assert by["Festhypothek 10 Jahre"] == [5670.0, 3325.0, 2345.0]
    assert len(table) == 7
    assert "not a recommendation" in t and "they agree with the offer" in t
    assert "15.12.2026" in t and "01.04.2027" in t
    assert not re.search(
        r"\b(cheapest|best|should choose|will rise|will fall)\b", t, re.I
    )


def test_framework_contract_against_loans(monkeypatch):
    r = compare(FRAME, "Does my contract match what I actually pay?", monkeypatch)
    assert r["unverified_numbers"] == [] and r["advisor_suggested"] is True
    amounts = {row[0]: row[1:] for row in rows(r)}
    assert amounts["0880-4471.03"] == [120000.0, 112500.0, -7500.0]
    assert amounts["0880-4471.01"] == [400000.0, 400000.0, 0.0]
    assert rows(r, 1)[0][1:] == [1.05, 1.05, 0.0]


def test_payslip_is_delegated_to_the_existing_match(monkeypatch):
    r = compare(PAYSLIP, "Does my contract match what I actually pay?", monkeypatch)
    assert plain(r["answer"]).startswith("Yes, they match")


def test_question_wording():
    from app import contract

    for q in [
        "Does my contract match what I actually pay?",
        "Compare my policy with my payments",
        "Compare with my payments",
        "Vergleiche die Police mit den Zahlungen",
    ]:
        assert contract.wants_comparison(q), q
    for q in [
        "Do I get money back for my gym membership?",
        "How much more will I pay per month next year?",
    ]:
        assert not contract.wants_comparison(q), q


def test_chip_is_suggested_for_comparable_documents():
    from app import docpipeline

    from test_docpipeline import doc

    assert (
        docpipeline.suggest(
            doc("Versicherungspolice_2027_Mythen_Lukas_Meier")
        ).questions[0]
        == "Compare with my payments"
    )
    assert (
        "Compare with my payments"
        not in docpipeline.suggest(doc("Lohnabrechnung_2026-11_Lukas_Meier")).questions
    )


@pytest.mark.parametrize("case", [POLICY, RENT, RATES, OFFER, FRAME])
def test_german_answer_has_no_unverified_numbers(case, monkeypatch):
    r = compare(
        case,
        "Vergleiche meine Unterlagen mit meinen Zahlungen, wie sieht das aus?",
        monkeypatch,
    )
    assert r["unverified_numbers"] == []
    assert "keine Empfehlung" in r["answer"]


def test_policy_when_the_letterhead_is_an_image(monkeypatch):
    def scanned(text):
        lines = text.splitlines()
        named = [
            i for i, line in enumerate(lines) if "Mythen Krankenversicherung AG" in line
        ]
        drop = set(named[:-1]) | {
            i
            for i, line in enumerate(lines)
            if line.strip() in ("Mythen", "Krankenversicherung AG")
        }
        kept = "\n".join(line for i, line in enumerate(lines) if i not in drop)
        return kept.replace("Freundliche Grüsse\n", "Freundliche Grüsse ")

    r = compare(
        POLICY, "Compare my policy with my payments", monkeypatch, mangle=scanned
    )
    assert r["unverified_numbers"] == []
    assert rows(r)[0][1:] == [467.4, 467.4, 0.0]
