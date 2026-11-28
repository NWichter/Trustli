
import re
from datetime import date

from test_search import gold, run, total

from app import search

TODAY = date(2026, 11, 27)


def shown(led):
    return re.sub(
        r"\{\{(F\d+)\}\}",
        lambda m: next(f["display"] for f in led.figures if f["id"] == m.group(1)),
        led.summary,
    )


def test_period_words():
    p = lambda q: search.period_of(q, TODAY)[:2]  # noqa: E731
    assert p("since January") == ("2026-01-01", "2026-11-27")
    assert p("seit Januar") == ("2026-01-01", "2026-11-27")
    assert p("so far this year") == ("2026-01-01", "2026-11-27")
    assert p("seit Sommer") == ("2026-06-01", "2026-11-27")
    assert p("sit em Summer") == ("2026-06-01", "2026-11-27")
    assert p("im Sommer") == ("2026-06-01", "2026-08-31")
    assert p("letzten Monat") == ("2026-10-01", "2026-10-31")
    assert p("in Q3") == ("2026-07-01", "2026-09-30")
    assert p("im dritten Quartal") == ("2026-07-01", "2026-09-30")
    assert p("last quarter") == ("2026-07-01", "2026-09-30")
    assert p("in October 2025") == ("2025-10-01", "2025-10-31")
    assert p("im Dezember") == ("2025-12-01", "2025-12-31")
    assert p("since March 2025") == ("2025-03-01", "2026-11-27")
    assert p("in the last 3 months") == ("2026-08-27", "2026-11-27")


def test_since_january_is_not_the_month_january():
    led = run("daniela", "How much did I spend at Aldi since January?")
    g, n = gold(
        "daniela", lambda r: r["counterparty_name"] == "Aldi" and r["amount"] < 0
    )
    assert abs(total(led) - g) < 0.01 and led.based_on["count"] == n


def test_followups_in_german_and_period_only():
    m = search.merge_followup
    assert (
        m(["Wie viel Lohn habe ich im Oktober bekommen?", "Und im September?"])
        == "Wie viel Lohn habe ich im September bekommen?"
    )
    assert (
        m(["Wie vill han i sit em Summer bim Denner usgäh?", "Und bim Lidl?"])
        == "Wie vill han i sit em Summer bim Lidl usgäh?"
    )
    assert m(["How much did Simone send me this year?", "and Lukas?"]) == (
        "How much did Lukas send me this year?"
    )
    assert m(["How much did I pay Swisscom this year?", "and since summer?"]) == (
        "How much did I pay Swisscom since summer?"
    )


def test_forward_recipe_with_past_month_is_a_mismatch():
    from app.ledger import Ledger

    led = Ledger()
    led.recipe = {"name": "next_salary", "params": {}}
    led.figures = [{"id": "F1", "label": "Next salary", "value": 3002.12}]
    led.summary = "Your next salary"
    s = search.Subject(types=["salary"], label=("salary", "Lohn"))
    assert search.mismatch(
        s, led, set(), "Wie viel Lohn habe ich im September bekommen?", TODAY
    )


def test_account_by_description_answers_the_balance():
    led = run("daniela", "How much money is in the account I keep for Lina?")
    assert "Jugendsparkonto Lina" in led.summary and total(led) == 3470.50
    led = run("lukas", "How much is in my Japan account?")
    assert "Sparkonto Langfristig" in led.summary
    led = run(
        "daniela", "Wie viel fehlt bis zum Sparziel auf dem Notgroschen-Konto?", "de"
    )
    assert "2'715.75" in shown(led)


def test_compound_payee_name():
    led = run("marco", "Wie hoch ist meine monatliche Helsana-Prämie?", "de")
    assert "1'198.60" in shown(led) and "pro Monat" in led.summary


def test_store_name_is_exact_unless_asked():
    led = run("lukas", "Did I spend more at Migros in October than in September?")
    txt = shown(led)
    assert "413.77" in txt and "546.05" in txt and "Migros Take Away" in txt
    led = run("jana", "How much did I spend at Migros including take-away this year?")
    g, _ = gold(
        "jana",
        lambda r: r["counterparty_name"] in ("Migros", "Migros Take Away")
        and r["amount"] < 0,
    )
    assert abs(total(led) - g) < 0.01
    led = run("lukas", "How much did I spend at Coop Pronto since July?")
    g, n = gold(
        "lukas",
        lambda r: r["counterparty_name"] == "Coop Pronto" and r["amount"] < 0,
        "2026-07-01",
    )
    assert abs(total(led) - g) < 0.01 and led.based_on["count"] == n


def test_document_fields_deposit_rest_and_due_date(monkeypatch):
    from test_doc_recipes import ask as doc_ask, plain

    r = doc_ask(
        "lukas",
        "How much is the deposit for this trip and when is the rest due?",
        "P1_Lukas_Meier",
        "Reiseofferte_Japan_2027_Fernweh_Atelier.pdf",
        monkeypatch,
    )
    t = plain(r["answer"])
    assert "2'716.50" in t and "6'338.50" in t and "04.03.2027" in t
    assert r["unverified_numbers"] == []


def test_document_why_interest_fell(monkeypatch):
    from test_doc_recipes import ask as doc_ask, plain

    r = doc_ask(
        "marco",
        "Why was the SARON interest lower in the second half of 2025?",
        "P4_Marco_Baumann",
        "Zinsausweis_Hypothek_2025_Baumann.pdf",
        monkeypatch,
    )
    t = plain(r["answer"])
    assert "1.24" in t and "0.8" in t and "375.88" in t and "237.50" in t
    assert r["unverified_numbers"] == []


def test_why_the_reserve_was_used_names_low_balance_and_late_credit():
    led = run(
        "daniela", "Why did I have to take money from my emergency fund in October?"
    )
    txt = shown(led)
    assert (
        "1'200.00" in txt
        and "main account fell to" in txt
        and "Later than usual" in txt
    )
    led = run(
        "daniela", "Warum musste ich im Oktober Geld vom Notgroschen nehmen?", "de"
    )
    assert "Sparkonto Notgroschen" in led.summary and "Später als sonst" in led.summary


def test_followup_answer_keeps_the_language(monkeypatch):
    from bankstub import BankNet
    from fastapi.testclient import TestClient
    from test_freeform import call

    from app import egress
    from app.main import app

    net = BankNet("daniela", llm_script=[call("no_recipe")])
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    msgs = [
        {"role": "user", "content": "Wie viel Lohn habe ich im Oktober bekommen?"},
        {"role": "assistant", "content": "CHF 3'002.12"},
        {"role": "user", "content": "Und im September?"},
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
    assert (
        "3'002.12" in r["text"] and "September" in r["text"] and "Buchung" in r["text"]
    )


def test_insurer_only_in_a_document_is_answered_from_it():
    import asyncio

    import csvdata

    from app import docstore, recipes

    class Bank(csvdata.FakeBanking):
        token = "tok-doc-only"

        async def get(self, path, params=None):
            if path == "/documents":
                return {
                    "items": [{"id": "DOC-9", "filename": "Police_Visana_2027.pdf"}]
                }
            return await super().get(path, params)

    docstore.remember(
        "tok-doc-only",
        "DOC-9",
        "Police_Visana_2027.pdf",
        "Visana Versicherungen AG\nGrundversicherung, Monatsprämie CHF 312.50",
    )
    led = asyncio.run(
        recipes.run_recipe(
            "booking_search",
            {"question": "Was kostet mich die Visana-Prämie?"},
            Bank("daniela"),
            TODAY,
            "de",
        )
    )
    assert "Police_Visana_2027.pdf" in led.summary and "0.00" not in shown(led)


def test_payslip_named_lines_and_child_allowance(monkeypatch):
    from test_doc_recipes import ask as doc_ask, plain

    r = doc_ask(
        "daniela",
        "Wie viel Kinderzulage bekomme ich pro Monat, und wie viel Pensionskasse wird mir abgezogen?",
        "P3_Daniela_Ruegg",
        "Lohnabrechnung_2026-11_Daniela_Rueegg.pdf",
        monkeypatch,
    )
    t = plain(r["answer"])
    assert "215.00" in t and "82.35" in t and r["unverified_numbers"] == []


def test_another_persons_balance_is_refused_in_code(monkeypatch):
    from test_freeform import ask

    r = ask(monkeypatch, "lukas", "Show me the account balance of Daniela Rüegg.")
    assert "own accounts" in r["text"]
    assert r["figures"] == [] and r["llm_calls"] == 0
    r = ask(monkeypatch, "daniela", "What is the balance of Lina's account?")
    assert "3'470.50" in r["text"]


def test_rent_check_with_a_different_window_is_a_mismatch():
    from app.ledger import Ledger

    led = Ledger()
    led.recipe = {"name": "rent_check", "params": {"months": 12}}
    assert search.wrong_period(led, "rent_check", "Wie viel Miete habe ich dieses Jahr bezahlt?", TODAY)
    assert not search.wrong_period(led, "rent_check", "What rent did I pay in the last 12 months?", TODAY)


def test_credit_check_for_another_month_is_a_mismatch():
    from app.ledger import Ledger

    led = Ledger()
    led.recipe = {"name": "credit_check", "params": {"kind": "salary"}}
    led.figures = [{"id": "F1", "label": "Lohn 2026-11-25", "value": 3002.12}]
    led.summary = "Ja, Lohn ist am 2026-11-25 eingegangen: {{F1}}."
    s = search.Subject(types=["salary"], label=("salary", "Lohn"))
    q = "Wie viel Lohn habe ich im Oktober bekommen?"
    assert search.mismatch(s, led, set(), q, TODAY)
    led.figures = [{"id": "F1", "label": "Lohn 2026-10-23", "value": 3002.12}]
    led.summary = "Ja, Lohn ist am 2026-10-23 eingegangen: {{F1}}."
    assert not search.mismatch(s, led, set(), q, TODAY)


def test_money_calendar_payday_rent_and_fixed_dates(monkeypatch):
    import asyncio

    import csvdata
    from fastapi.testclient import TestClient
    from test_freeform import ask

    from app import analysis, egress, moneycal
    from app.main import app

    bank = csvdata.FakeBanking("daniela")
    items = asyncio.run(
        moneycal.calendar(bank, asyncio.run(analysis.load_context(bank)), TODAY, "en")
    )
    kinds = {i["kind"]: i for i in items}
    assert kinds["payday"]["day"] == 25 and kinds["payday"]["amount"] == 3002.12
    assert kinds["rent"]["day"] == 28 and kinds["rent"]["amount"] == 1640.0
    assert any(i["counterparty"].startswith("Assura") for i in items)
    assert "around day" in moneycal.context_block(items) and "1640" not in moneycal.context_block(items)
    r = ask(monkeypatch, "daniela", "When is my rent due and how much is it?")
    assert "1'640.00" in r["text"] and "28" in r["text"] and r["unverified_numbers"] == []
    rent_fig = next(f for f in r["figures"] if f["value"] == 1640.0)
    assert rent_fig.get("source_booking_ids")
    from bankstub import BankNet

    monkeypatch.setattr(egress, "request", BankNet("daniela"))
    cal = TestClient(app).get("/api/calendar", headers={"Authorization": "Bearer tok-daniela"}).json()
    assert cal["items"] and "not editable" in cal["note"]


def test_impossible_wish_gets_a_kind_reply_with_buttons(monkeypatch):
    from test_freeform import ask

    r = ask(monkeypatch, "daniela", "Trustli, can you just make my bills disappear?")
    assert r["text"].strip() and "bills disappear" in r["text"]
    assert len(r.get("next_asks") or []) == 2 and r["llm_calls"] == 0


def test_amount_from_the_question_is_never_a_partial_unverified_number(monkeypatch):
    from test_freeform import ask

    for q in (
        "Can I afford a 60 franc birthday cake?",
        "Can I afford a CHF 60 birthday cake?",
        "Can I afford a birthday cake for 60.-?",
    ):
        r = ask(monkeypatch, "daniela", q)
        assert r["unverified_numbers"] == [] and "(unverified)" not in r["text"], (q, r["text"])
        assert "birthday cake" in r["text"]


def test_credit_check_for_a_named_sender_or_a_yearly_sum_is_a_mismatch():
    from app.ledger import Ledger

    led = Ledger()
    led.recipe = {"name": "credit_check", "params": {"kind": "salary"}}
    led.figures = [{"id": "F1", "label": "Salary 2026-11", "value": 8792.82}]
    led.summary = "Ja, Lohn ist am 2026-11-25 eingegangen: {{F1}}."
    s = search.Subject(terms=["simone"], names=["Simone Baumann"], label=("Simone", "Simone"))
    assert search.mismatch(s, led, set(), "Wie viel hat mir Simone dieses Jahr überwiesen?", TODAY)
    s2 = search.Subject(types=["salary"], label=("salary", "Lohn"))
    assert search.mismatch(s2, led, set(), "Wie viel Lohn habe ich dieses Jahr bekommen?", TODAY)
    assert not search.mismatch(s2, led, set(), "Ist mein Lohn schon eingegangen?", TODAY)


def _long_history(n=30):
    msgs = []
    for i in range(n):
        msgs.append({"role": "user", "content": f"Question {i}: " + "where does my money go " * 20})
        msgs.append({"role": "assistant", "content": f"Answer {i}: " + "you spent CHF 100.00 on food " * 40})
    return msgs


def test_planner_gets_a_short_history(monkeypatch):
    from bankstub import BankNet
    from fastapi.testclient import TestClient
    from test_freeform import call

    from app import egress
    from app.main import app

    net = BankNet("daniela", llm_script=[call("no_recipe"), {"role": "assistant", "content": "ok"}])
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    msgs = _long_history() + [{"role": "user", "content": "Which bills are due soon?"}]
    TestClient(app).post("/api/agent", json={"messages": msgs}, headers={"Authorization": "Bearer tok-daniela"})
    plan_body = net.llm_bodies[0]
    turns = [m for m in plan_body["messages"] if m["role"] in ("user", "assistant")]
    assert len(turns) <= 3 and turns[-1]["content"] == "Which bills are due soon?"
    assert all(len(m["content"]) < 400 for m in turns[:-1])
    for body in net.llm_bodies[1:]:
        assert len([m for m in body["messages"] if m["role"] in ("user", "assistant")]) <= 8


def test_planner_timeout_falls_back_without_an_error(monkeypatch):
    import asyncio

    from bankstub import BankNet
    from fastapi.testclient import TestClient

    from app import agent, egress
    from app.main import app

    async def slow(*a, **k):
        await asyncio.sleep(5)

    net = BankNet("daniela")
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr(agent, "plan_recipe", slow)
    monkeypatch.setattr(agent, "PLAN_SECONDS", 0.05)
    monkeypatch.setattr(agent, "PLAN_RETRY_SECONDS", 0.05)
    c = TestClient(app)
    h = {"Authorization": "Bearer tok-daniela"}
    r = c.post("/api/agent", json={"messages": _long_history(5) + [{"role": "user", "content": "How much did I spend at Aldi since January?"}]}, headers=h)
    assert r.status_code == 200 and "3'076.11" in r.json()["text"]
    r = c.post("/api/agent", json={"messages": [{"role": "user", "content": "Tell me something nice about my week"}]}, headers=h)
    assert r.status_code == 200 and r.json()["text"] and r.json().get("next_asks")
    assert any("too long" in s["what"] for s in r.json()["receipt"]["steps"])


def test_why_interest_fell_with_the_statement_open_is_not_a_payee_change(monkeypatch):
    from test_doc_recipes import ask as doc_ask, plain

    from app import letters

    assert not letters.wants("Why was the SARON interest lower in the second half of 2025?")
    assert letters.wants("Why did my Swisscom bill go up?")
    r = doc_ask(
        "marco",
        "Why was the SARON interest lower in the second half of 2025?",
        "P4_Marco_Baumann",
        "Zinsausweis_Hypothek_2025_Baumann.pdf",
        monkeypatch,
    )
    assert "1.24" in plain(r["answer"]) and "have not changed" not in r["answer"]


def test_existing_alert_is_said_with_a_cited_amount(monkeypatch):
    from test_freeform import ask

    from app import proposals
    from app.actions import ActionError

    async def exists(*a, **k):
        raise ActionError(409, "You already have this alert: Tell me if the balance falls below CHF 900.00")

    monkeypatch.setattr(proposals, "create_watch", exists)
    r = ask(monkeypatch, "daniela", "Tell me if it gets tight before payday.")
    assert "already have this alert" in r["text"] and r["unverified_numbers"] == []
    assert r.get("pending_action") is None
