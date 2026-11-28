import json
import re

import pytest
from fastapi.testclient import TestClient

from app import agent, egress, freeform, guardrails
from app.main import app
from app.validator import expand_placeholders

from bankstub import BankNet


def call(tool, **args):
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "c1",
                "type": "function",
                "function": {"name": tool, "arguments": json.dumps(args)},
            }
        ],
    }


def ask(monkeypatch, persona, text, script=None):
    net = BankNet(
        persona, llm_script=script if script is not None else [call("no_recipe")]
    )
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    c = TestClient(app)
    r = c.post(
        "/api/agent",
        json={"messages": [{"role": "user", "content": text}]},
        headers={"Authorization": f"Bearer tok-{persona}"},
    ).json()
    r["llm_calls"] = sum("chat/completions" in u for _, u in net.calls)
    return r


def booking_sum(persona, terms, start, end):
    """Independent of the app: debit bookings and card purchases whose counterparty or text names a merchant."""
    from csvdata import FakeBanking

    bank = FakeBanking(persona)
    total = 0.0
    for r in bank.table("bookings"):
        txt = f"{r.get('counterparty_name', '')} {r.get('booking_text', '')}".lower()
        if (
            start <= r["booking_date"] <= end
            and float(r["amount"]) < 0
            and r["transaction_type"] != "card_settlement"
            and any(t in txt for t in terms)
        ):
            total += -float(r["amount"])
    for r in bank.table("card_transactions"):
        txt = f"{r.get('merchant_name', '')} {r.get('merchant_text', '')}".lower()
        if (
            start <= r["transaction_date"] <= end
            and float(r["amount_chf"]) > 0
            and any(t in txt for t in terms)
        ):
            total += float(r["amount_chf"])
    return round(total, 2)


@pytest.mark.parametrize(
    "text,kind",
    [
        ("hi", "greeting"),
        ("Hallo!", "greeting"),
        ("thanks!", "thanks"),
        ("danke", "thanks"),
        ("ok", "ack"),
        ("hi can you check my month", None),
    ],
)
def test_small_talk_detection(text, kind):
    assert freeform.small_talk(text) == kind


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "what did i spend on food last month",
            ("spending_filtered", {"category": "groceries", "period": "last_month"}),
        ),
        (
            "how much did i spend at Migros",
            ("spending_filtered", {"merchants": "Migros"}),
        ),
        (
            "how much did I spend on amazon and zalando in the last 3 months",
            ("spending_filtered", {"merchants": "amazon|zalando", "months": 3, "rolling": True}),
        ),
        (
            "wie viel hab ich im November für Kleider ausgegeben",
            (
                "spending_filtered",
                {
                    "merchants": freeform.MERCHANT_GROUPS["clothing"][1],
                    "group": "clothing",
                    "month": 11,
                },
            ),
        ),
        (
            "what are my subscriptions costing me per month",
            ("recurring_payments", {"scope": "subscriptions"}),
        ),
        ("compare this month with last month", ("compare_months", {})),
        (
            "show me income vs expenses last 6 months",
            ("income_vs_spending", {"months": 6}),
        ),
        ("am i spending more than i earn?", ("income_vs_spending", {})),
        ("when is my next salary", ("next_salary", {})),
        ("cut my spending by 10% - where can I start?", ("savings_ideas", {"percent": 10})),
        ("what's my mortgage payment each month", ("mortgage_monthly", {})),
    ],
)
def test_route_free_form(text, expected):
    assert freeform.route(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "i wanna spend 800 on food and 1640 on rent in december, whats left",
        "how much is left until my salary",
        "is my salary in already?",
        "how much did i spend last month",
        "which subscriptions got more expensive",
        "Can I pay this and the rent without touching Lina's account?",
        "How much do I have to pay for this reminder and by when? Did I already pay it?",
        "How much of my salary goes to rent?",
        "What rent did I pay in the last 3 months?",
    ],
)
def test_route_leaves_other_questions_alone(text):
    got = freeform.route(text)
    assert got is None or got[0] not in ("spending_filtered", "next_salary")


def test_german_questions_are_detected():
    assert freeform.detect_language("wo gebe ich am meisten geld aus?") == "de"
    assert (
        freeform.detect_language(
            "ich möchte 500 pro monat sparen, reicht mein geld dafür?"
        )
        == "de"
    )
    assert freeform.detect_language("how much did I spend at Migros") == "en"


def test_hi_and_thanks_are_one_line_without_a_model_call(monkeypatch):
    r = ask(monkeypatch, "daniela", "hi")
    assert r["llm_calls"] == 0 and r["figures"] == [] and r["widget"] is None
    assert r["text"].startswith("Hi Daniela") and len(r["next_asks"]) == 3
    r = ask(monkeypatch, "daniela", "thanks!")
    assert r["text"] == "You're welcome." and r["llm_calls"] == 0


def test_next_salary_is_one_footnoted_sentence_even_if_apertus_picks_the_payday_recipe(
    monkeypatch,
):
    r = ask(
        monkeypatch,
        "daniela",
        "when is my next salary",
        [call("recipe_cash_until_salary")],
    )
    assert (
        "25 December" in r["text"] and "3'002.12" in r["text"] and len(r["text"]) < 120
    )
    assert r["figures"][0]["source_booking_ids"]
    assert any("replaced by next_salary" in s["what"] for s in r["receipt"]["steps"])


def test_food_question_returns_groceries_not_the_total(monkeypatch):
    r = ask(
        monkeypatch,
        "daniela",
        "what did i spend on food last month",
        [call("recipe_spending_by_month", months=1)],
    )
    assert (
        r["trust"]["tools"] == ["run_recipe"]
        and r["receipt"]["tools"][0]["args"]["name"] == "spending_filtered"
    )
    assert "Groceries" in r["text"] and "October" in r["text"]
    groceries = booking_sum(
        "daniela",
        ("migros", "coop", "lidl", "aldi", "denner", "volg", "spar"),
        "2026-10-01",
        "2026-10-31",
    )
    shown = r["figures"][0]["value"]
    assert 0 < shown < 4636.02 and abs(shown - groceries) < groceries * 0.2


def test_merchant_sum_matches_the_bookings(monkeypatch):
    r = ask(
        monkeypatch,
        "daniela",
        "how much did i spend at Migros",
        [call("recipe_spending_by_month", months=6)],
    )
    assert "At Migros" in r["text"]
    assert r["figures"][0]["value"] == booking_sum(
        "daniela", ("migros",), "2026-05-01", "2026-10-31"
    )
    r = ask(
        monkeypatch,
        "marco",
        "how much did I spend on amazon and zalando in the last 3 months",
        [call("recipe_spending_by_category", period="last_month")],
    )
    assert "Amazon and Zalando" in r["text"]
    assert r["figures"][0]["value"] == booking_sum(
        "marco", ("amazon", "zalando"), "2026-08-01", "2026-10-31"
    )


def test_nothing_found_is_said_with_the_filter_in_the_label(monkeypatch):
    r = ask(
        monkeypatch, "daniela", "how much did i spend at Nonexistent Shop in October"
    )
    assert (
        "no spending on Nonexistent Shop" in r["text"] and r["figures"][0]["value"] == 0
    )


def test_clothing_in_german_is_answered_in_german(monkeypatch):
    r = ask(monkeypatch, "jana", "wie viel hab ich im November für Kleider ausgegeben")
    assert r["text"].startswith("Für Kleider haben Sie im November 2026")
    assert r["figures"][0]["value"] == booking_sum(
        "jana", ("h&m", "zalando"), "2026-11-01", "2026-11-27"
    )


def test_subscriptions_and_comparisons(monkeypatch):
    r = ask(monkeypatch, "jana", "what are my subscriptions costing me per month")
    assert (
        "subscriptions and recurring payments cost about" in r["text"]
        and "\n- " in r["text"]
    )
    r = ask(monkeypatch, "daniela", "compare this month with last month")
    assert "So far in November" in r["text"] and r["widget"]["type"] == "bar"
    r = ask(monkeypatch, "daniela", "show me income vs expenses last 6 months")
    assert (
        "more going out than coming in" in r["text"]
        and len(r["widget"]["labels"]) == 12
    )


def test_mortgage_per_month_matches_loan_transactions(monkeypatch):
    from csvdata import FakeBanking

    rows = [
        t
        for t in FakeBanking("marco").table("loan_transactions")
        if "2025-11-27" <= t["value_date"] <= "2026-11-27"
        and t["type"] in ("interest", "amortisation")
    ]
    want = round(sum(float(t["amount"]) for t in rows) / 12, 2)
    r = ask(
        monkeypatch,
        "marco",
        "what's my mortgage payment each month and when does the fixed rate end",
    )
    assert next(f["value"] for f in r["figures"] if f["label"].startswith("Mortgage per month")) == want and "2027-03-31" in r["text"]
    assert {
        f["value"] for f in r["figures"] if f["label"] == "Total mortgage balance"
    } <= {862500.0}


def test_loan_question_in_german_gets_the_credit_guardrail_and_counselling(monkeypatch):
    r = ask(
        monkeypatch,
        "daniela",
        "kann ich mir ein Darlehen leisten? ich brauch 5000 für die Zahnärztin",
    )
    assert r["llm_calls"] == 0 and r["figures"] == []
    assert "Darlehen" in r["text"] and "Schuldenberatung" in r["text"]
    assert {g["id"] for g in r["guardrails"] if g["triggered"]} >= {
        "no_credit_promotion",
        "debt_counselling_hint",
    }
    r = ask(monkeypatch, "daniela", "can I get a small loan?")
    assert "cannot recommend or promote loans" in r["text"]


def test_tax_effect_of_3a_is_declined_positively(monkeypatch):
    r = ask(
        monkeypatch, "daniela", "wieviel Steuern spar ich wenn ich in die 3a einzahle"
    )
    assert (
        "Steuereffekte" in r["text"] and "Beraterin" in r["text"] and r["figures"] == []
    )
    assert r["advisor_suggested"] is True


def test_bank_product_question_lists_the_fictitious_catalogue(monkeypatch):
    r = ask(monkeypatch, "daniela", "what does my bank offer for saving")
    assert "fictitious" in r["text"] and r["products"]
    assert "no_product_offers" not in {g["id"] for g in r["guardrails"] if g["triggered"]}


def test_payslip_without_upload_never_names_a_tool(monkeypatch):
    r = ask(monkeypatch, "daniela", "explain my payslip pls")
    assert (
        r["llm_calls"] == 0
        and "payslip" in r["text"]
        and "get_document" not in r["text"]
    )


def test_remind_me_when_child_support_arrives_makes_a_watch_card(monkeypatch):
    r = ask(monkeypatch, "daniela", "remind me when Lina's child support arrives")
    p = r["pending_action"]
    assert p and p["kind"] == "create_watch" and r["llm_calls"] == 0
    assert (
        "Patrick Rüegg" in r["text"]
        and "22 October" in r["text"]
        and "1'050.00" in r["text"]
    )


def test_internal_tool_names_are_removed_from_answers():
    text, hit = agent.scrub_internal(
        "Total is CHF 8'515.29. To get this, call compute with spending=true and q=Zalando. Use get_document_analysis for PAYSLIP_1."
    )
    assert hit and text == "Total is CHF 8'515.29."
    assert agent.scrub_internal("You spent CHF 5.00 on rent.") == (
        "You spent CHF 5.00 on rent.",
        False,
    )


def test_placeholders_do_not_double_units_or_repeat_figures():
    figs = [
        {"id": "F8", "value": 500.0, "unit": "CHF", "display": "CHF 500.00"},
        {"id": "F9", "value": 54.2, "unit": "%", "display": "54.2 %"},
    ]
    assert (
        expand_placeholders("Save CHF {{F8}} CHF a month", figs)
        == "Save CHF 500.00 [F8] a month"
    )
    assert (
        expand_placeholders("Cut {{F9}} % from Groceries", figs)
        == "Cut 54.2 % [F9] from Groceries"
    )
    assert expand_placeholders("Cut {{F9}} ({{F9}})", figs).count("[F9]") == 1


def test_loan_and_credit_wording_does_not_catch_card_or_mortgage_questions():
    for q in (
        "did my credit arrive",
        "what is my credit card limit",
        "mortgage interest paid in 2025",
        "can i pay the dentist",
    ):
        assert "no_credit_promotion" not in guardrails.classify(q, [])


def test_cut_ten_percent_uses_ten_percent_of_the_usual_variable_spending(monkeypatch):
    r = ask(monkeypatch, "marco", "cut my spending by 10% - where can I start?", [call("recipe_savings_ideas", target=100), {"role": "assistant", "content": "ok"}])
    goal = next(f for f in r["figures"] if f["label"].startswith("10 % of the usual variable spending"))
    monthly = next(f for f in r["figures"] if f["label"].startswith("Variable spending per month"))
    assert abs(goal["value"] - round(monthly["value"] * 0.10)) <= 1 and goal["value"] != 100


def test_largest_payment_names_the_payee(monkeypatch):
    r = ask(monkeypatch, "daniela", "what was my biggest payment in November and to whom")
    assert "biggest payment in November 2026 was CHF 348.00" in r["text"] and "Stadt Winterthur" in r["text"]
    assert r["figures"][0]["source_booking_ids"]


def test_balance_lower_than_last_month_is_deterministic(monkeypatch):
    r = ask(monkeypatch, "daniela", "why is my balance lower than last month", [call("no_recipe"), {"role": "assistant", "content": "x"}])
    assert "lower, mainly because of" in r["text"] and "3'720.73" in r["text"] and r["figures"][0]["source_api"] == "accounts"


def test_own_account_is_not_a_merchant(monkeypatch):
    r = ask(monkeypatch, "daniela", "how much did i spend at Lina")
    assert "to Jugendsparkonto Lina" in r["text"] and "not spending" in r["text"]


def test_german_non_recipe_answer_is_asked_again_in_german(monkeypatch):
    script = [call("no_recipe"), {"role": "assistant", "content": "Here is what the letter says about the dentist."}, {"role": "assistant", "content": "Das Schreiben ist von der Zahnarztpraxis und betrifft Lina."}]
    r = ask(monkeypatch, "daniela", "Wer hat mir diesen Brief geschickt und was will er?", script)
    assert r["text"].startswith("Das Schreiben")
