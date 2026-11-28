
import asyncio
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import agent, docstore, egress, guardrails, main, watches
from app.ledger import Ledger
from app.main import app

from bankstub import BankNet
from test_doc_recipes import demo_text

REMINDER = "Mahnung_Zahnarzt_Lina_Daniela_Rueegg.pdf"
AUTH = {"Authorization": "Bearer tok-daniela"}
TIPS = re.compile(r"next step|Schuldenberatung|counsel|you may want|consider", re.I)


def ask(monkeypatch, question, with_doc=False, **extra):
    net = BankNet("daniela")
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    body = {"messages": [{"role": "user", "content": question}], **extra}
    if with_doc:
        docstore.remember(
            "tok-daniela",
            "DOC-1",
            REMINDER,
            demo_text("P3_Daniela_Ruegg", REMINDER),
            "sha-rem",
        )
        body["document_id"] = "DOC-1"
    r = TestClient(app).post("/api/agent", json=body, headers=AUTH)
    assert r.status_code == 200, r.text
    return r.json()


def walk_nodes(widget):
    return [n for n in widget.get("rows", [])] + [widget.get("note", ""), str(widget)]


def plain(text):
    return re.sub(r"\s*\[F\d+\]", "", text)




@pytest.mark.parametrize(
    "q",
    [
        "Tell me if it gets tight before payday.",
        "Warn me if money gets tight",
        "Let me know before I run out",
        "Tell me when money is running short before payday",
    ],
)
def test_tight_request_becomes_a_watch_card_with_a_computed_threshold(monkeypatch, q):
    r = ask(monkeypatch, q)
    pa = r["pending_action"]
    assert pa["kind"] == "create_watch" and "Low balance" in pa["title"]
    fields = {f["label"]: f["value"] for f in pa["fields"]}
    assert "Why this amount" in fields and "two weeks" in fields["Why this amount"]
    amount = next(
        f["value"] for f in r["figures"] if f["label"].startswith("Alert threshold")
    )
    assert amount >= 100 and amount % 50 == 0
    assert "two weeks" in plain(r["text"]) and "Edit" in r["text"]
    assert r["unverified_numbers"] == [] and not TIPS.search(r["text"])
    assert r["widget"] is None


def test_explicit_amount_still_uses_the_amount_given(monkeypatch):
    r = ask(monkeypatch, "Tell me if my balance falls below CHF 300")
    assert r["pending_action"]["kind"] == "create_watch"
    assert "300.00" in r["pending_action"]["after"]
    assert not watches.is_tight_request("Tell me if my balance falls below CHF 300")
    assert not watches.is_tight_request("How tight is my budget?")


def planned(monkeypatch, script, question):
    net = BankNet("daniela", llm_script=script)
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    r = TestClient(app).post("/api/agent", json={"messages": [{"role": "user", "content": question}]}, headers=AUTH)
    assert r.status_code == 200, r.text
    return r.json()


def call(tool, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}]}


def test_check_my_month_chip_carries_the_same_default_and_an_explanation(monkeypatch):
    from app import profile, tone

    profile.update_state("CUST-003", asked=[])
    monkeypatch.setattr(tone, "typical_month", lambda cid: 2500.0)
    r = planned(monkeypatch, [call("recipe_cash_until_salary")], "Check my month: will my money last until payday?")
    chip = r["follow_up"]["chips"][0]
    assert chip["label"] == "Yes, remind me" and chip["watch"]["type"] == "balance_below"
    tight = ask(monkeypatch, "Tell me if it gets tight before payday.")
    amount = next(f["value"] for f in tight["figures"] if f["label"].startswith("Alert threshold"))
    assert chip["watch"]["amount"] == amount and "two weeks" in chip["note"]
    assert r["receipt"]["steps"][0]["what"] == "planned: run_recipe(cash_until_salary)"


def test_payday_answer_text_is_fixed_by_the_recipe_and_not_reworded(monkeypatch):
    r = planned(monkeypatch, [call("recipe_cash_until_salary")], "Will my money last until payday?")
    assert "3'127.08" in r["text"] and "Schuldenberatung" not in r["text"]
    assert any(s["what"].startswith("answer text fixed by the recipe") for s in r["receipt"]["steps"])
    assert r["trust"]["routing"] == "apertus" and r["receipt"]["steps"][0]["what"] == "planned: run_recipe(cash_until_salary)"


def test_planner_choice_of_a_spending_view_is_corrected_for_payday_questions(monkeypatch):
    r = planned(monkeypatch, [call("recipe_spending_by_month", months=6), {"role": "assistant", "content": "Spending {{F1}}."}], "Check my month: will my money last until payday?")
    assert r["trust"]["tools"] == ["run_recipe"] and "3'127.08" in r["text"] and r["widget"]["type"] != "bar"


def test_chip_note_becomes_the_reason_on_the_card(monkeypatch):
    net = BankNet("daniela")
    monkeypatch.setattr(egress, "request", net)
    rule = {"type": "balance_below", "amount": 900, "label": "Low balance"}
    r = (
        TestClient(app)
        .post(
            "/api/actions",
            json={"kind": "create_watch", "rule": rule, "note": "Because."},
            headers=AUTH,
        )
        .json()
    )
    assert {"label": "Why this amount", "value": "Because."}.items() <= {
        k: v
        for f in r["fields"]
        for k, v in [("label", f["label"]), ("value", f["value"])]
        if f["label"] == "Why this amount"
    }.items()




@pytest.mark.parametrize(
    "q",
    [
        "Check my month: will my money last until payday?",
        "Will my money last until payday?",
        "Check my month",
    ],
)
def test_until_payday_answer_counts_the_salary(monkeypatch, q):
    r = ask(monkeypatch, q)
    t = plain(r["text"])
    assert (
        r["trust"]["tools"] == ["recipe:cash_until_salary"]
        or r["trust"]["routing"] == "fallback"
    )
    for needle in ("124.96", "3'002.12", "25 December", "3'127.08"):
        assert needle in t, (needle, t)
    assert len(re.findall(r"[.!?](\s|$)", t)) <= 3 and "Groceries" not in t and "2026-10" not in t
    values = {f["value"] for f in r["figures"]}
    assert {3075.16, 2950.20, 124.96, 3002.12, 3127.08} <= values
    assert any("Groceries and other everyday spending are not included" in str(n) for n in walk_nodes(r["widget"]))
    assert not TIPS.search(t) and r["unverified_numbers"] == []
    assert r["widget"]["type"] not in ("bar", "line", "donut")
    salary = next(f for f in r["figures"] if f["label"].startswith("Next salary"))
    assert len(salary["source_booking_ids"]) == 3
    assert not any(
        g["triggered"] and g["id"] == "debt_counselling_hint" for g in r["guardrails"]
    )




def test_bill_and_rent_are_answered_from_the_private_account(monkeypatch):
    r = ask(monkeypatch, "Can I pay this and the rent without touching Lina's account?", with_doc=True)
    t = plain(r["text"])
    for needle in ("995.16", "3'470.50", "Privatkonto", "Jugendsparkonto Lina", "not touched"):
        assert needle in t, (needle, t)
    assert len(re.findall(r"[.!?](\s|$)", t)) <= 3 and "account ID" not in t
    assert r["unverified_numbers"] == []
    assert {3075.16, 440.0, 1640.0, 2080.0, 995.16, 3470.5} <= {f["value"] for f in r["figures"]}
    assert r["follow_up"]["chips"][0] == {"label": "Prepare the payment", "ask": "Prepare the payment"}
    assert any(f["source_document"] and f["value"] == 440.0 for f in r["figures"])
    rent = next(f for f in r["figures"] if f["label"] == "Rent (standing order)")
    assert rent["source_api"] == "standing-orders" and rent["source_booking_ids"]


def test_bill_and_rent_without_the_letter_uses_the_scheduled_bill(monkeypatch):
    r = ask(monkeypatch, "Can I pay this and the rent without touching Lina's account?")
    assert "995.16" in plain(r["text"]) and "follow_up" not in r
    assert {440.0, 1640.0} <= {f["value"] for f in r["figures"]}
    labels = [f["label"] for f in r["figures"]]
    assert "Scheduled bill: Zahnarztpraxis Neuwiesen: Rechnung Nr. 2026-0817 Lina" in labels


def test_long_text_only_for_customers_who_chose_detail(monkeypatch):
    from app import profile

    profile.save("CUST-003", {"tone": ["detailed"]})
    try:
        t = plain(ask(monkeypatch, "Will my money last until payday?")["text"])
    finally:
        profile.reset("CUST-003")
    assert "3'075.16" in t and "2'950.20" in t and "Groceries and other everyday spending are not included" in t


def test_not_enough_on_the_account_is_said_calmly():
    from app import daily, recipes
    import csvdata

    bank = csvdata.FakeBanking("daniela")

    async def go():
        ctx = await recipes.analysis.load_context(bank)
        for a in ctx.accounts:
            if a["account_id"] == "ACC-PRIV":
                a["current_balance"] = 1500.0

        class Short(csvdata.FakeBanking):
            async def get(self, path, params=None):
                out = await super().get(path, params)
                if path.endswith("balance-preview"):
                    out = {**out, "current_balance": 1500.0}
                return out

        run = recipes.Run(
            Short("daniela"), ctx, __import__("datetime").date(2026, 11, 27)
        )
        led = await daily.afford_payments(run, {})
        return led.summary

    s = asyncio.run(go())
    assert s.startswith("Not from your Privatkonto alone") and "not touched" in s




def test_where_does_it_go_compares_with_the_usual(monkeypatch):
    r = ask(monkeypatch, "I keep running out of money before payday. Where does it go?")
    t = plain(r["text"])
    assert "2'440.22" in t and "395.52" in t and "less than usual" in t and "biggest differences" in t
    assert {2440.22, 2835.74} <= {f["value"] for f in r["figures"]} and "savings" not in t.lower()
    assert len(re.findall(r"[.!?](\s|$)", t)) <= 3
    assert not TIPS.search(t) and r["unverified_numbers"] == []
    assert (
        r["widget"]["type"] == "table"
        and r["trust"]["tools"] == ["recipe:spending_vs_usual"]
        or r["trust"]["routing"] == "fallback"
    )




def test_tight_wording_alone_is_not_a_debt_signal():
    assert "debt_counselling_hint" not in guardrails.classify(
        "Will it be tight before payday?", []
    )
    assert "debt_counselling_hint" in guardrails.classify(
        "I have debts and cannot pay my bills", []
    )


def test_wording_with_unasked_tips_is_rejected():
    led = Ledger()
    f = led.add_figure("A", 10.0, "CHF")
    led.summary = "You have {{F1}}."
    led.must_use = [f]
    good = {"text": "You have CHF 10.00 [F1].", "figures": [{"id": f}]}
    tip = {
        "text": "You have CHF 10.00 [F1]. Next step: call Schuldenberatung.",
        "figures": [{"id": f}],
    }
    lost = {"text": "You have enough.", "figures": []}
    assert agent.wording_ok(led, good, ["Check my month"])
    assert not agent.wording_ok(led, tip, ["Check my month"])
    assert agent.wording_ok(led, tip, ["I am in debt, what now?"])
    assert not agent.wording_ok(led, lost, ["Check my month"])




def test_explain_this_letter_is_plain_and_fully_sourced(monkeypatch):
    r = ask(monkeypatch, "Explain this letter?", with_doc=True)
    t = plain(r["text"])
    for needle in (
        "420.00",
        "20.00",
        "440.00",
        "30.11.2026",
        "the second payment reminder",
        "collection agency",
        "three monthly instalments",
    ):
        assert needle in t, (needle, t)
    assert "(unverified)" not in r["text"] and r["unverified_numbers"] == []
    assert not TIPS.search(t)


def test_reminder_suggests_only_the_explain_option(monkeypatch):
    from app import docpipeline

    doc = docpipeline.ExtractedDocument if False else None
    assert doc is None
    from test_docpipeline import doc as load

    assert docpipeline.suggest(
        load("Mahnung_Zahnarzt_Lina_Daniela_Rueegg")
    ).questions == ["Explain this letter?"]


def test_ocr_confirmed_identifier_and_amount_are_not_flagged():
    led = Ledger()
    led.doc_tokens = {"2026-0817"}
    led.doc_texts = {
        "Mahnung.pdf": "Rechnung Nr. 2026-0817 Fissurenversiegelung 36, 46 93.00 Total 440.00"
    }
    out = agent.finish(
        "Invoice 2026-0817 has a line of CHF 93.00.", led, {}, ["explain"]
    )
    assert out["unverified_numbers"] == [] and "(unverified)" not in out["text"]
    assert "2026-0817" in out["text"] and any(
        f["value"] == 93.0 for f in out["figures"]
    )
    bad = agent.finish(
        "Invoice 2026-0817 has a line of CHF 94.00.", led, {}, ["explain"]
    )
    assert bad["unverified_numbers"] == ["CHF 94.00"] and "(unverified)" in bad["text"]




def test_work_80_percent_is_worded_clearly(monkeypatch):
    r = ask(monkeypatch, "Could I work 80 % once Lina starts school?")
    t = plain(r["text"])
    assert (
        "From 60 % to 80 %" in t
        and "3'002.12" in t
        and "4'002.83" in t
        and "1'000.71 more" in t
    )
    assert (
        "payslip" in t
        and "Taxes and extra costs such as childcare are not included" in t
    )
    assert (
        "room" not in t.lower()
        and r["advisor_suggested"]
        and r["unverified_numbers"] == []
    )




def test_ocr_warm_up_sends_one_small_image(monkeypatch):
    calls = []

    async def fake(name, data):
        calls.append((name, len(data)))
        return ""

    monkeypatch.setattr(main, "run_ocr", fake)
    assert asyncio.run(main.warm_ocr(attempts=2, pause=0)) is True
    assert calls and calls[0][0].endswith(".png") and calls[0][1] < 5000


def test_ocr_warm_up_retries_while_the_service_starts(monkeypatch):
    calls = []

    async def flaky(name, data):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("starting")
        return ""

    monkeypatch.setattr(main, "run_ocr", flaky)
    assert asyncio.run(main.warm_ocr(attempts=5, pause=0)) is True and len(calls) == 3


def test_payment_labels_are_cut_at_word_boundaries_never_inside_brackets():
    from app import payday

    assert payday.point_label("Zahnarztpraxis Neuwiesen: Rechnung Nr. 2026-0817 Lina (CHF 420.00) + Mahngebühr CHF 20.00") == "Zahnarztpraxis Neuwiesen: Rechnung Nr. 2026-0817 Lina"
    assert payday.point_label("Ratenwerk Finanz AG: Ratenvertrag RW-2025-48817, Rate 21/24") == "Ratenwerk Finanz AG: Ratenvertrag RW-2025-48817, Rate 21/24"
    long = payday.point_label("Stadt Winterthur, Betreuung Schule: Hort und Mittagstisch Dezember 2026 inklusive Ferienbetreuung und mehr")
    assert long.endswith(("Dezember", "2026", "inklusive")) and not long.endswith(("Ferien", "(CHF"))
