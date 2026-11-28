
import pytest

from datetime import date

from app import headsup, recipes


@pytest.fixture(autouse=True)
def _demo_mode_on(monkeypatch):
    from app import demo

    monkeypatch.setattr(demo, "on", lambda: True)

TODAY = date(2026, 11, 27)
DENTIST = {"due_date": "2026-11-30", "payee_name": "Zahnarztpraxis Neuwiesen", "amount": 440.0, "description": "Rechnung Nr. 2026-0817 Lina (CHF 420.00) + Mahngebühr CHF 20.00 – 2. Mahnung, zahlbar bis 30.11.2026", "source_id": "PAY-0244"}
RENT = {"due_date": "2026-11-27", "payee_name": "Wohnbaugenossenschaft Talgut", "amount": 1640.0, "description": "Miete Dezember"}


def test_this_month_routes_to_month_to_date():
    assert recipes.route("How much did I spend this month?") == ("spending_by_month", {"months": 6, "to_date": True})
    assert recipes.route("Wie viel habe ich diesen Monat ausgegeben?") == ("spending_by_month", {"months": 6, "to_date": True})


def test_heads_up_picks_only_a_reminder_due_within_a_week():
    assert headsup.pick([RENT, DENTIST], TODAY) is DENTIST
    assert headsup.pick([RENT], TODAY) is None
    assert headsup.pick([{**DENTIST, "due_date": "2026-12-10"}], TODAY) is None
    c = headsup.card(DENTIST)
    assert c["text"] == "Heads-up: your dentist reminder (CHF 440.00) is due on 30 Nov."
    assert c["ask"] == "Explain my dentist reminder" and c["figure"]["source_api"] == "upcoming-payments"


def test_heads_up_only_for_spending_answers():
    assert headsup.recipe_of({"widget": {"recipe_id": "R-savings_ideas.e30.abc"}}) == "savings_ideas"
    assert headsup.recipe_of({}) == ""
