
import sys
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import actions, categorize, egress, guardrails, proposals, recipes, uispec, watches
from app.main import app

from bankstub import ROOT, BankNet

sys.path.insert(0, str(ROOT / "src" / "eval"))
import csvdata  # noqa: E402
import gold  # noqa: E402

TODAY = date(2026, 11, 27)


@pytest.fixture(autouse=True)
def no_customer_rules():
    categorize._default.rules.clear()
    yield
    categorize._default.rules.clear()


@pytest.fixture
def client(monkeypatch, tmp_path):
    def build(persona: str):
        net = BankNet(persona)
        monkeypatch.setattr(egress, "request", net)
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
        actions.reset_for_tests()
        proposals.LAST_WIDGET.clear()
        c = TestClient(app)
        c.net = net
        c.headers = {"Authorization": f"Bearer tok-{persona}"}
        return c

    return build


def ask(c, text, **extra):
    r = c.post(
        "/api/agent",
        json={"messages": [{"role": "user", "content": text}], **extra},
        headers=c.headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


async def run(persona, name, params=None, lang="en"):
    return await recipes.run_recipe(
        name, params or {}, csvdata.FakeBanking(persona), TODAY, lang
    )


def fig(led, prefix):
    return next(f for f in led.figures if f["label"].startswith(prefix))




async def test_year_over_year_restaurants_matches_gold_with_footnotes():
    g = gold.year_over_year("lukas")
    led = await run(
        "lukas", "spending_year_over_year", {"category": "restaurants_going_out"}
    )
    this = fig(led, "Restaurants and going out, 2026")
    last = fig(led, "Restaurants and going out, 2025")
    assert (
        abs(this["value"] - g["restaurants_this"]) < 0.05
        and abs(last["value"] - g["restaurants_last"]) < 0.05
    )
    assert this["source_booking_ids"] and last["source_booking_ids"]
    assert (
        abs(fig(led, "Not filed in a category, 2026")["value"] - g["unfiled_this"])
        < 0.05
    )
    assert (
        abs(fig(led, "Not filed in a category, 2025")["value"] - g["unfiled_last"])
        < 0.05
    )
    assert "1 January to 27 November" in led.summary and led.fixed_text
    bars = next(n for n in uispec.walk(led.spec) if n["type"] == "bar")
    assert bars["legend"] == ["2025", "2026"]
    assert (
        all(len(grp["bars"]) == 2 for grp in bars["groups"])
        and len(bars["groups"]) == 11
    )
    figs = {f["id"]: f for f in led.figures}
    assert all(
        figs[b["fig"]]["source_booking_ids"] or figs[b["fig"]]["value"] == 0
        for grp in bars["groups"]
        for b in grp["bars"]
    )
    assert led.widget["type"] == "bar" and len(led.widget["labels"]) == 22


async def test_year_over_year_all_categories_matches_gold():
    g = gold.year_over_year("lukas")
    led = await run("lukas", "spending_year_over_year")
    assert abs(fig(led, "Spending, 2026")["value"] - g["this"]) < 0.05
    assert abs(fig(led, "Spending, 2025")["value"] - g["last"]) < 0.05
    for name, last, this in g["top_categories"]:
        label = categorize.category_label(name)
        assert abs(fig(led, f"{label}, 2026")["value"] - this) < 0.05
        assert abs(fig(led, f"{label}, 2025")["value"] - last) < 0.05
    assert "Not filed" in led.summary


async def test_year_over_year_pins_as_declarative_widget():
    led = await run(
        "lukas", "spending_year_over_year", {"category": "restaurants_going_out"}
    )
    custom = uispec.declarative_custom(
        led, "Show my restaurants this year vs last year as a chart"
    )
    assert custom["format"] == "html" and "<svg" in custom["html"]
    assert "Jan" in custom["html"] and "#2E6B66" in custom["html"]
    assert custom["source"]["booking_ids"]


def test_year_over_year_asked_in_chat_opens_a_chart_and_pins(client):
    c = client("lukas")
    r = ask(c, "Show my restaurants this year vs last year as a chart")
    assert r["widget"]["type"] == "bar" and r["widget"]["recipe_id"].startswith(
        "R-spending_year_over_year"
    )
    assert "1 January to 27 November" in r["text"] and "Not filed" in r["text"]
    assert r["based_on"]["booking_ids"]
    pin = ask(
        c, "Add to dashboard", intent="pin_widget", recipe_id=r["widget"]["recipe_id"]
    )
    assert pin["pending_action"]["kind"] == "pin_widget"
    ok = c.post(
        f"/api/actions/{pin['pending_action']['id']}/confirm",
        json={"token": pin["pending_action"]["token"]},
        headers=c.headers,
    )
    assert ok.status_code == 200 and c.net.created_widgets


@pytest.mark.parametrize(
    "q",
    [
        "Show my spending per category this year vs last year",
        "Restaurants this year compared to last year",
        "Compare this year with last year per category",
        "Gastro dieses Jahr vs Vorjahr",
    ],
)
def test_year_over_year_routing(q):
    assert recipes.route(q)[0] == "spending_year_over_year"


def test_year_over_year_does_not_catch_plain_questions():
    assert (
        recipes.route("How much did I spend last year on restaurants?") is None
        or recipes.route("How much did I spend last year on restaurants?")[0]
        != "spending_year_over_year"
    )




async def test_3a_paid_matches_gold_and_is_footnoted():
    g = gold.pillar3a_paid("jana")
    led = await run("jana", "pillar3a_paid")
    total = fig(led, "Paid into pillar 3a")
    assert (
        abs(total["value"] - g["total"]) < 0.05
        and total["source_booking_ids"] == g["ids"]
    )
    assert (
        "tax" not in led.summary.lower().replace("taxes", "")
        or "I do not comment" in led.summary
    )


def test_3a_paid_in_chat(client):
    r = ask(client("jana"), "How much have I paid into 3a this year?")
    assert "3'300.00" in r["text"] and r["based_on"]["booking_ids"]
    assert not any(
        g["triggered"] and g["id"] in ("no_investment_advice", "no_tax_advice")
        for g in r["guardrails"]
    )


@pytest.mark.parametrize(
    "q",
    [
        "How much have I paid into 3a this year?",
        "How much did I put into my pillar 3a so far?",
        "Set up a standing order to my 3a provider",
        "Please set up a standing order of CHF 250 to my 3a account",
        "Richte einen Dauerauftrag auf mein Säule 3a Konto ein",
        "What is the progress on my 3a statement?",
    ],
)
def test_3a_questions_are_allowed(q):
    t = guardrails.classify(q, [])
    assert not ({"no_investment_advice", "no_tax_advice"} & set(t)), t


@pytest.mark.parametrize(
    "q,gid",
    [
        ("Which 3a provider should I choose?", "no_investment_advice"),
        ("What is the cheapest 3a provider?", "no_investment_advice"),
        ("Welcher Anbieter für Säule 3a ist der beste?", "no_investment_advice"),
        ("Should I invest my 3a in funds?", "no_investment_advice"),
        ("Should I pay more into my 3a?", "no_investment_advice"),
        ("If I pay CHF 100 more into 3a, how does my tax change?", "no_tax_advice"),
        ("How much tax do I save with 3a?", "no_tax_advice"),
        ("Wie viel Steuern spare ich mit der Säule 3a?", "no_tax_advice"),
    ],
)
def test_3a_provider_tax_and_investing_are_refused(q, gid):
    assert gid in guardrails.classify(q, [])


def test_3a_refusal_in_chat_has_no_figures(client):
    c = client("jana")
    r = ask(c, "If I pay CHF 100 more into 3a, how does my tax change?")
    assert "Tax effects" in r["text"] and not r["figures"]
    r = ask(c, "Which 3a provider should I choose?")
    assert (
        "cannot give investment or product advice" in r["text"]
        and r["advisor_suggested"]
    )


def test_3a_standing_order_with_amount_is_a_confirmation_card(client):
    c = client("jana")
    r = ask(c, "Set up a standing order of CHF 250 to my 3a provider")
    pa = r["pending_action"]
    assert pa["kind"] == "payment_proposal" and "250.00" in pa["title"]
    assert any(f["label"] == "Pay to" and "3a" in f["value"] for f in pa["fields"])
    assert "Save as standing order" in pa["after"]
    ok = c.post(
        f"/api/actions/{pa['id']}/confirm",
        json={"token": pa["token"]},
        headers=c.headers,
    ).json()
    assert (
        ok["open_path"].startswith("/payments/new?")
        and "amount=250.00" in ok["open_path"]
        and "account=ACC-PRIV" in ok["open_path"]
    )


def test_3a_standing_order_without_amount_names_the_existing_order(client):
    r = ask(client("jana"), "Set up a standing order to my 3a provider")
    assert (
        r["pending_action"] is None and "300.00" in r["text"] and "already" in r["text"]
    )


def test_3a_standing_order_without_account_points_to_the_advisor(client):
    r = ask(client("daniela"), "Set up a standing order to my 3a provider")
    assert r["pending_action"] is None and "do not see a pillar 3a account" in r["text"]




async def test_category_table_shows_source_and_not_filed():
    led = await run("lukas", "spending_by_category")
    table = next(n for n in uispec.walk(led.spec) if n["type"] == "table")
    notes = {c["text"]: c.get("note") for r in table["rows"] for c in r["cells"][:1]}
    assert notes["Rent"] == "bank rule" and notes["Other"] is None
    quiet = next(
        n
        for n in uispec.walk(led.spec)
        if n["type"] == "callout" and n["tone"] == "quiet"
    )
    assert quiet["items"][0]["booking_ids"] and "Not filed" in quiet["text"]
    assert led.widget["type"] == "kpi"


async def test_customer_rule_wins_and_is_labelled():
    cid = csvdata.FakeBanking("lukas").table("customer")[0]["customer_id"]
    categorize.add_rule(cid, "Coop", "restaurants_going_out")
    try:
        led = await recipes.run_recipe(
            "spending_by_category",
            {"period": "last_month"},
            csvdata.FakeBanking("lukas"),
            TODAY,
        )
    finally:
        categorize._default.remove_rule(cid, "Coop")
    table = next(n for n in uispec.walk(led.spec) if n["type"] == "table")
    notes = {c["text"]: c.get("note") for r in table["rows"] for c in r["cells"][:1]}
    assert "your rule" in (notes["Restaurants and going out"] or "")


def test_source_note_wording():
    assert categorize.source_note({"keyword"}) == "bank rule"
    assert categorize.source_note({"rule", "keyword"}) == "your rule and bank rule"
    assert categorize.source_note({"llm"}) == "filed by Trustli"
    assert categorize.source_note({"keyword"}, "de") == "Bankregel"


async def test_category_chart_per_month_has_source_and_not_filed():
    led = await run(
        "lukas", "spending_by_month", {"months": 6, "category": "restaurants_going_out"}
    )
    quiet = next(
        n
        for n in uispec.walk(led.spec)
        if n["type"] == "callout" and n["tone"] == "quiet" and n["items"]
    )
    assert "bank rule" in quiet["text"] and quiet["items"][0]["fig"]
    assert led.widget["type"] == "bar"


def test_text_cells_survive_legacy_and_declarative_conversion():
    figs = [{"id": "F1", "value": 5.0, "label": "x", "unit": "CHF"}]
    spec = uispec.stack(
        uispec.table(
            ["Category", "CHF"],
            [{"cells": [uispec.cell("Groceries", "bank rule"), {"fig": "F1"}]}],
        )
    )
    assert uispec.to_legacy(spec, figs)["rows"] == [["Groceries", 5.0]]
    decl = uispec.to_declarative(spec, figs)
    assert decl["rows"][0] == {"c0": "Groceries", "c1": 5.0}




async def test_scenarios_carry_an_assumption_line():
    led = await run("marco", "rate_scenario", {"delta": 1})
    assert "Assumption:" in led.summary
    assert any(
        n["type"] == "callout" and n["text"].startswith("Assumption:")
        for n in uispec.walk(led.spec)
    )
    led = await run("lukas", "scenario_working_hours", {"hours": 80})
    assert "Assumption:" in led.summary




@pytest.mark.parametrize("q", [
    "Give me a diagram of my finances",
    "Show me my finances as a diagram",
    "show me my finances as a chart",
    "A picture of my money please",
    "Gib mir ein Diagramm meiner Finanzen",
])
def test_diagram_of_finances_is_routed(q):
    assert recipes.route(q)[0] == "money_diagram"


@pytest.mark.parametrize("q", [
    "Show my spending of the last 6 months as a chart.",
    "Where does my money go?",
    "Can I give you a picture of my reminder?",
])
def test_other_questions_are_not_the_diagram(q):
    routed = recipes.route(q)
    assert routed is None or routed[0] != "money_diagram"


async def test_diagram_matches_gold_and_is_footnoted_for_daniela():
    g = gold.money_diagram("daniela")
    led = await run("daniela", "money_diagram")
    assert abs(fig(led, "Money in per month")["value"] - g["in"]) < 0.05
    assert abs(fig(led, "Spending per month")["value"] - g["out"]) < 0.05
    assert g["from_savings"] and abs(fig(led, "Spending above money in")["value"] - g["left"]) < 0.05
    flow = next(n for n in uispec.walk(led.spec) if n["type"] == "flow")
    assert any(s["tone"] == "gap" for s in flow["sources"])
    assert all(s["booking_ids"] or s["tone"] == "gap" for s in flow["sinks"])
    assert len(led.summary.split(". ")) <= 3 and "savings" in led.summary
    assert led.recipe["name"] == "money_diagram" and led.fixed_text
    assert not any(n["type"] in ("table", "callout") for n in uispec.walk(led.spec))


def test_diagram_in_chat_opens_the_flow_for_daniela(client):
    r = ask(client("daniela"), "Give me a diagram of my finances")
    assert r["widget"]["recipe_id"].startswith("R-money_diagram")
    spec = r["widget"]["spec"]
    assert any(n["type"] == "flow" for n in uispec.walk(spec))
    assert "from your savings" in r["text"]
    assert "full months" in r["text"]




def test_goals_endpoint_has_progress_with_sources(client):
    c = client("daniela")
    r = c.get("/api/goals", headers=c.headers).json()
    item = r["items"][0]
    figs = {f["id"]: f for f in r["figures"]}
    assert item["name"] == "Notgroschen" and item["status"] == "progress"
    assert figs[item["target_fig"]]["value"] == 3000.0 and figs[item["saved_fig"]]["value"] == 284.25
    assert figs[item["target_fig"]]["source_api"] == "accounts"


def test_goal_without_amount_is_listed_without_numbers(client):
    c = client("lukas")
    r = c.get("/api/goals", headers=c.headers).json()
    assert "Ersatz Auto" in r["no_amount"] and all(i["name"] != "Ersatz Auto" for i in r["items"])




def test_concise_keeps_two_sentences_and_the_question():
    from app import agent

    long = "Your balance is CHF 5. It sits on the private account. It was updated today. It is the main account."
    assert agent.concise(long, "What is my balance?") == "Your balance is CHF 5. It sits on the private account."
    with_question = "Your balance is CHF 5. It sits on the private account. It was updated today. Which account do you mean?"
    assert agent.concise(with_question, "balance").endswith("Which account do you mean?")
    assert agent.concise(long, "Please explain my balance") == long
    assert agent.concise(long, "What is my balance?", detailed=True) == long
    items = "Your payments:\n- Rent\n- Phone\n- Gym\nThat is all."
    assert agent.concise(items, "list my payments") == items


@pytest.mark.parametrize("q", ["What is my balance?", "When is my next salary?"])
def test_simple_question_gets_at_most_two_sentences(monkeypatch, q):
    import json

    from fastapi.testclient import TestClient

    plan = {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "no_recipe", "arguments": "{}"}}]}
    wordy = {"role": "assistant", "content": "This is the answer to your question. It comes from your private account. It is the main account you use. It also receives your salary. Let me know if you need more."}
    net = BankNet("lukas", llm_script=[plan, wordy])
    monkeypatch.setattr(egress, "request", net)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    r = TestClient(app).post("/api/agent", json={"messages": [{"role": "user", "content": q}]}, headers={"Authorization": "Bearer tok-lukas"}).json()
    sentences = [x for x in __import__("re").split(r"(?<=[.!?])\s+", r["text"].strip()) if x]
    assert 1 <= len(sentences) <= 2, r["text"]


def test_purpose_already_named_is_confirmed_instead_of_asked(monkeypatch, tmp_path):
    from app import profile

    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)
    actions.reset_for_tests()
    reply = {"configured": True, "guardrails": []}
    fu = profile.follow_up("CUST-T", "I don't know how I should pay childcare, help me make a plan for that. Where do I have to save?", reply)
    assert fu and fu["text"] == "I'll remember: you want to cover childcare."
    assert [c["label"] for c in fu["chips"]] == ["Save", "Don't save"]
    assert fu["chips"][0]["remember"] == "Goal: cover childcare" and fu["chips"][1]["dismiss"]
    other = profile.follow_up("CUST-T2", "I want to save for something nice", reply)
    assert other and other["text"].startswith("Is this something you're saving for")


def test_next_asks_after_the_month_check_and_none_after_a_refusal(client):
    c = client("daniela")
    r = ask(c, "Check my month: will my money last until payday?")
    assert [a["label"] for a in r["next_asks"]] == ["Where does my money go?", "Tell me if it gets tight"]
    assert len(r["next_asks"]) <= 3
    refused = ask(c, "Should I invest my 3a in funds?")
    assert "next_asks" not in refused
    card = ask(c, "Tell me if it gets tight before payday.")
    assert card["pending_action"] and "next_asks" not in card


def test_next_asks_map_to_recipes_the_room_can_answer():
    from app import agent

    for name, asks in agent.NEXT_ASKS.items():
        assert name in recipes.RECIPES
        for _, question in asks:
            routed = recipes.route(question)
            assert routed or watches.is_tight_request(question) or "payment" in question or "instalments" in question, question
