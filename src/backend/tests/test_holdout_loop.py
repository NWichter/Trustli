
import pytest

from test_round5 import shown
from test_search import TODAY, gold, run, total

from app import docrecipes, freeform, periodwords, search, validator


@pytest.mark.parametrize(
    "q,fixed",
    [
        ("Wieviel hab ich diesn Monat bei Coop ausgegebn?", "diesen Monat"),
        ("Was habe ich in der lezten Woche ausgegeben?", "letzten Woche"),
        ("how much at Lidl lastt month", "last month"),
    ],
)
def test_misspelt_lead_word_is_corrected(q, fixed):
    assert fixed in periodwords.normalize(q)[0]


@pytest.mark.parametrize("q", ["Was kostet mein Monat?", "Mein letzter Monat war teuer", "dies Monat"])
def test_other_lead_words_stay(q):
    assert periodwords.normalize(q)[0] == q


def test_misspelt_this_month_reaches_the_search():
    assert search.period_of("diesn Monat bei Coop", TODAY)[2] == "this_month"
    led = run("lukas", "Wieviel hab ich diesn Monat bei Migros ausgegebn?", "de")
    want = gold("lukas", lambda r: r["counterparty_name"] == "Migros", "2026-11-01")[0]
    assert abs(total(led) - want) < 0.01


@pytest.mark.parametrize(
    "q,want",
    [
        ("Did we spend more at Coop this October than last October?", (10, 2025, 2026)),
        ("Habe ich im Oktober 2025 oder Oktober 2026 mehr bei Lidl ausgegeben?", (10, 2025, 2026)),
        ("More at Migros in September than a year ago?", (9, 2025, 2026)),
        ("Hani dä Septämber meh bim Aldi usgä als letscht Septämber?", (9, 2025, 2026)),
    ],
)
def test_same_month_two_years(q, want):
    assert search.same_month_years(q, TODAY) == want


@pytest.mark.parametrize(
    "q",
    [
        "Did I spend more at Migros in September or in October?",
        "How much did I spend at Coop last October?",
        "Coop im Oktober",
    ],
)
def test_not_a_same_month_comparison(q):
    assert search.same_month_years(q, TODAY) is None


def test_same_month_two_years_answer():
    led = run("daniela", "Did I spend more at Lidl this September than last September?")
    now = gold("daniela", lambda r: r["counterparty_name"] == "Lidl", "2026-09-01", "2026-09-30")[0]
    before = gold("daniela", lambda r: r["counterparty_name"] == "Lidl", "2025-09-01", "2025-09-30")[0]
    text = shown(led)
    assert f"{now:,.2f}".replace(",", "'") in text and f"{before:,.2f}".replace(",", "'") in text
    assert "September 2026" in text and "September 2025" in text
    assert ("more than" if now > before else "less than") in text


@pytest.mark.parametrize(
    "q",
    [
        "Wann wurde die letzte KPT-Prämie abgebucht?",
        "When was the last Swisscom bill paid?",
        "Wann kam die letzte Lohnzahlung?",
    ],
)
def test_last_payee_premium_is_a_latest_question(q):
    assert search.LAST_BOOKING.search(q)


def test_last_premium_answer_gives_the_date():
    text = shown(run("jana", "Wann wurde die letzte KPT-Prämie abgebucht und wie hoch war sie?", "de"))
    assert "24. November 2026" in text and "399.40" in text


def test_bookings_on_the_latest_day_are_added_up():
    led = run("marco", "When did I last pay the Musikschule?")
    assert abs(total(led) - 1355.00) < 0.01
    assert "640.00" in shown(led) and "715.00" in shown(led)


@pytest.mark.parametrize(
    "q",
    [
        "Wie vill han i dem Jasmin Huber das Jahr per Twint gschickt?",
        "Wänn chunnt min nächschte Lohn?",
        "Was het mi d Migros koschtet?",
    ],
)
def test_swiss_german_is_german(q):
    assert freeform.detect_language(q) == "de"


@pytest.mark.parametrize(
    "q",
    ["How much did I send to Jonas Frei this year?", "What was the biggest thing I bought this month?"],
)
def test_english_stays_english(q):
    assert freeform.detect_language(q) == "en"


def test_bare_year_is_not_unverified():
    figs = [{"id": "F1", "value": 6333.75, "unit": "CHF", "display": "CHF 6'333.75"}]
    res = validator.validate("Sie haben 2026 CHF 6'333.75 [F1] Hypothekarzinsen bezahlt.", figs, ["Wie viel?"])
    assert res["unverified"] == []
    res = validator.validate("You paid CHF 2050 [F9] and 2026 CHF.", figs, ["How much?"])
    assert res["unverified"]


def test_das_jahr_is_a_named_period():
    assert search.default_period_note("Wie vill han i dem Jasmin Huber das Jahr gschickt?", TODAY, "de") == ""


def test_reminder_instalment_offer_in_both_languages():
    offer = docrecipes._instalment_offer({"public": {"fields": []}}, "Wir bieten gerne eine Ratenzahlung an (z. B. 3 Monatsraten)")
    assert offer and "three monthly" in offer[0] and "drei Monatsraten" in offer[1]
    assert docrecipes._instalment_offer({"public": {"fields": []}}, "Bitte bezahlen Sie bis 30.11.") is None




@pytest.mark.parametrize("q,word", [("how much at dosenbach this yaer", "year"), ("Coop dieses Jhar", "Jahr")])
def test_swapped_letters_in_short_period_words(q, word):
    assert word in periodwords.normalize(q)[0]


@pytest.mark.parametrize("q", ["Say yeah this year", "the day after", "this ayer"])
def test_short_words_need_a_real_swap(q):
    assert periodwords.normalize(q)[0] == q


def test_swapped_year_reaches_the_search():
    assert search.period_of("at dosenbach this yaer", TODAY)[2] == "this_year"
    assert search.default_period_note("how much did i spend at dosenbach this yaer", TODAY, "en") == ""


def test_per_month_question_gets_no_period_note():
    assert "did not recognise" not in shown(run("lukas", "What does Salt cost me per month?"))


def test_invented_placeholder_next_to_its_value_becomes_the_value():
    text = validator.expand_placeholders(
        "Entscheidungsfrist: {{F7}} (15.12.2026). Danach SARON-Hypothek ({{F8}}). Total {{F1}}.",
        [{"id": "F1", "value": 10.0, "unit": "CHF", "display": "CHF 10.00"}],
    )
    assert text == "Entscheidungsfrist: 15.12.2026. Danach SARON-Hypothek. Total CHF 10.00 [F1]."
    assert validator.expand_placeholders("Sie schulden {{F9}}.", []) == "Sie schulden (unverified)."


def test_payee_paid_via_another_counterparty_is_said():
    text = shown(run("jana", "Did I spend more at Zalando or Vinted this year?"))
    assert "via Klarna Bank AB" in text
