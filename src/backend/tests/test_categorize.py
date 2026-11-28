import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "eval"))

import csvdata  # noqa: E402
from app import categorize as cz  # noqa: E402

pytestmark = pytest.mark.skipif(not csvdata.CSV_DIR.exists(), reason="demo data not present")


def b(name, text="", ttype="debit_card", amount=-10.0, **kw):
    return {"counterparty_name": name, "booking_text": text, "transaction_type": ttype, "amount": amount, **kw}


def test_category_list_is_fixed():
    assert len(cz.CATEGORIES) == 19
    assert {"groceries", "online_shopping", "income_salary", "other", "savings_transfers"} <= set(cz.CATEGORIES)


@pytest.mark.parametrize(
    "item,expected",
    [
        (b("Migros"), "groceries"),
        (b("Coop"), "groceries"),
        (b("Denner"), "groceries"),
        (b("Lidl"), "groceries"),
        (b("Aldi"), "groceries"),
        (b("Galaxus"), "online_shopping"),
        (b("Digitec"), "online_shopping"),
        (b("Zalando"), "online_shopping"),
        (b("Brack"), "online_shopping"),
        (b("Amazon.de"), "online_shopping"),
        (b("SBB"), "transport"),
        (b("ZVV"), "transport"),
        (b("Netflix"), "subscriptions_media"),
        (b("Spotify"), "subscriptions_media"),
        (b("Swisscom (Schweiz) AG", ttype="ebill"), "utilities_telecom"),
        (b("Helsana Versicherungen AG", ttype="ebill"), "insurance_health"),
        (b("Steueramt Wädenswil", ttype="qr_bill"), "taxes"),
        (b("Wohnbau Sihlfeld AG Liegenschaftsverwaltung", "Miete Oktober", "standing_order", -2800), "housing_rent"),
        (b("Bancomat Zürich HB", ttype="atm"), "cash"),
        (b("ti&m Demo Bank", ttype="fee"), "fees"),
        (b("Limmatblau Versicherungen AG", ttype="salary", amount=8742.35), "income_salary"),
        (b("Sparkonto Steuern", ttype="standing_order", amount=-1400), "savings_transfers"),
        (b("Vorsorgekonto Säule 3a", ttype="account_transfer"), "savings_transfers"),
        (b("ti&m Demo Bank AG", ttype="loan_interest"), "loan_interest_amortisation"),
        (b("Ratenwerk Finanz AG", ttype="direct_debit"), "loan_interest_amortisation"),
        (b("Kita Sunneschii GmbH", ttype="ebill"), "childcare_education"),
        (b("Amavita Apotheke"), "health_pharmacy"),
        (b("Booking.com", "Hotel"), "travel"),
        (b("Mensa Universität Bern"), "restaurants_going_out"),
        (b("Uber Eats", "UBER *EATS"), "restaurants_going_out"),
        (b("Uber", "UBER TRIP"), "transport"),
        (b("Mara Wyss", ttype="twint_p2p"), "other"),
        (b("Mara Wyss", ttype="twint_p2p", amount=25), "income_other"),
        (b("Klarna Bank AB", "Lastschrift (LSV) Klarna Bank AB, About You, Zahlung nach 30 Tagen", "direct_debit"), "online_shopping"),
        (b("Klarna Bank AB", "Lastschrift (LSV) Klarna Bank AB, Rate", "direct_debit"), "loan_interest_amortisation"),
    ],
)
def test_builtin_rules(item, expected):
    res = cz.categorize(item)
    assert res is not None and res.category == expected
    assert res.reason == "keyword"


def test_card_transaction_shape():
    res = cz.categorize({"merchant_name": "Galaxus", "merchant_text": "GALAXUS ONLINE", "channel": "online", "amount_chf": 89.9})
    assert res.category == "online_shopping"
    fee = cz.categorize({"merchant_name": "ti&m Demo Bank", "merchant_text": "Auslandeinsatz", "channel": "fee", "amount_chf": 1.2})
    assert fee.category == "fees"


def test_unknown_counterparty_is_not_guessed():
    assert cz.categorize(b("Zorbax Quelle Gmbh", "Rechnung 5")) is None


def test_customer_rule_overrides_everything():
    c = cz.Categorizer()
    c.add_rule("CUST-1", "migros", "other")
    assert c.categorize_deterministic(b("Migros"), "CUST-1").category == "other"
    assert c.categorize_deterministic(b("Migros"), "CUST-1").reason == "rule"
    assert c.categorize_deterministic(b("Migros"), "CUST-2").category == "groceries"
    c.add_rule("CUST-1", "re:^Zorbax", "fees")
    assert c.categorize_deterministic(b("Zorbax Quelle"), "CUST-1").category == "fees"
    c.add_rule("CUST-1", "Mara Wyss", "restaurants_going_out")
    assert c.categorize_deterministic(b("Mara Wyss", ttype="twint_p2p"), "CUST-1").category == "restaurants_going_out"
    c.add_rule("CUST-1", "Limmatblau", "income_other")
    assert c.categorize_deterministic(b("Limmatblau", ttype="salary", amount=1), "CUST-1").category == "income_other"
    with pytest.raises(ValueError):
        c.add_rule("CUST-1", "x", "no_such_category")


def test_module_level_add_rule():
    cz.add_rule("CUST-MOD", "Zorbax", "taxes")
    assert cz.categorize(b("Zorbax"), "CUST-MOD").category == "taxes"
    assert cz.categorize(b("Zorbax"), "OTHER") is None


class FakeLLM:
    def __init__(self, answer):
        self.answer = answer
        self.calls = 0
        self.last = None

    async def complete_json(self, system, user, image=None):
        self.calls += 1
        self.last = user
        return self.answer


async def test_llm_batch_unique_and_cached(tmp_path):
    llm = FakeLLM({"0": "restaurants_going_out", "1": "made_up_category"})
    c = cz.Categorizer(llm=llm, cache_path=tmp_path / "cache.json")
    items = [b("Zorbax Quelle"), b("Zorbax Quelle", "again"), b("Quux Atelier"), b("Migros")]
    out = await c.categorize_all(items)
    assert llm.calls == 1
    assert [o.category for o in out] == ["restaurants_going_out", "restaurants_going_out", "other", "groceries"]
    assert [o.reason for o in out] == ["llm", "llm", "unresolved", "keyword"]
    assert llm.last.count("Zorbax") == 1
    again = await c.categorize_all(items[:2])
    assert llm.calls == 1 and again[0].reason == "llm"
    reloaded = cz.Categorizer(llm=None, cache_path=tmp_path / "cache.json")
    assert (await reloaded.categorize_all([b("Zorbax Quelle")]))[0].category == "restaurants_going_out"


async def test_without_llm_unresolved_is_other():
    out = await cz.Categorizer().categorize_all([b("Zorbax Quelle")])
    assert out[0].category == "other" and out[0].reason == "unresolved"


async def test_llm_unreachable_does_not_crash():
    out = await cz.Categorizer(llm=FakeLLM(None)).categorize_all([b("Zorbax Quelle")])
    assert out[0].reason == "unresolved"


@pytest.mark.parametrize("persona", list(csvdata.PERSONAS))
def test_coverage_without_llm(persona):
    rows = csvdata.read_csv(persona, "bookings")
    cov = cz.coverage(rows)
    assert cov["total"] > 1500
    assert cov["share"] >= 0.97
    cards = csvdata.read_csv(persona, "card_transactions")
    if cards:
        assert cz.coverage(cards)["share"] >= 0.97


def test_salary_and_rent_land_in_the_right_places():
    rows = csvdata.read_csv("jana", "bookings")
    c = cz.Categorizer()
    rent = [r for r in rows if "Aareblick" in (r["counterparty_name"] or "")]
    assert rent and all(c.categorize_deterministic(r).category == "housing_rent" for r in rent)
    sal = [r for r in rows if r["transaction_type"] == "salary"]
    assert all(c.categorize_deterministic(r).category == "income_salary" for r in sal)


def test_agent_normalised_rows_are_understood():
    row = {"id": "BK-1", "date": "2026-10-03", "text": "Kartenzahlung Migros", "counterparty": "Migros", "amount": -12.5, "type": "debit_card"}
    assert cz.categorize(row).category == "groceries"
    card = {"id": "CTX-1", "text": "Galaxus", "counterparty": "Galaxus", "amount": -50.0, "type": "card_purchase"}
    assert cz.categorize(card).category == "online_shopping"
    assert cz.coverage([row, card])["share"] == 1.0
