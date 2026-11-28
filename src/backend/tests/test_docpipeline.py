import logging
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "eval"))

import csvdata  # noqa: E402
from app import docpipeline as dp  # noqa: E402

pypdf = pytest.importorskip("pypdf")
logging.getLogger("pypdf").setLevel(logging.ERROR)

DOCS = sorted(csvdata.DOC_DIR.glob("*/*.pdf"))
pytestmark = pytest.mark.skipif(not DOCS, reason="demo documents not present")

EXPECTED_TYPE = {
    "Lohnabrechnung_2026-11_Lukas_Meier": "payslip",
    "Reiseofferte_Japan_2027_Fernweh_Atelier": "travel_offer",
    "Versicherungspolice_2027_Mythen_Lukas_Meier": "insurance_policy",
    "Vorsorgeausweis_2026_Lukas_Meier": "pension_certificate",
    "Lohnabrechnung_2026-11_Jana_Widmer": "payslip",
    "Mietvertrag_Wohnung_Moserstrasse22_Jana_Widmer": "rental_contract",
    "Vorsorgeausweis_2026_Jana_Widmer": "pension_certificate",
    "Lohnabrechnung_2026-11_Daniela_Rueegg": "payslip",
    "Mahnung_Zahnarzt_Lina_Daniela_Rueegg": "payment_reminder",
    "Ratenvertrag_Waschmaschine_Daniela_Rueegg": "instalment_contract",
    "Hypothekarvertrag_HY-8820-0414_Baumann": "mortgage_contract",
    "Verlaengerungsofferte_Festhypothek_0880-4471.02_Baumann": "renewal_offer",
    "Zinsausweis_Hypothek_2025_Baumann": "interest_statement",
}


def pdf_text(stem: str) -> str:
    path = next(p for p in DOCS if p.stem == stem)
    return "\n".join(
        page.extract_text() or "" for page in pypdf.PdfReader(str(path)).pages
    )


def doc(stem: str) -> dp.ExtractedDocument:
    t = pdf_text(stem)
    return dp.extract_fields(dp.classify_text(t).doc_type, t)


def test_all_thirteen_documents_present():
    assert {p.stem for p in DOCS} == set(EXPECTED_TYPE)


@pytest.mark.parametrize("stem,expected", EXPECTED_TYPE.items())
def test_classification(stem, expected):
    c = dp.classify_text(pdf_text(stem))
    assert c.doc_type == expected
    assert c.confidence >= 0.7


@pytest.mark.parametrize("stem", EXPECTED_TYPE)
def test_every_value_has_a_verified_quote(stem):
    d = doc(stem)
    assert d.unverified == []
    for name in type(d.fields).model_fields:
        v = getattr(d.fields, name)
        if isinstance(v, dp.Ev):
            assert v.evidence and v.verified, name


def test_unknown_text_is_other():
    c = dp.classify_text("Hello world, this is a shopping list: milk, eggs.")
    assert c.doc_type == "other"


def test_payslip_fields_daniela():
    d = doc("Lohnabrechnung_2026-11_Daniela_Rueegg")
    assert d.value("employer") == "Apotheke Lindenplatz AG"
    assert d.value("gross") == Decimal("3120.00")
    assert d.value("net") == Decimal("2787.12")
    assert d.value("child_allowance") == Decimal("215.00")
    assert d.value("payout") == Decimal("3002.12")
    assert d.value("period_to") == date(2026, 11, 30)


def test_payslip_fields_lukas_and_jana():
    lukas = doc("Lohnabrechnung_2026-11_Lukas_Meier")
    assert (lukas.value("gross"), lukas.value("net"), lukas.value("payout")) == (
        Decimal("10269.23"),
        Decimal("8742.35"),
        Decimal("8742.35"),
    )
    assert lukas.value("child_allowance") is None
    jana = doc("Lohnabrechnung_2026-11_Jana_Widmer")
    assert (jana.value("gross"), jana.value("net")) == (
        Decimal("6500.00"),
        Decimal("5718.75"),
    )
    assert jana.value("total_deductions") == Decimal("781.25")


def test_reminder_fields():
    d = doc("Mahnung_Zahnarzt_Lina_Daniela_Rueegg")
    assert d.value("creditor") == "Zahnarztpraxis Neuwiesen"
    assert d.value("invoice_amount") == Decimal("420.00")
    assert d.value("reminder_fee") == Decimal("20.00")
    assert d.value("total_due") == Decimal("440.00")
    assert d.value("pay_by") == date(2026, 11, 30)
    assert d.value("iban") == "CH97 3088 8000 0123 4567 8"
    assert d.value("qr_reference") == "21 00000 00003 13947 14300 09017"
    assert d.value("reminder_level") == 2


def test_rental_contract_fields():
    d = doc("Mietvertrag_Wohnung_Moserstrasse22_Jana_Widmer")
    assert d.value("rent_net") == Decimal("1240.00")
    assert d.value("utilities") == Decimal("150.00")
    assert d.value("rent_gross") == Decimal("1390.00")
    assert d.value("notice_months") == 3
    assert d.value("deposit_amount") == Decimal("3720.00")
    assert d.value("deposit_premium") == Decimal("239.00")
    assert d.value("start_date") == date(2025, 11, 1)


def test_interest_statement_fields():
    d = doc("Zinsausweis_Hypothek_2025_Baumann")
    assert d.value("year") == 2025
    assert d.value("total_interest") == Decimal("8673.38")
    assert d.value("total_amortisation") == Decimal("5000.00")
    assert d.value("balance_end") == Decimal("866250.00")
    tr = {
        r.cells["tranche"].value: r.cells["interest"].value for r in d.rows("tranches")
    }
    assert tr == {
        "0880-4471.01": Decimal("4200.00"),
        "0880-4471.02": Decimal("3325.00"),
        "0880-4471.03": Decimal("1148.38"),
    }
    assert len(d.rows("postings")) == 12


def test_instalment_mortgage_renewal_fields():
    inst = doc("Ratenvertrag_Waschmaschine_Daniela_Rueegg")
    assert (
        inst.value("monthly_rate"),
        inst.value("instalments"),
        inst.value("net_credit"),
    ) == (Decimal("77.80"), 24, Decimal("1695.00"))
    assert inst.value("last_instalment") == date(2027, 3, 5)
    mort = doc("Hypothekarvertrag_HY-8820-0414_Baumann")
    assert mort.value("total_amount") == Decimal("870000.00")
    assert len(mort.rows("tranches")) == 3
    ren = doc("Verlaengerungsofferte_Festhypothek_0880-4471.02_Baumann")
    assert ren.value("response_deadline") == date(2026, 12, 15)
    assert ren.value("maturity") == date(2027, 3, 31)
    assert len(ren.rows("options")) == 6


def test_swiss_number_formats():
    text = "Rechnung Nr. 2026-0001 vom 03.02.2026\nRechnungsbetrag (fällig am 3. März 2026) CHF 1’234.50\n"
    nl, flat = dp.normalize(text)
    assert dp.parse_amount("1'234.50") == Decimal("1234.50")
    assert dp.parse_date("3. März 2026") == date(2026, 3, 3)
    d = dp.extract_fields("payment_reminder", text)
    assert d.value("invoice_amount") == Decimal("1234.50")
    assert d.value("invoice_due_date") == date(2026, 3, 3)
    assert "1'234.50" in flat


def test_markdown_table_ocr_output():
    md = "| Nettolohn | 2'787.12 | 30'658.32 |\n| --- | --- | --- |\n| Auszahlung | 3'002.12 | |\n"
    d = dp.extract_fields("payslip", md)
    assert d.value("net") == Decimal("2787.12")
    assert d.value("payout") == Decimal("3002.12")




class FakeLLM:
    def __init__(self, answer):
        self.answer = answer
        self.calls = 0

    async def complete_json(self, system, user, image=None):
        self.calls += 1
        return self.answer


async def test_llm_not_called_when_keywords_are_sure():
    llm = FakeLLM({"doc_type": "other"})
    c = await dp.classify(pdf_text("Mahnung_Zahnarzt_Lina_Daniela_Rueegg"), llm=llm)
    assert c.doc_type == "payment_reminder"
    assert llm.calls == 0


async def test_llm_classifies_unclear_text():
    llm = FakeLLM({"doc_type": "payment_reminder"})
    c = await dp.classify(
        "Leider keine Zahlung gefunden, bitte Betrag begleichen.", llm=llm
    )
    assert c.doc_type == "payment_reminder"
    assert c.method == "llm"
    assert llm.calls == 1


async def test_llm_invalid_answer_falls_back():
    c = await dp.classify(
        "Unklarer Text ohne Schlüsselwörter.", llm=FakeLLM({"doc_type": "banana"})
    )
    assert c.doc_type == "other"


async def test_llm_fills_gap_and_flags_invented_quote():
    text = pdf_text("Mahnung_Zahnarzt_Lina_Daniela_Rueegg").replace(
        "Mahngebühr 2. Mahnung", "Gebühr"
    )
    base = dp.extract_fields("payment_reminder", text)
    assert base.ev("reminder_fee") is None
    good = FakeLLM({"reminder_fee": {"value": "20.00", "evidence": "Gebühr 20.00"}})
    d = await dp.fill_with_llm(base, text, good)
    assert d.ev("reminder_fee").verified and d.ev("reminder_fee").source == "llm"

    base = dp.extract_fields("payment_reminder", text)
    bad = FakeLLM({"reminder_fee": {"value": "35.00", "evidence": "Gebühr 35.00"}})
    d = await dp.fill_with_llm(base, text, bad)
    assert d.ev("reminder_fee").verified is False
    assert "reminder_fee" in d.unverified


async def test_llm_value_not_in_quote_is_unverified():
    text = pdf_text("Mahnung_Zahnarzt_Lina_Daniela_Rueegg").replace(
        "Mahngebühr 2. Mahnung", "Gebühr"
    )
    base = dp.extract_fields("payment_reminder", text)
    sneaky = FakeLLM({"reminder_fee": {"value": "99.00", "evidence": "Gebühr 20.00"}})
    d = await dp.fill_with_llm(base, text, sneaky)
    assert d.ev("reminder_fee").verified is False


async def test_process_without_llm():
    d = await dp.process(pdf_text("Zinsausweis_Hypothek_2025_Baumann"))
    assert d.doc_type == "interest_statement"
    assert d.value("total_interest") == Decimal("8673.38")
    dumped = d.model_dump(mode="json")
    assert dumped["fields"]["total_interest"]["evidence"]




async def test_payslip_matches_salary_credit():
    for persona, stem in [
        ("lukas", "Lohnabrechnung_2026-11_Lukas_Meier"),
        ("jana", "Lohnabrechnung_2026-11_Jana_Widmer"),
        ("daniela", "Lohnabrechnung_2026-11_Daniela_Rueegg"),
    ]:
        m = await dp.match_to_account(doc(stem), csvdata.FakeBanking(persona))
        assert m.status == "matches", persona
        assert m.difference == 0 and len(m.booking_ids) == 1


async def test_payslip_differs_when_amount_changed():
    d = doc("Lohnabrechnung_2026-11_Daniela_Rueegg")
    d.fields.payout.value = Decimal("2787.12")
    m = await dp.match_to_account(d, csvdata.FakeBanking("daniela"))
    assert m.status == "differs"
    assert m.difference == Decimal("215.00")


async def test_daniela_child_allowance_included():
    m = await dp.match_to_account(
        doc("Lohnabrechnung_2026-11_Daniela_Rueegg"), csvdata.FakeBanking("daniela")
    )
    assert m.details["child_allowance_in_payout"] is True


async def test_rent_matches_standing_orders():
    m = await dp.match_to_account(
        doc("Mietvertrag_Wohnung_Moserstrasse22_Jana_Widmer"),
        csvdata.FakeBanking("jana"),
    )
    assert m.status == "matches"
    assert m.expected == Decimal("1390.00") and len(m.booking_ids) >= 3
    assert m.details["deposit_insurance"]["matches"] is True


async def test_reminder_is_open_and_has_pending_payment():
    m = await dp.match_to_account(
        doc("Mahnung_Zahnarzt_Lina_Daniela_Rueegg"), csvdata.FakeBanking("daniela")
    )
    assert m.status == "scheduled"
    assert m.details["open"] is True
    assert m.details["scheduled_due_date"] == "2026-11-30"
    assert m.details["scheduled_amount"] == "440.00"
    assert "Scheduled, not paid yet (due 2026-11-30)" in m.summary
    assert m.details["pending_payment_ids"]


async def test_instalments_match_bookings():
    m = await dp.match_to_account(
        doc("Ratenvertrag_Waschmaschine_Daniela_Rueegg"), csvdata.FakeBanking("daniela")
    )
    assert m.status == "matches"
    assert m.details["paid_count"] == 20 and m.details["remaining_count"] == 4
    assert m.details["remaining_amount"] == "311.20"


async def test_interest_statement_matches_loan_transactions():
    m = await dp.match_to_account(
        doc("Zinsausweis_Hypothek_2025_Baumann"), csvdata.FakeBanking("marco")
    )
    assert m.status == "matches"
    assert m.actual == Decimal("8673.38") and m.difference == 0
    assert all(t["matches"] for t in m.details["per_tranche"])
    assert m.details["amortisation_booked"] == "5000.00"


async def test_interest_statement_differs_when_total_is_wrong():
    d = doc("Zinsausweis_Hypothek_2025_Baumann")
    d.fields.total_interest.value = Decimal("8700.00")
    m = await dp.match_to_account(d, csvdata.FakeBanking("marco"))
    assert m.status == "differs"
    assert m.difference == Decimal("-26.62")


async def test_loans_and_policy_and_others():
    marco = csvdata.FakeBanking("marco")
    r = await dp.match_to_account(
        doc("Verlaengerungsofferte_Festhypothek_0880-4471.02_Baumann"), marco
    )
    assert r.status == "matches" and r.details["loan_id"] == "LOAN-02"
    c = await dp.match_to_account(doc("Hypothekarvertrag_HY-8820-0414_Baumann"), marco)
    assert c.status == "matches"
    p = await dp.match_to_account(
        doc("Versicherungspolice_2027_Mythen_Lukas_Meier"), csvdata.FakeBanking("lukas")
    )
    assert p.status == "matches" and p.actual == Decimal("467.40")
    pe = await dp.match_to_account(
        doc("Vorsorgeausweis_2026_Lukas_Meier"), csvdata.FakeBanking("lukas")
    )
    assert pe.applicable is False
    tr = await dp.match_to_account(
        doc("Reiseofferte_Japan_2027_Fernweh_Atelier"), csvdata.FakeBanking("lukas")
    )
    assert tr.details["savings_accounts"]


@pytest.mark.parametrize("stem", EXPECTED_TYPE)
def test_suggestions(stem):
    s = dp.suggest(doc(stem))
    assert 1 <= len(s.questions) <= 3
    assert (len(s.questions) == 1) == (stem.startswith("Mahnung"))
    assert s.widget["type"] in {"bar", "line", "table", "kpi"}
    assert s.widget["title"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Rechnungsbetrag (fällig am 3. März 2026) CHF 5000.00", "5000.00"),
        ("Rechnungsbetrag (fällig am 3. März 2026) CHF 5'000.00", "5000.00"),
        ("Rechnungsbetrag (fällig am 3. März 2026) CHF 5 000.00", "5000.00"),
        ("Rechnungsbetrag (fällig am 3. März 2026) 12'345'678.90", "12345678.90"),
        ("Rechnungsbetrag (fällig am 3. März 2026) CHF 5000", "5000"),
        ("Rechnungsbetrag (fällig am 3. März 2026) CHF 440,00", "440.00"),
    ],
)
def test_amounts_are_whole_tokens(text, expected):
    d = dp.extract_fields("payment_reminder", text)
    ev = d.ev("invoice_amount")
    assert ev is not None and ev.value == Decimal(expected)
    assert ev.verified


def test_fragments_of_an_amount_are_not_verified():
    assert dp.verify_value(Decimal("500"), "Total: CHF 5000.00", "Total: CHF 5000.00") is False
    assert dp.verify_value(Decimal("0.00"), "Total: CHF 5000.00", "Total: CHF 5000.00") is False
    assert dp.verify_value(Decimal("5000.00"), "Total: CHF 5000.00", "Total: CHF 5000.00") is True
