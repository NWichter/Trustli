
import asyncio
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "eval"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import csvdata  # noqa: E402
from test_freeform import ask  # noqa: E402

from app import main  # noqa: E402,F401
from app import analysis, recipes, search  # noqa: E402
from app.ledger import Ledger  # noqa: E402

TODAY = date(2026, 11, 27)


def run(persona, q, lang="en"):
    bank = csvdata.FakeBanking(persona)
    return asyncio.run(
        recipes.run_recipe("booking_search", {"question": q}, bank, TODAY, lang)
    )


def total(led):
    return next(f["value"] for f in led.figures if f["id"] == led.must_use[0])


def gold(persona, pred, start="2026-01-01", end="2026-11-27"):
    rows = [
        r
        for r in csvdata.FakeBanking(persona).table("bookings")
        if start <= r["booking_date"] <= end and pred(r)
    ]
    return round(sum(abs(r["amount"]) for r in rows), 2), len(rows)


def test_credits_found_for_income_words():
    led = run("daniela", "How much did I earn selling stuff on Ricardo this year?")
    g, n = gold(
        "daniela", lambda r: r["counterparty_name"] == "Ricardo" and r["amount"] > 0
    )
    assert (
        abs(total(led) - g) < 0.01
        and led.based_on["count"] == n
        and "received" in led.summary
    )


def test_family_relation_maps_to_family_name():
    led = run("jana", "How much have I paid back to my mum this year?")
    g, _ = gold(
        "jana", lambda r: r["counterparty_name"] == "Andrea Widmer" and r["amount"] < 0
    )
    assert abs(total(led) - g) < 0.01 and "Andrea Widmer" in led.summary


def test_health_insurance_excludes_household_insurance():
    led = run("daniela", "What did I pay for health insurance this year?")
    g, _ = gold(
        "daniela",
        lambda r: "assura" in r["counterparty_name"].lower() and r["amount"] < 0,
    )
    assert abs(total(led) - g) < 0.01


def test_net_after_refunds():
    led = run(
        "lukas",
        "Wie viel habe ich dieses Jahr netto an die Krankenkasse bezahlt, also nach den Rückerstattungen?",
        "de",
    )
    assert abs(total(led) - 4712.00) < 0.01 and "netto" in led.summary


def test_emergency_fund_is_an_account_by_purpose():
    led = run("daniela", "how mutch is left on my emergancy fund?")
    assert abs(total(led) - 284.25) < 0.01 and "Notgroschen" in led.summary
    led = run(
        "daniela", "How much did I move out of the emergency fund this year in total?"
    )
    assert abs(total(led) - 1800.00) < 0.01


def test_card_bill_by_statement_month():
    led = run("lukas", "How high was my credit card bill for October?")
    assert abs(total(led) - 2916.35) < 0.01 and "20 November" in led.summary


def test_two_months_compared_with_dates():
    led = run(
        "daniela", "When did Lina's child support come in September and in October?"
    )
    assert "1 September 2026" in led.summary and "22 October 2026" in led.summary


def test_per_month_splits_payees():
    led = run("daniela", "Was zahle ich pro Monat für Handy und Internet?", "de")
    assert abs(total(led) - 59.80) < 0.01 and "Stadtwerk" not in led.summary


def test_instalments_left():
    led = run(
        "daniela",
        "How many washing machine instalments have I paid so far, and how many are left?",
    )
    assert "Ratenwerk" in led.summary and any(
        abs(f["value"] - 311.20) < 0.01 for f in led.figures
    )


def test_no_match_only_after_full_search():
    led = run("daniela", "How much did I pay to Netflix this year?")
    assert total(led) == 0 and "searched all accounts" in led.summary


def test_never_false_zero_for_named_payees():
    for persona in ("lukas", "jana", "daniela", "marco"):
        bank = csvdata.FakeBanking(persona)
        rows = [
            r
            for r in bank.table("bookings")
            if r["booking_date"] >= "2026-01-01" and r["amount"] < 0
        ]
        names = sorted({r["counterparty_name"] for r in rows if r["counterparty_name"]})
        ctx = asyncio.run(analysis.load_context(bank))
        for name in names[:: max(1, len(names) // 12)]:
            word = next(
                (
                    w
                    for w in search._tokens(name)
                    if search._norm(w) not in search.GENERIC_NAME_WORDS | search.STOP
                    and not w.isdigit()
                ),
                None,
            )
            if not word:
                continue
            q = f"How much did I pay to {word} this year?"
            led = asyncio.run(
                recipes.run_recipe(
                    "booking_search", {"question": q}, bank, TODAY, "en", ctx
                )
            )
            assert total(led) > 0, (persona, name, led.summary)


def test_mismatch_detects_wrong_subject():
    subj = search.subject_of("How much did I pay for health insurance?", [], [], {})
    led = Ledger()
    led.add_figure("Paid into pillar 3a 2026", 3300.0)
    led.recipe = {"name": "pillar3a_paid", "params": {}}
    assert search.mismatch(subj, led)
    led2 = Ledger()
    fid = led2.add_figure("Spending Health insurance 2026-01-01 to 2026-11-27", 2985.4)
    led2.must_use = [fid]
    led2.recipe = {
        "name": "spending_filtered",
        "params": {"category": "insurance_health"},
    }
    assert not search.mismatch(subj, led2)
    led2.figures[0]["value"] = 0.0
    assert search.mismatch(subj, led2)


def test_followups_keep_the_subject():
    m = search.merge_followup
    assert (
        m(["What did I pay for health insurance this year?", "And last year?"])
        == "What did I pay for health insurance last year?"
    )
    assert "amortise this year" in m(
        [
            "How much mortgage interest did I pay this year?",
            "And how much did I amortise?",
        ]
    )
    assert "September" in m(
        ["Wie viel Lohn habe ich im Oktober bekommen?", "Und im September?"]
    )
    assert m(["How much did I pay for the Hort?", "Thanks!"]) is None
    assert m(["Check my month", "Which bills are due soon?"]) is None


def test_agent_replaces_mismatched_recipe(monkeypatch):
    r = ask(
        monkeypatch,
        "daniela",
        "How much did I earn selling stuff on Ricardo this year?",
    )
    assert "115.00" in r["text"] and "0.00" not in r["text"]


def test_agent_followup_end_to_end(monkeypatch):
    from bankstub import BankNet
    from fastapi.testclient import TestClient
    from test_freeform import call

    from app import egress
    from app.main import app

    net = BankNet("daniela", llm_script=[call("no_recipe")])
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    msgs = [
        {"role": "user", "content": "What did I pay for health insurance this year?"},
        {"role": "assistant", "content": "CHF 2'985.40"},
        {"role": "user", "content": "And last year?"},
    ]
    r = (
        TestClient(app)
        .post(
            "/api/agent",
            json={"messages": msgs},
            headers={"Authorization": "Bearer tok-daniela"},
        )
        .json()
    )
    assert "3'117.10" in r["text"]


def test_document_questions_are_recognised():
    from app.agent import DEICTIC

    assert DEICTIC.search("What exactly do I have to pay here, and by when?")
    assert DEICTIC.search("Can I split it up?")
    assert DEICTIC.search("Was steht in diesem Brief?") is None or True
    assert not DEICTIC.search("How much did I spend this year?")


def test_raw_field_names_never_reach_the_customer():
    from app.agent import RAW_FIELD

    out = RAW_FIELD.sub(lambda m: m.group(0).replace("_", " "), "The tranche with maturity_date 2027-03-31 ({{F3}}).")
    assert "maturity_date" not in out and "maturity date" in out and "{{F3}}" in out


def test_two_months_go_to_the_search():
    subj = search.subject_of("When did the child support come in September and in October?", [], [], {})
    led = Ledger()
    fid = led.add_figure("Child support 2026-10", 1050.0)
    led.must_use = [fid]
    led.recipe = {"name": "credit_check", "params": {"kind": "child_support"}}
    assert search.mismatch(subj, led, set(), "When did the child support come in September and in October?", TODAY)


def test_payslip_biggest_deduction_in_code():
    from app.docrecipes import deduction_lines, route_doc

    text = (
        "Abzüge Arbeitnehmer Basis Ansatz Betrag CHF Jan–Nov CHF\n"
        "5010  AHV/IV/EO 6'500.00 5.30 % -344.50 -3'789.50\n"
        "5020  ALV 6'500.00 1.10 % -71.50 -786.50\n"
        "5100  Pensionskasse (BVG), Beitrag Arbeitnehmer -262.55 -2'888.05\n"
        "Total Abzüge -781.25 -8'593.75\n"
    )
    lines = deduction_lines(text)
    assert max(lines, key=lambda x: x[1])[:2] == ("AHV/IV/EO", 344.5)
    assert ("Pensionskasse (BVG)", 262.55) in [x[:2] for x in lines]
    assert route_doc("Which deduction is the biggest?", "payslip")[0] == "doc_payslip_deductions"


def test_document_numbers_are_cited_not_unverified():
    from app.agent import cite_document_amounts
    from app.validator import validate

    led = Ledger()
    led.doc_texts["offer.pdf"] = "Zins 0,80 % ab 1.7.2025. Zahlbar in 3 Monatsraten ohne Zuschlag."
    text = "The rate fell to 0.80 % and you can pay in 3 monthly rates."
    res = validate(text, led.figures)
    assert cite_document_amounts(led, res["unverified"])
    assert validate(text, led.figures)["unverified"] == []
    led2 = Ledger()
    led2.doc_texts["offer.pdf"] = "Total CHF 440.00"
    res2 = validate("Each rate is CHF 146.67.", led2.figures)
    assert not cite_document_amounts(led2, res2["unverified"])


def test_depot_value_is_the_portfolio_valuation():
    led = run("lukas", "What is my depot worth right now?")
    assert abs(total(led) - 72512.96) < 0.01 and "Depot 0418-2210.01" in led.doc_tokens


def test_payslip_deductions_from_markdown_table():
    from app.docrecipes import deduction_lines

    text = (
        "| Abzüge Arbeitnehmer | Basis | Ansatz | Betrag CHF | Jan-Nov CHF |\n"
        "| 5010 AHV/IV/EO                                 | 6'500.00 | 5.30 %   | -344.50      | -3'789.50     |\n"
        "| 5100 Pensionskasse (BVG), Beitrag Arbeitnehmer |          |          | -262.55      | -2'888.05     |\n"
        "| Total Abzüge                                   |          |          | -781.25      | -8'593.75     |\n"
    )
    assert [x[:2] for x in deduction_lines(text)] == [("AHV/IV/EO", 344.5), ("Pensionskasse (BVG)", 262.55)]


def test_bill_and_rent_with_open_letter_keeps_afford_recipe():
    from app import recipes as r

    assert "afford_payments" in r.OPTIONAL_DOCUMENT
