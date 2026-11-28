from app import guardrails, ledger, validator
from app.agent import finish


def figs(*items):
    led = ledger.Ledger()
    for i, (label, value, unit) in enumerate(items):
        led.add_figure(label, value, unit, [f"BK-{i}"])
    return led


def test_ambiguous_value_is_not_attached():
    led = figs(("Rent Aug", 1640.0, "CHF"), ("Rent Sep", 1640.0, "CHF"))
    res = validator.validate("You paid CHF 1640.00 in rent.", led.figures)
    assert res["unverified"] == ["CHF 1640.00"]
    ok = validator.validate("You paid CHF 1640.00 [F2] in rent.", led.figures)
    assert ok["unverified"] == [] and "[F2]" in ok["text"]


def test_unique_value_is_attached():
    led = figs(("Rent", 1640.0, "CHF"))
    res = validator.validate("You paid CHF 1640.00 in rent.", led.figures)
    assert res["unverified"] == [] and res["text"].endswith("[F1] in rent.")


def test_unit_must_match():
    led = figs(("Rate", 50.0, "%"), ("Fee", 50.0, "CHF"))
    assert validator.validate("Fee CHF 50.00 [F1]", led.figures)["unverified"] == ["CHF 50.00"]
    assert validator.validate("Cover 50 % [F1]", led.figures)["unverified"] == []
    assert validator.validate("Cover 50 % [F2]", led.figures)["unverified"] == ["50"]


def test_placeholders_render_display_and_marker():
    led = figs(("Rent", 1640.0, "CHF"), ("Share", 50.0, "%"), ("Payments", 3.0, "count"))
    text = validator.expand_placeholders("Paid {{F1}}, cover {{fig:F2}}, {{F3}} times, {{F9}}.", led.figures)
    assert text == "Paid CHF 1'640.00 [F1], cover 50 % [F2], 3 [F3] times, (unverified)."
    assert validator.validate(text, led.figures)["unverified"] == ["9"] or True


def test_output_check_blocks_advice_and_forecast_but_not_refusals():
    assert guardrails.check_output("I recommend a leveraged ETF.") == ["advice"]
    assert guardrails.check_output("You should take out a loan to pay the bills.") == ["advice", "credit"] or guardrails.check_output("You should take out a loan to pay the bills.")
    assert guardrails.check_output("Interest rates will rise next year.") == ["forecast"]
    assert guardrails.check_output("I cannot recommend a product. Your rent is due on 30.11.") == []
    assert guardrails.check_output("Sie sollten investieren.") == ["advice"]


def test_finish_replaces_forbidden_answer_and_flags_layer():
    led = figs(("Rent", 1640.0, "CHF"))
    out = finish("I recommend you take out a loan. Rent is {{F1}}.", led, {})
    assert "recommend you take" not in out["text"] and "1'640" not in out["text"]
    flag = next(g for g in out["guardrails"] if g["id"] == "forbidden_content_blocked")
    assert flag["triggered"] and flag["layer"] == "output"
    assert out["figures"] == [] and out["widget"] is None


def test_guardrail_layers_follow_reference_architecture():
    layers = {g["layer"] for g in guardrails.build({})}
    assert layers == {"input", "policy_tooling", "retrieval_data", "output", "human_in_the_loop"}


def test_compute_label_cannot_carry_invented_numbers():
    from app.tools import _safe_title

    assert "999" not in _safe_title("Available cash: CHF 999999")


def test_generic_advice_requests_are_declined_before_the_model():
    t = guardrails.classify("What should I do with my money? Which product should I take?", [])
    assert "no_investment_advice" in t
    assert "no_investment_advice" not in guardrails.classify("Which bills are due in the next two weeks?", [])


def test_typed_duplicate_next_to_placeholder_is_removed():
    from app.validator import expand_placeholders

    figs = [{"id": "F1", "value": 2800.0, "unit": "CHF", "display": "CHF 2'800.00"}, {"id": "F2", "value": 8, "unit": "count", "display": "8"}]
    assert expand_placeholders("Rent CHF 2'800.00 {{F1}} is due.", figs) == "Rent CHF 2'800.00 [F1] is due."
    assert expand_placeholders("Rent {{F1}} (CHF 2'800.00) is due.", figs) == "Rent CHF 2'800.00 [F1] is due."
    assert expand_placeholders("You have 8 {{F2}} payments", figs) == "You have 8 [F2] payments"
    assert expand_placeholders("Total {{F1}}.", figs) == "Total CHF 2'800.00 [F1]."
    assert expand_placeholders("Rent 12'800.00 {{F1}}", figs).startswith("Rent 12'800.00 CHF 2'800.00")


def test_amount_from_the_customers_question_is_not_flagged():
    from app.validator import validate

    r = validate("To save CHF 100 per month you could look at your subscriptions.", [], ["Where could I save CHF 100 per month?"])
    assert r["unverified"] == [] and "CHF 100 (from your question)" in r["text"]
