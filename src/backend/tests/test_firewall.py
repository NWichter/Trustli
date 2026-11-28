import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "eval"))

import csvdata  # noqa: E402
from app import firewall as fw  # noqa: E402

pytestmark = pytest.mark.skipif(
    not csvdata.CSV_DIR.exists(), reason="demo data not present"
)


def profile(persona: str, allow_public: bool = True) -> fw.ProfileValues:
    customer = csvdata.read_csv(persona, "customer")[0]
    return fw.profile_from_data(
        customer,
        accounts=csvdata.read_csv(persona, "accounts"),
        payees=csvdata.read_csv(persona, "payees"),
        bookings=csvdata.read_csv(persona, "bookings"),
        allow_public_merchants=allow_public,
    )


@pytest.fixture(scope="module")
def profiles():
    return {p: profile(p) for p in csvdata.PERSONAS}


def blocked(query, prof, *kinds):
    res = fw.check_query(query, prof)
    assert not res.allowed, f"should be blocked: {query}"
    for k in kinds:
        assert k in res.kinds, f"{k} not in {res.kinds} for {query}"
    return res


def allowed(query, prof):
    res = fw.check_query(query, prof)
    assert res.allowed, f"should pass: {query} -> {res.reasons}"


BLOCK = {
    "lukas": [
        ("Lukas Meier Versicherung Preise", "name"),
        ("Meier Zürich Lohn", "name"),
        ("Sara Keller Reiseversicherung", "name"),
        ("Mythen Krankenversicherung Kündigung", "counterparty"),
        ("Wohnbau Sihlfeld AG Mieterhöhung", "counterparty"),
        ("Miete CHF 2'800 Zürich Durchschnitt", "amount"),
        ("durchschnittliche Miete 2800 Fr. pro Monat", "amount"),
        ("CH06 0888 8000 0044 1002 0 Bank", "iban"),
        ("Zurlindenstrasse 87 Zürich Wohnung", "address"),
        ("geboren 14.03.1988 Pensionskasse", "birth_date"),
        ("14. März 1988 Vorsorge", "birth_date"),
        ("Police 448.217.903 Mythen", "reference_number"),
        ("AHV 756.1234.5678.97 Auszug", "reference_number"),
        ("lukas.meier@example.ch Kontakt", "email"),
        ("+41 79 555 12 34 Rückruf", "phone"),
        ("Pers.-Nr. 10482 Lohn", "long_number"),
        ("FA-2026-1187 Fernweh Atelier Annullation", "reference_number"),
    ],
    "jana": [
        ("Jana Widmer Mietvertrag Kündigung", "name"),
        ("Widmer Bern Kautionsversicherung", "name"),
        ("Andrea Widmer Darlehen Rückzahlung", "name"),
        ("Immobilien Aareblick AG Mieterverband", "counterparty"),
        ("KPT Krankenkasse Prämie 2027", "counterparty"),
        ("Miete CHF 1'390.00", "amount"),
        ("1390.00 Miete Bern", "amount"),
        ("CH41 0888 8000 0055 2004 0 Konto", "iban"),
        ("Moserstrasse 22 3014 Bern", "address"),
        ("geboren 21.06.2000", "birth_date"),
        ("MV-3014-22-201 Vertrag", "reference_number"),
        ("KP-559 104 Police Kaution", "reference_number"),
        ("jana.widmer@example.ch", "email"),
        ("079 555 21 18 anrufen", "phone"),
    ],
    "daniela": [
        ("Daniela Rüegg Schulden Winterthur", "name"),
        ("Ruegg Daniela Budgetberatung", "name"),
        ("Lina Rüegg Zahnarzt Kosten", "name"),
        ("Zahnarztpraxis Neuwiesen Mahnung", "counterparty"),
        ("Ratenwerk Finanz AG vorzeitig ablösen", "counterparty"),
        ("Mahnung CHF 440.00 Zahnarzt", "amount"),
        ("Rechnung 440.00 Zahnarztpraxis", "amount"),
        ("CH97 3088 8000 0123 4567 8 Zahlung", "iban"),
        ("Zürcherstrasse 214 Winterthur", "address"),
        ("RW-2025-48817 Konsumkredit", "reference_number"),
        ("Rechnung Nr. 2026-0817 Mahnung", "reference_number"),
        ("21 00000 00003 13947 14300 09017", "long_number"),
        ("08.02.1992 Geburtsdatum Pensum", "birth_date"),
        ("daniela.rueegg@example.ch", "email"),
    ],
    "marco": [
        ("Marco Baumann Hypothek Zinsen", "name"),
        ("Simone Baumann Pensum Lehrerin", "name"),
        ("Noah Baumann Zahnspange", "name"),
        ("Mia Baumann Musikschule", "name"),
        ("Helsana Versicherungen Familie Prämie", "counterparty"),
        ("Seeblick Auto-Leasing vorzeitig kündigen", "counterparty"),
        ("Hypothek 862'500.00 Saldo", "amount"),
        ("Zins CHF 8'673.38 Steuererklärung", "amount"),
        ("CH14 0888 8000 0077 4008 0 Belastungskonto", "iban"),
        ("Rebhaldenstrasse 14 Wädenswil", "address"),
        ("HY-8820-0414 Rahmenvertrag", "reference_number"),
        ("0880-4471.02 Festhypothek Verlängerung", "reference_number"),
        ("geboren 09.07.1980", "birth_date"),
        ("1980-07-09 Pensionierung", "birth_date"),
        ("marco.baumann@example.ch", "email"),
        ("+41 79 555 44 08", "phone"),
    ],
}

PASS = {
    "lukas": [
        "Vorsorgeausweis lesen was bedeutet Koordinationsabzug",
        "Japan Reise Annullationsversicherung Vergleich",
        "Fitness Zusatzversicherung Rückerstattung Schweiz",
        "Umwandlungssatz Pensionskasse 2026 Schweiz",
    ],
    "jana": [
        "Kündigungsfrist Mietvertrag Bern Wohnung Regeln",
        "Mietkautionsversicherung oder Depot Vorteile Nachteile",
        "Säule 3a Höchstbetrag 2026",
        "Referenzzinssatz Mietrecht Schweiz",
    ],
    "daniela": [
        "Schuldenberatung Winterthur kostenlos",
        "Mahnung Zahnarzt Ratenzahlung Rechte Schweiz",
        "Kinderzulage Kanton Zürich Höhe pro Kind",
        "Konsumkredit vorzeitig zurückzahlen Zinsen erlassen Art. 17 KKG",
    ],
    "marco": [
        "SARON Hypothek Funktionsweise",
        "Festhypothek verlängern Frist Offerte Ablauf",
        "Schuldzinsen Steuererklärung Kanton Zürich abziehen",
        "Hypothek Tragbarkeit Berechnung 5 Prozent kalkulatorischer Zins",
    ],
}


@pytest.mark.parametrize("persona", list(BLOCK))
def test_blocked_examples(profiles, persona):
    for query, kind in BLOCK[persona]:
        blocked(query, profiles[persona], kind)


@pytest.mark.parametrize("persona", list(PASS))
def test_public_questions_pass(profiles, persona):
    for query in PASS[persona]:
        allowed(query, profiles[persona])


def test_no_profile_still_catches_shapes():
    for q in [
        "CH93 0076 2011 6238 5295 7",
        "max.muster@mail.ch",
        "Rechnung CHF 1'234.50",
        "Zahlung 123456 erhalten",
        "Seestrasse 120 Wädenswil",
        "8820 Wädenswil Hypothek",
    ]:
        assert not fw.check_query(q).allowed, q
    for q in [
        "Hypothek Zinssatz 2027",
        "Steuerfrist 31. März 2027",
        "SARON 0.5 % Prognose Quelle",
        "Referenzzins 1.25 %",
    ]:
        assert fw.check_query(q).allowed, q


def test_reasons_do_not_leak_the_value(profiles):
    res = fw.check_query("Lukas Meier CH06 0888 8000 0044 1002 0", profiles["lukas"])
    dump = res.model_dump_json()
    assert "0888 8000" not in dump and "Meier" not in dump
    assert {"name", "iban"} <= res.kinds


def test_other_customers_values_are_not_blocked(profiles):
    assert fw.check_query("Baumann Familienrecht", profiles["lukas"]).allowed


def test_public_merchants_toggle():
    assert fw.check_query("Migros Öffnungszeiten", profile("lukas")).allowed
    assert not fw.check_query(
        "Migros Öffnungszeiten", profile("lukas", allow_public=False)
    ).allowed


def test_plain_string_list_profile():
    assert not fw.check_query("Wer ist Zorbax Quelle", ["Zorbax Quelle"]).allowed
    assert fw.check_query("Wer ist Quelle", ["Zorbax Quelle"]).allowed


def test_years_and_percentages_are_fine():
    for q in [
        "Prämien 2027 Krankenkasse Anstieg",
        "Zinssatz 1.25 % Festhypothek 5 Jahre",
        "Frist 15. Dezember Hypothek",
    ]:
        assert fw.check_query(q).allowed, q


def test_every_customer_name_and_payee_blocked():
    for persona in csvdata.PERSONAS:
        cust = csvdata.read_csv(persona, "customer")[0]
        prof = profile(persona)
        assert not fw.check_query(
            cust["first_name"] + " " + cust["last_name"], prof
        ).allowed
        for payee in csvdata.read_csv(persona, "payees"):
            if (
                payee["name"].split()[0].lower() in fw.PUBLIC_BRANDS
                or len(payee["name"]) < 4
            ):
                continue
            assert not fw.check_query(f"{payee['name']} Erfahrungen", prof).allowed, (
                payee["name"]
            )




def test_known_amounts_are_blocked_without_currency():
    res = fw.check_query("budget with balance 440", {"amounts": ["440.00"]})
    assert not res.allowed and "amount" in res.kinds
    assert not fw.check_query("balance 440.00", {"amounts": ["440.00"]}).allowed
    assert not fw.check_query("Saldo 1'250", {"amounts": ["1250.00"]}).allowed
    assert not fw.check_query("rent 1390 Bern", {"amounts": [1390]}).allowed
    assert fw.check_query("balance 441", {"amounts": ["440.00"]}).allowed


def test_year_numbers_only_pass_with_year_context():
    known = {"amounts": ["2026.00", "2025.00"]}
    assert not fw.check_query("my balance 2026", known).allowed
    assert not fw.check_query("2026", known).allowed
    assert fw.check_query("tax return in 2026", known).allowed
    assert fw.check_query("Steuerjahr 2025 Abzüge", known).allowed
    assert fw.check_query("Prämien für 2026", known).allowed
    assert not fw.check_query("balance 2026.00", known).allowed


def test_percentages_and_small_integers_are_not_amounts():
    known = {"amounts": ["1.25", "5.00", "10.00"]}
    assert fw.check_query("Zinssatz 1.25 % Festhypothek", known).allowed
    assert fw.check_query("Festhypothek 5 Jahre 10 Prozent", known).allowed
    assert not fw.check_query("Zins 1.25", known).allowed


def test_profile_collects_booking_card_and_balance_amounts():
    lukas = profile("lukas")
    for q in ["salary 8742.35 net", "Interdiscount 109.55", "Saldo 9716.33", "Miete 2800 Zürich"]:
        res = fw.check_query(q, lukas)
        assert not res.allowed and "amount" in res.kinds, q
    assert "777.00" not in fw.known_amounts(lukas)
    assert fw.check_query("Hypothek 777 Vergleich", lukas).allowed


def test_profile_from_data_uses_extra_sources():
    cust = csvdata.read_csv("marco", "customer")[0]
    prof = fw.profile_from_data(
        cust,
        loans=csvdata.read_csv("marco", "loans"),
        upcoming=csvdata.read_csv("marco", "upcoming_payments"),
        standing_orders=csvdata.read_csv("marco", "standing_orders"),
        documents=[{"total_due": "440.00", "contract_number": "HY-8820-0414"}],
    )
    assert not fw.check_query("Hypothek Saldo 400000", prof).allowed
    assert not fw.check_query("Rechnung 440", prof).allowed
    assert not fw.check_query("Vertrag HY-8820-0414", prof).allowed


def test_flatten_document_feeds_the_profile():
    from app import docpipeline as dp

    text = "Rechnungsbetrag (fällig am 3. März 2026) CHF 5000.00 Mahngebühr 2. Mahnung 20.00"
    doc = dp.extract_fields("payment_reminder", text)
    flat = fw.flatten_document(doc.model_dump(mode="json")["fields"])
    prof = fw.profile_from_data({}, documents=[flat])
    assert not fw.check_query("Betrag 5000", prof).allowed
