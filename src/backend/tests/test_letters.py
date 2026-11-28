
import logging
import re
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import docpipeline as dp
from app import docrecipes, docstore, egress, letters, samples

from bankstub import BankNet
import csvdata

pypdf = pytest.importorskip("pypdf")
logging.getLogger("pypdf").setLevel(logging.ERROR)

OCR = Path(__file__).resolve().parent / "data" / "letters"
PDFS = samples.LATENT_DIR / "daniela"
ASSURA, HORT, TALGUT = (
    "Praemien_2027_Assura_Daniela_Rueegg",
    "Rechnung_Hort_Dezember_2026_Daniela_Rueegg",
    "Mietzinsanpassung_Talgut_2027_Daniela_Rueegg",
)
TYPES = {ASSURA: "insurance_policy", HORT: "invoice", TALGUT: "rent_change"}


def pdf_text(stem):
    return "\n".join(
        p.extract_text() or "" for p in pypdf.PdfReader(str(PDFS / f"{stem}.pdf")).pages
    )


def ocr_text(stem, variant):
    return (OCR / f"{stem}.{variant}.md").read_text(encoding="utf-8")


def texts(stem):
    return [
        ("pypdf", pdf_text(stem)),
        ("ocr-pdf", ocr_text(stem, "pdf")),
        ("ocr-photo", ocr_text(stem, "jpg")),
    ]


def plain(text):
    return re.sub(r"\s*\[F\d+\]", "", text)


@pytest.mark.parametrize("stem", TYPES)
def test_type_is_sure_for_every_text_layer(stem):
    for how, t in texts(stem):
        c = dp.classify_text(t)
        assert c.doc_type == TYPES[stem], how
        assert c.confidence >= dp.LLM_ACCEPT_AT, (how, c.scores)


def test_reminder_is_not_taken_for_an_invoice():
    from test_docpipeline import pdf_text as tim_text

    c = dp.classify_text(tim_text("Mahnung_Zahnarzt_Lina_Daniela_Rueegg"))
    assert c.doc_type == "payment_reminder" and c.scores["invoice"] == 0


EXPECTED = {
    ASSURA: {
        "premium_current": Decimal("271.40"),
        "premium_next": Decimal("289.60"),
        "premium_increase": Decimal("18.20"),
        "notice_deadline": "2026-11-30",
        "next_premium_due": "2026-12-23",
    },
    HORT: {
        "total_due": Decimal("348.00"),
        "pay_by": "2026-12-10",
        "iban": "CH71 0630 0000 0003 3465 8",
        "reference": "RF89 2026 1204 4170 7",
        "invoice_number": "BS-2026-12-04417",
        "reduction_deadline": "2027-01-15",
    },
    TALGUT: {
        "rent_old": Decimal("1640.00"),
        "rent_new": Decimal("1597.50"),
        "effective_date": "2027-04-01",
        "ref_rate_old_pct": Decimal("1.25"),
        "ref_rate_new_pct": Decimal("1.00"),
        "objection_deadline": "2026-12-31",
    },
}


@pytest.mark.parametrize("stem", TYPES)
def test_fields_are_read_and_verified(stem):
    for how, t in texts(stem):
        d = dp.extract_fields(TYPES[stem], t)
        for name, want in EXPECTED[stem].items():
            ev = d.ev(name)
            assert ev is not None and ev.verified, (how, name)
            assert str(ev.value) == str(want), (how, name, ev.value)


def test_creditor_reference_check_digits():
    ref = EXPECTED[HORT]["reference"].replace(" ", "")
    moved = ref[4:] + ref[:4]
    digits = "".join(str(int(ch, 36)) for ch in moved)
    assert int(digits) % 97 == 1


async def test_invoice_is_scheduled_and_payee_found_by_iban():
    d = dp.extract_fields("invoice", ocr_text(HORT, "jpg"))
    m = await dp.match_to_account(
        d, csvdata.FakeBanking("daniela"), ocr_text(HORT, "jpg")
    )
    assert m.status == "scheduled" and m.details["scheduled_due_date"] == "2026-12-10"
    assert m.details["payee"]["name"] == "Stadt Winterthur, Betreuung Schule"
    amounts = [h["amount"] for h in m.details["history"]]
    assert "312.00" in amounts and amounts[-1] == "348.00"


async def test_policy_letter_matches_premium_and_sees_the_next_one():
    t = ocr_text(ASSURA, "jpg")
    m = await dp.match_to_account(
        dp.extract_fields("insurance_policy", t), csvdata.FakeBanking("daniela"), t
    )
    assert m.status == "matches" and m.actual == Decimal("271.40")
    assert m.details["next_premium_scheduled"] == {
        "due_date": "2026-12-23",
        "amount": "289.60",
        "text": "Prämie Januar 2027 (Daniela + Lina), abzgl. Prämienverbilligung",
    }


async def test_rent_notice_finds_the_standing_order():
    t = ocr_text(TALGUT, "jpg")
    m = await dp.match_to_account(
        dp.extract_fields("rent_change", t), csvdata.FakeBanking("daniela"), t
    )
    assert m.status == "matches" and m.expected == Decimal("1640.00")
    so = m.details["standing_order"]
    assert so["amount"] == "1640.00" and so["for_following_month"] is True


def test_suggestions_lead_with_explain():
    for stem, kind in TYPES.items():
        s = dp.suggest(dp.extract_fields(kind, pdf_text(stem)))
        assert s.questions[0] == "Explain this letter?"


def test_route_explain_and_why():
    for kind in TYPES.values():
        assert docrecipes.route_doc("Explain this letter?", kind) == (
            "doc_explain",
            {"explain": True},
        )
    assert (
        docrecipes.route_doc("Explain this letter?", "payment_reminder")[0]
        == "doc_reminder_status"
    )
    for q in [
        "Why is my health insurance going up?",
        "Warum ist die Krankenkasse teurer?",
        "why did my rent change?",
        "How come the after-school care costs more?",
    ]:
        assert letters.wants(q), q
    for q in [
        "Why is my balance lower this month?",
        "Explain this letter?",
        "Why did I spend more on food?",
    ]:
        assert not letters.wants(q), q


def test_reason_is_the_letters_own_sentence():
    q = letters.reason_quote(pdf_text(TALGUT), [1640.0, 1597.5, 42.5])
    assert q.startswith("Der hypothekarische Referenzzinssatz") and "sinkt deshalb" in q
    q = letters.reason_quote(ocr_text(HORT, "jpg"), [312.0, 348.0])
    assert "1. Klasse" in q and "(bis Juli 2026: CHF 312.00)" in q
    assert (
        letters.reason_quote("Ihre Rechnung über CHF 50.00. Freundliche Grüsse", [70.0])
        == ""
    )




def ask(
    monkeypatch, question, open_doc=None, stored=None, persona="daniela", history=None
):
    net = BankNet(persona)
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    token = f"tok-{persona}"
    docstore.clear()
    body = {"messages": (history or []) + [{"role": "user", "content": question}]}
    if open_doc:
        stem, variant = open_doc
        docstore.remember(
            token,
            "DOC-1",
            f"{stem}.{'jpg' if variant == 'jpg' else 'pdf'}",
            ocr_text(stem, variant),
            "sha-1",
        )
        body["document_id"] = "DOC-1"
    if stored:
        docstore.remember(
            token, "DOC-7", f"{stored}.pdf", ocr_text(stored, "pdf"), "sha-7"
        )
        net.documents["DOC-7"] = {"id": "DOC-7", "filename": f"{stored}.pdf"}
    r = TestClient(app).post(
        "/api/agent", json=body, headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 200, r.text
    return r.json()


def figs(r):
    return {f["value"] for f in r["figures"]}


def test_explain_premium_letter(monkeypatch):
    r = ask(monkeypatch, "Explain this letter?", (ASSURA, "jpg"))
    t = plain(r["answer"])
    assert {271.4, 289.6, 18.2} <= figs(r) and r["unverified_numbers"] == []
    assert "30 November 2026" in t and "If you do nothing, you stay insured" in t
    assert "23 December 2026" in t and "the increase you will see" in t
    assert "recommend" in t and "Weil die Gesundheitskosten" in t


def test_explain_invoice(monkeypatch):
    r = ask(monkeypatch, "Explain this letter?", (HORT, "jpg"))
    t = plain(r["answer"])
    assert 348.0 in figs(r) and 312.0 in figs(r) and r["unverified_numbers"] == []
    assert "December 2026" in t and "10 December 2026" in t and "upcoming payments" in t
    assert "If you do nothing, that scheduled payment goes out then" in t
    assert "15 January 2027" in t


def test_explain_rent_notice(monkeypatch):
    r = ask(monkeypatch, "Explain this letter?", (TALGUT, "pdf"))
    t = plain(r["answer"])
    assert {1640.0, 1597.5, 42.5} <= figs(r) and r["unverified_numbers"] == []
    assert "1 April 2027" in t and "28 March 2027" in t and "31 December 2026" in t
    assert "goes down" in t and "standing order" in t
    assert any(f["source_document"] for f in r["figures"] if f["value"] == 1597.5)


def test_why_health_insurance_with_the_letter(monkeypatch):
    r = ask(monkeypatch, "Why is my health insurance going up?", stored=ASSURA)
    t = plain(r["answer"])
    assert {271.4, 289.6, 18.2} <= figs(r) and r["unverified_numbers"] == []
    assert (
        "Weil die Gesundheitskosten im Kanton Zürich weiter steigen" in t
        and "22 October 2026" in t
    )
    cited = [f for f in r["figures"] if f.get("source_document")]
    assert cited and cited[0]["source_document"].startswith(ASSURA)
    doc = r["widget"]["spec"]["children"][0]
    assert doc == {"type": "doc_card", "doc_id": "DOC-7", "open": True}


def test_why_health_insurance_without_a_letter_is_honest(monkeypatch):
    r = ask(monkeypatch, "Warum ist die Krankenkasse teurer?")
    t = plain(r["answer"])
    assert {271.4, 289.6} <= figs(r)
    assert (
        "Kein Brief in Ihrem TrustRoom erklärt das" in t
        and "Gesundheitskosten" not in t
    )


def test_why_for_another_customer_uses_her_own_insurer(monkeypatch):
    r = ask(monkeypatch, "Why did my health insurance go up?", persona="jana")
    t = plain(r["answer"])
    assert "No letter in your TrustRoom explains it" in t and {399.4, 421.6} <= figs(r)


def test_bare_why_after_a_change(monkeypatch):
    history = [
        {"role": "user", "content": "Which recurring payments went up?"},
        {
            "role": "assistant",
            "content": "Stadt Winterthur, Betreuung Schule (CHF 312.00 → CHF 348.00, since 2026-08).",
        },
    ]
    r = ask(monkeypatch, "why?", stored=HORT, history=history)
    t = plain(r["answer"])
    assert {312.0, 348.0, 36.0} <= figs(r) and "3 statt 2 Tagen" in t


def test_why_rent_when_only_the_letter_announces_it(monkeypatch):
    r = ask(monkeypatch, "Why did my rent change?", stored=TALGUT)
    t = plain(r["answer"])
    assert "have not changed" in t and "1 April 2027" in t and "Referenzzinssatz" in t
    assert 1597.5 in figs(r) and r["unverified_numbers"] == []
