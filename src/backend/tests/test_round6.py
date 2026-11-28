
import asyncio

from test_round5 import shown
from test_search import TODAY, gold, run, total

import csvdata
from app import freeform, recipes, search


def recipe(persona, name, params, lang="en"):
    return asyncio.run(
        recipes.run_recipe(name, params, csvdata.FakeBanking(persona), TODAY, lang)
    )


def test_last_n_months_is_rolling_up_to_today():
    assert search.period_of("in the last 3 months", TODAY)[:3] == (
        "2026-08-27",
        "2026-11-27",
        "rolling",
    )
    assert search.period_of("in den letzten 2 Monaten", TODAY)[:2] == (
        "2026-09-27",
        "2026-11-27",
    )
    assert freeform.parse_period("over the past 6 months") == {
        "months": 6,
        "rolling": True,
    }
    assert freeform.resolve_window({"months": 3, "rolling": True}, TODAY)[:2] == (
        "2026-08-27",
        "2026-11-27",
    )
    assert freeform.resolve_window({"months": 3}, TODAY)[:2] == (
        "2026-08-01",
        "2026-10-31",
    )


def test_booking_search_rolling_sum_states_range_and_full_months():
    led = run("lukas", "How much did I spend at Migros in the last 3 months?")
    g, n = gold(
        "lukas",
        lambda r: r["counterparty_name"] == "Migros" and r["amount"] < 0,
        "2026-08-27",
        "2026-11-27",
    )
    text = shown(led)
    assert abs(total(led) - g) < 0.01 and led.based_on["count"] == n
    assert "27 August 2026 to 27 November 2026" in text
    full, _ = gold(
        "lukas",
        lambda r: r["counterparty_name"] == "Migros" and r["amount"] < 0,
        "2026-08-01",
        "2026-10-31",
    )
    if abs(full - g) >= max(20, 0.1 * max(full, g)):
        assert "full months" in text


def test_spending_filtered_rolling_and_german_range():
    led = recipe(
        "jana",
        "spending_filtered",
        {"merchants": "coop", "months": 2, "rolling": True},
        "de",
    )
    text = shown(led)
    assert "in den letzten 2 Monaten (27. September 2026 bis 27. November 2026)" in text
    assert led.recipe["params"].get("rolling") is True


def test_single_booking_names_date_and_payee():
    led = recipe("jana", "spending_filtered", {"merchants": "zalando", "month": 8})
    text = shown(led)
    assert "on " in text and "to Zalando" in text


def test_when_did_i_last_pay():
    rows = [
        r
        for r in csvdata.FakeBanking("daniela").table("bookings")
        if r["counterparty_name"] == "Lebara Schweiz"
    ]
    last = max(rows, key=lambda r: (r["booking_date"], r["booking_id"]))
    led = run("daniela", "When did I last pay Lebara and how much?")
    text = shown(led)
    assert abs(total(led) - abs(last["amount"])) < 0.01
    assert "Lebara Schweiz" in text and "You last paid" in text
    day = int(last["booking_date"][8:10])
    assert f"on {day} " in text
    led = run("marco", "Wann habe ich Swisscom zuletzt bezahlt?", "de")
    assert "Zuletzt haben Sie am" in shown(led)


def test_last_booking_question_is_not_answered_by_a_sum_recipe():
    s = search.Subject(terms=["sunrise"], label=("Sunrise", "Sunrise"))
    led = recipe("daniela", "spending_filtered", {"merchants": "sunrise"})
    assert search.mismatch(
        s, led, set(), "When did I last pay Sunrise and how much?", TODAY
    )


def test_since_a_day_of_a_month():
    assert search.period_of("Wie vill Bargeld han i sit em 1. September abghobe?", TODAY)[:2] == (
        "2026-09-01",
        "2026-11-27",
    )
    assert search.period_of("since the 15th of March", TODAY)[:2] == ("2026-03-15", "2026-11-27")


def test_week_periods():
    assert search.period_of("last week", TODAY)[:2] == ("2026-11-16", "2026-11-22")
    assert search.period_of("letzte Woche", TODAY)[:2] == ("2026-11-16", "2026-11-22")
    assert freeform.parse_period("what did I spend on restaurants last week") == {"week": "last"}
    assert freeform.resolve_window({"week": "this"}, TODAY)[:2] == ("2026-11-23", "2026-11-27")


def test_month_name_is_never_a_payee():
    s = search.subject_of(
        "Wie viel habe ich seit August für Denner ausgegeben?",
        ["Denner", "Unterhalt Lina August", "Lidl"],
        [],
        {},
    )
    assert len(s.groups) < 2 and "denner" in " ".join(s.terms).lower()


def test_two_merchant_comparison_is_not_one_sum():
    led = recipe("lukas", "spending_filtered", {"merchants": "denner|lidl", "month": 10})
    s = search.Subject(
        terms=["denner", "lidl"],
        label=("Denner / Lidl", "Denner / Lidl"),
        groups=[("Denner", ["denner"]), ("Lidl", ["lidl"])],
    )
    assert search.mismatch(s, led, set(), "Did I spend more at Denner or at Lidl in October?", TODAY)
    led = run("lukas", "Did I spend more at Denner or at Lidl in October?")
    assert "More at" in shown(led)


def test_gym_finds_the_fitness_payee():
    led = run("jana", "How much did I pay for the gym this year?")
    g, n = gold(
        "jana",
        lambda r: "fitness" in r["counterparty_name"].lower() and r["amount"] < 0,
    )
    assert abs(total(led) - g) < 0.01 and n


def test_year_after_jahr_is_not_an_amount():
    from app import validator

    assert validator.YEAR_CONTEXT.search("Im Jahr ")
