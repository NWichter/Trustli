
import re

from fastapi.testclient import TestClient

from app.main import app
from app import discuss, egress, guardrails, refine  # noqa: E402

from bankstub import BankNet


def client(monkeypatch, persona="daniela"):
    monkeypatch.setattr(egress, "request", BankNet(persona))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    discuss.ACTIVE.clear()
    refine.LAST_CHART.clear()
    c = TestClient(app)
    h = {"Authorization": f"Bearer tok-{persona}"}

    def ask(messages, **extra):
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        r = c.post("/api/agent", json={"messages": messages, **extra}, headers=h)
        assert r.status_code == 200, r.text
        return r.json()

    return ask


def chart_of(out):
    spec = out["widget"]["spec"]
    return refine.primary_chart(spec)


def refine_step(ask, rid, text):
    return ask(text, intent="refine_chart", recipe_id=rid)


def test_another_chart_format_switches_the_type(monkeypatch):
    ask = client(monkeypatch)
    first = ask("Give me a diagram of my finances")
    assert chart_of(first)["type"] == "flow"
    out = refine_step(ask, first["widget"]["recipe_id"], "Refine the chart: make it another chart format")
    assert chart_of(out)["type"] in ("bar", "line", "donut")
    assert out["receipt"]["tools"][-1]["name"] == "recipe:refined_chart"
    assert "came in per month" not in out["text"] and out["unverified_numbers"] == []
    line = refine_step(ask, out["widget"]["recipe_id"], "as a line chart")
    assert chart_of(line)["type"] == "line"


def test_typed_refine_uses_the_last_chart(monkeypatch):
    ask = client(monkeypatch)
    ask("Show my spending of the last 6 months as a chart.")
    out = ask("Refine the chart: show it as a donut")
    assert chart_of(out)["type"] == "donut"


def test_period_change_recomputes(monkeypatch):
    ask = client(monkeypatch)
    first = ask("Show my spending of the last 6 months as a chart.")
    assert len(chart_of(first)["series"]) == 6
    out = refine_step(ask, first["widget"]["recipe_id"], "Refine the chart: last 12 months")
    assert len(chart_of(out)["series"]) == 12 and "twelve" in out["text"]


def test_filter_to_one_category(monkeypatch):
    ask = client(monkeypatch)
    first = ask("Show my spending of the last 6 months as a chart.")
    out = refine_step(ask, first["widget"]["recipe_id"], "Refine the chart: only groceries")
    labels = [f["label"] for f in out["figures"] if f["label"].startswith("Spending")]
    assert labels and all("Groceries" in lab for lab in labels)


def test_what_if_food_2000_is_a_marked_scenario(monkeypatch):
    ask = client(monkeypatch)
    first = ask("Give me a diagram of my finances")
    out = refine_step(ask, first["widget"]["recipe_id"], "Refine the chart: please make food 2000.-")
    figs = {f["label"]: f for f in out["figures"]}
    mine = figs["Your assumption: Food per month"]
    assert mine["value"] == 2000.0 and not mine["source_booking_ids"]
    actual = next(f for lab, f in figs.items() if lab.startswith("Food per month (average"))
    assert actual["source_booking_ids"]
    chart = chart_of(out)
    food = next(g for g in chart["groups"] if g["label"] == "Food")
    assert [b.get("scenario", False) for b in food["bars"]] == [False, True]
    assert "your assumption" in out["text"] and out["unverified_numbers"] == []
    scen = next(f for lab, f in figs.items() if "with your assumption" in lab and lab.startswith(("Left", "Short")))
    base = next(f for lab, f in figs.items() if lab.startswith(("Left per month (average", "Short per month (average")))
    shift = 2000.0 - actual["value"]
    signed = lambda f: -f["value"] if f["label"].startswith("Short") else f["value"]  # noqa: E731
    assert abs(signed(base) - shift - signed(scen)) < 0.02
    again = refine_step(ask, out["widget"]["recipe_id"], "switch to line")
    assert chart_of(again).get("view") == "line" and "Your assumption: Food per month" in {f["label"] for f in again["figures"]}


def test_refine_without_chart_falls_through(monkeypatch):
    ask = client(monkeypatch)
    out = ask("Refine the chart: only groceries")
    assert "refined_chart" not in str(out["receipt"]["tools"])


QUESTIONS = [
    "I feel I never have enough money, what can I do?",
    "Let's talk about whether I can afford a holiday next year",
    "Explain how SARON works for me",
]


def test_discussion_is_grounded_and_footnoted(monkeypatch):
    for persona in ("daniela", "marco"):
        ask = client(monkeypatch, persona)
        for q in QUESTIONS:
            out = ask(q)
            assert out["receipt"]["tools"][0]["name"] == "discussion", q
            assert out["unverified_numbers"] == []
            text = re.sub(r"\[F\d+\]", "", out["text"])
            for num in re.findall(r"CHF\s[\d'.]+", text):
                assert num, q
            cited = re.findall(r"CHF [\d'.]+ \[F(\d+)\]", out["text"])
            bare = re.findall(r"CHF [\d'.]*\d(?![\d'.]| \[F)", out["text"])
            assert cited and not bare, out["text"]
            assert 1 <= len(out.get("next_asks", [])) <= 2
            assert not guardrails.check_output(out["text"])
            assert not re.search(r"\b(I recommend|you should invest|tax)\b", out["text"], re.I)
            assert len(re.findall(r"[.!?](\s|$)", out["text"])) <= 4


def test_discussion_keeps_the_topic_across_turns(monkeypatch):
    ask = client(monkeypatch, "marco")
    msgs = [{"role": "user", "content": "Explain how SARON works for me"}]
    first = ask(msgs)
    assert first["text"].rstrip().endswith("?")
    msgs += [{"role": "assistant", "content": first["text"]}, {"role": "user", "content": "mostly the costs"}]
    out = ask(msgs)
    assert out["receipt"]["tools"][0]["name"] == "discussion"
    assert out["next_asks"][0]["ask"].startswith("What does my mortgage cost")


def test_concrete_questions_stay_analyses(monkeypatch):
    ask = client(monkeypatch)
    for q in ("Where does my money go?", "Check my month: will my money last until payday?"):
        out = ask(q)
        assert out["receipt"]["tools"][0]["name"] != "discussion", q


def test_investment_question_is_still_refused(monkeypatch):
    ask = client(monkeypatch, "marco")
    out = ask("Let's talk about which fund I should invest in")
    assert any(g["id"] == "no_investment_advice" and g["triggered"] for g in out["guardrails"])


def test_a_new_question_ends_the_discussion(monkeypatch):
    ask = client(monkeypatch)
    msgs = [{"role": "user", "content": "I feel I never have enough money, what can I do?"}]
    first = ask(msgs)
    assert first["text"].rstrip().endswith("?")
    for q in ("Give me a diagram of my finances", "Where does my money go?", "Show my spending of the last 6 months as a chart."):
        out = ask(msgs + [{"role": "assistant", "content": first["text"]}, {"role": "user", "content": q}])
        assert out["receipt"]["tools"][0]["name"] != "discussion", q
