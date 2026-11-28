import pytest
from fastapi.testclient import TestClient

from app import identity, main, samples
from app.banking import Banking

AUTH = {"Authorization": "Bearer tok"}


@pytest.fixture
def client(monkeypatch):
    async def who(token):
        return "CUST-003"

    monkeypatch.setattr(identity, "customer_id", who)
    return TestClient(main.app)


def test_every_catalog_entry_has_pdf_and_photo():
    for persona, items in samples.CATALOG.items():
        for _, _, _, stem in items:
            assert (samples.SAMPLES_DIR / persona / f"{stem}.pdf").is_file()
            jpg = samples.SAMPLES_DIR / persona / f"{stem}.jpg"
            assert jpg.read_bytes()[:2] == b"\xff\xd8"
    for persona, items in samples.LATENT.items():
        for _, _, _, stem in items:
            assert (samples.LATENT_DIR / persona / f"{stem}.pdf").read_bytes()[:5] == b"%PDF-"
            assert (samples.LATENT_DIR / persona / f"{stem}.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert len(samples.BY_ID) == 16


def test_list_is_scoped_to_customer_and_marks_added(client, monkeypatch):
    _, data, _ = samples._read("daniela", "Mahnung_Zahnarzt_Lina_Daniela_Rueegg", "photo")

    async def get(self, path, params=None):
        return {"items": [{"id": "D1", "description": f"Uploaded in TrustRoom sha256:{samples._sha(data)}"}]}

    monkeypatch.setattr(Banking, "get", get)
    out = client.get("/api/samples", headers=AUTH).json()
    assert [i["id"] for i in out["items"]] == [
        "daniela-payslip",
        "daniela-reminder",
        "daniela-instalments",
        "daniela-premiums-2027",
        "daniela-hort-invoice",
        "daniela-rent-notice",
    ]
    assert [i["source"] for i in out["items"]] == ["tim"] * 3 + ["latent"] * 3
    assert out["items"][3]["source_label"] == "from Team Latent (fictitious)"
    assert out["items"][0]["source_label"] == "from the ti&m starter kit"
    assert out["items"][4]["variants"] == ["pdf", "photo"]
    rem = out["items"][1]
    assert rem["title"] == "Dentist reminder" and rem["variants"] == ["pdf", "photo"]
    assert rem["added"] == {"pdf": False, "photo": True}


def test_use_runs_the_normal_upload_and_flags_sample(client, monkeypatch):
    seen = {}

    async def fake_upload(file, token):
        seen.update(name=file.filename, ctype=file.content_type, size=len(await file.read()), token=token)
        return {"title": "Reminder", "document": {"id": "D9"}}

    monkeypatch.setattr(main, "upload_document", fake_upload)
    r = client.post("/api/samples/daniela-reminder/use?variant=photo", headers=AUTH).json()
    assert r["sample"] is True and r["variant"] == "photo" and r["document"]["id"] == "D9"
    assert seen["name"].endswith(".jpg") and seen["ctype"] == "image/jpeg" and seen["size"] > 10000
    assert client.post("/api/samples/daniela-reminder/use?variant=gif", headers=AUTH).status_code == 422
    r = client.post("/api/samples/daniela-hort-invoice/use?variant=pdf", headers=AUTH).json()
    assert r["sample_id"] == "daniela-hort-invoice" and seen["name"] == "Rechnung_Hort_Dezember_2026_Daniela_Rueegg.pdf"
    assert seen["ctype"] == "application/pdf"
    assert client.post("/api/samples/lukas-japan/use", headers=AUTH).status_code == 404
