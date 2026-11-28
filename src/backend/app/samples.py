
import hashlib
from io import BytesIO
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, UploadFile
from starlette.datastructures import Headers

from . import docinfo, identity
from .banking import Banking, BankingError

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"
LATENT_DIR = Path(__file__).resolve().parent / "sample_docs"
SOURCES = {"tim": "from the ti&m starter kit", "latent": "from Team Latent (fictitious)"}

PERSONA_DIR = {"CUST-001": "lukas", "CUST-002": "jana", "CUST-003": "daniela", "CUST-004": "marco"}

# (id, title, type, file stem)
CATALOG: dict[str, list[tuple[str, str, str, str]]] = {
    "lukas": [
        ("lukas-payslip", "Payslip Nov 2026", "payslip", "Lohnabrechnung_2026-11_Lukas_Meier"),
        ("lukas-pension", "Pension fund certificate 2026", "pension", "Vorsorgeausweis_2026_Lukas_Meier"),
        ("lukas-health", "Health insurance policy 2027", "insurance", "Versicherungspolice_2027_Mythen_Lukas_Meier"),
        ("lukas-japan", "Travel offer Japan 2027", "offer", "Reiseofferte_Japan_2027_Fernweh_Atelier"),
    ],
    "jana": [
        ("jana-payslip", "Payslip Nov 2026", "payslip", "Lohnabrechnung_2026-11_Jana_Widmer"),
        ("jana-lease", "Rental contract, Moserstrasse 22", "contract", "Mietvertrag_Wohnung_Moserstrasse22_Jana_Widmer"),
        ("jana-pension", "Pension fund certificate 2026", "pension", "Vorsorgeausweis_2026_Jana_Widmer"),
    ],
    "daniela": [
        ("daniela-payslip", "Payslip Nov 2026", "payslip", "Lohnabrechnung_2026-11_Daniela_Rueegg"),
        ("daniela-reminder", "Dentist reminder", "reminder", "Mahnung_Zahnarzt_Lina_Daniela_Rueegg"),
        ("daniela-instalments", "Washing machine instalment contract", "contract", "Ratenvertrag_Waschmaschine_Daniela_Rueegg"),
    ],
    "marco": [
        ("marco-mortgage", "Mortgage agreement HY-8820-0414", "contract", "Hypothekarvertrag_HY-8820-0414_Baumann"),
        ("marco-renewal", "Fixed-rate mortgage renewal offer", "offer", "Verlaengerungsofferte_Festhypothek_0880-4471.02_Baumann"),
        ("marco-interest", "Mortgage interest statement 2025", "statement", "Zinsausweis_Hypothek_2025_Baumann"),
    ],
}
LATENT: dict[str, list[tuple[str, str, str, str]]] = {
    "daniela": [
        ("daniela-premiums-2027", "Health insurance premiums 2027", "letter", "Praemien_2027_Assura_Daniela_Rueegg"),
        ("daniela-hort-invoice", "After-school care invoice Dec 2026", "invoice", "Rechnung_Hort_Dezember_2026_Daniela_Rueegg"),
        ("daniela-rent-notice", "Rent adjustment from April 2027", "letter", "Mietzinsanpassung_Talgut_2027_Daniela_Rueegg"),
    ],
}
BY_ID = {s[0]: (persona, s, "tim") for persona, items in CATALOG.items() for s in items}
BY_ID.update({s[0]: (persona, s, "latent") for persona, items in LATENT.items() for s in items})
VARIANTS = {"pdf": (".pdf", "application/pdf"), "photo": (".jpg", "image/jpeg")}

router = APIRouter()


def token_of(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing session token")
    return authorization.split(" ", 1)[1].strip()


def _path(persona: str, stem: str, ext: str, source: str = "tim") -> Path:
    return (LATENT_DIR if source == "latent" else SAMPLES_DIR) / persona / f"{stem}{ext}"


def _read(persona: str, stem: str, variant: str, source: str = "tim") -> tuple[str, bytes, str]:
    ext, ctype = VARIANTS[variant]
    path = _path(persona, stem, ext, source)
    try:
        return path.name, path.read_bytes(), ctype
    except OSError:
        raise HTTPException(404, "Sample file is not available")


async def _persona(token: str) -> str:
    try:
        cid = await identity.customer_id(token)
    except BankingError:
        raise HTTPException(401, "Session expired")
    persona = PERSONA_DIR.get(cid)
    if not persona:
        raise HTTPException(404, "No sample documents for this customer")
    return persona


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@router.get("/api/samples")
async def list_samples(token: str = Depends(token_of)) -> dict:
    persona = await _persona(token)
    try:
        existing = (await Banking(token).get("/documents")).get("items", [])
    except BankingError:
        existing = []
    descriptions = " ".join(d.get("description") or "" for d in existing)
    items = []
    listed = [(s, "tim") for s in CATALOG[persona]] + [(s, "latent") for s in LATENT.get(persona, [])]
    for (sid, title, kind, stem), source in listed:
        variants, added = [], {}
        for v in VARIANTS:
            path = _path(persona, stem, VARIANTS[v][0], source)
            if path.exists():
                variants.append(v)
                added[v] = f"sha256:{_sha(path.read_bytes())}" in descriptions
        items.append(
            {
                "id": sid,
                "title": title,
                "type": kind,
                "variants": variants,
                "added": added,
                "source": source,
                "source_label": SOURCES[source],
            }
        )
    return {"persona": persona, "items": items, "sources": SOURCES}


@router.post("/api/samples/{sample_id}/use")
async def use_sample(
    sample_id: str, variant: str = "pdf", token: str = Depends(token_of)
) -> dict:
    from .main import upload_document

    if variant not in VARIANTS:
        raise HTTPException(422, "variant must be pdf or photo")
    persona = await _persona(token)
    entry = BY_ID.get(sample_id)
    if not entry or entry[0] != persona:
        raise HTTPException(404, "Unknown sample document")
    name, data, ctype = _read(persona, entry[1][3], variant, entry[2])
    upload = UploadFile(
        file=BytesIO(data), filename=name, headers=Headers({"content-type": ctype})
    )
    result = await upload_document(file=upload, token=token)
    return {**result, "sample": True, "sample_id": sample_id, "variant": variant}
