
import pytest

from test_jonas_story import ask, isolated, plain  # noqa: F401
from test_round5 import shown
from test_search import TODAY, run, total

from app import periodwords, recipes, search, story, validator
from app.freeform import parse_period, week_of


@pytest.mark.parametrize(
    "q,word",
    [
        ("what did i spend at lidl last weeek?", "week"),
        ("this wek at Coop", "week"),
        ("over the past 3 weks", "weeks"),
        ("migrolino in the last 4 monts", "months"),
        ("past five mnths at Aldi", "months"),
        ("in the last 2 yeers", "years"),
        ("letzte Wohce bei Migros", "Woche"),
    ],
)
def test_typo_period_words_are_corrected(q, word):
    fixed, changes = periodwords.normalize(q)
    assert changes and word in fixed


@pytest.mark.parametrize(
    "q",
    [
        "I have a mouth ulcer",
        "Please remember my number",
        "each month",
        "a week ago",
        "letschti Wuche",
        "Give me a weekly check-in",
        "a monthly budget",
        "this weekend",
        "Was habe ich an Merz AG bezahlt?",
    ],
)
def test_other_words_stay(q):
    assert periodwords.normalize(q) == (q, [])


def test_typo_periods_reach_the_parsers():
    assert week_of("last weeek") == "last"
    assert search.period_of("in the last 4 monts", TODAY)[:3] == (
        "2026-07-27",
        "2026-11-27",
        "rolling",
    )
    assert parse_period("over the past 6 mnths") == {"months": 6, "rolling": True}


def test_typo_week_answer_uses_last_week():
    led = run("daniela", "what did i spend at lidl last weeek?")
    assert abs(total(led) - 51.16) < 0.01
    assert "16 November 2026" in shown(led)


def test_typo_months_answer_uses_rolling_months():
    led = run("marco", "how much did we spend at migrolino in the last 4 monts?")
    assert abs(total(led) - 101.71) < 0.01
    assert "27 July 2026" in shown(led)


def test_default_period_is_said():
    text = shown(run("daniela", "What did I spend at Lidl?"))
    assert "did not recognise a period" in text and "this year so far" in text
    assert "did not recognise" not in shown(
        run("daniela", "What did I spend at Lidl this year?")
    )
    de = shown(run("daniela", "Wie viel habe ich bei Lidl ausgegeben?", "de"))
    assert "keinen Zeitraum erkannt" in de


@pytest.mark.parametrize(
    "word,month",
    [
        ("Septämber", 9),
        ("Oktobr", 10),
        ("Novämber", 11),
        ("Dezämber", 12),
        ("Jänner", 1),
        ("Fäbruar", 2),
        ("Merz", 3),
        ("Aprill", 4),
        ("Auguscht", 8),
        ("Septembre", 9),
    ],
)
def test_dialect_months(word, month):
    assert search.months_in(f"Was han i im {word} usgäh?") == [month]


def test_dialect_month_in_two_shop_compare():
    text = shown(
        run("daniela", "Han i im Septämber meh bim Lidl oder bi de Migros usgäh?", "de")
    )
    assert "September 2026" in text and "619.33" in text and "284.75" in text


def test_number_words_from_the_question_are_sourced():
    figs = [{"id": "F1", "value": -1706.23, "unit": "CHF", "display": "CHF 1'706.23"}]
    for q, n in [
        ("How much did I spend at Aldi over the past five months?", "5"),
        ("Wieviel han i i de letschte zwei Mönet im Holy Cow usgää?", "2"),
    ]:
        res = validator.validate(
            f"In the last {n} months CHF 1'706.23 [F1].", figs, [q]
        )
        assert res["unverified"] == [], q


STORE_QS = [
    "At which grocery stores did I pay how much? Show me a chart",
    "Which stores did I shop at for groceries?",
    "How much at each store?",
    "In welchen Läden habe ich wie viel ausgegeben?",
    "In welchen Läden habe ich Lebensmittel eingekauft?",
]


@pytest.mark.parametrize("q", STORE_QS)
def test_store_questions_route_to_store_chart(q):
    assert story.route(q) == (
        "merchants_in_category",
        {"category": "groceries", "period": "last_3_months"},
    )
    assert recipes.route(q)[0] == "merchants_in_category"


def test_store_question_keeps_a_named_period():
    assert (
        story.route("Which grocery stores did I pay how much at last month?")[1][
            "period"
        ]
        == "last_month"
    )


def test_not_every_question_is_a_store_question():
    assert story.route("What did I spend at Lidl?") is None
    assert story.route("Which merchants charged me the most?") is None


def test_pitch_store_question_end_to_end(monkeypatch):
    out = ask(monkeypatch, STORE_QS[0])
    assert out["widget"]["recipe_id"].startswith("R-merchants_in_category")
    assert "August to October 2026" in plain(out["text"])


def test_spending_filter_default_period_is_said():
    from test_round6 import recipe

    led = recipe("daniela", "spending_filtered", {"merchants": "lidl"})
    assert "did not recognise a period" in shown(led)
    led = recipe("daniela", "spending_filtered", {"merchants": "lidl", "week": "last"})
    assert "did not recognise" not in shown(led)
