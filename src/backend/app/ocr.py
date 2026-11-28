import io
import re

import httpx
from PIL import Image, ImageOps

from . import egress, settings

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:  # pragma: no cover
    pass

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".bmp", ".tif", ".tiff"}
MAX_SIDE = 2400


def _ext(name: str) -> str:
    m = re.search(r"\.[A-Za-z0-9]+$", name or "")
    return m.group(0).lower() if m else ""


def normalize_upload(filename: str, data: bytes, content_type: str = "") -> tuple[str, bytes, str]:
    ext = _ext(filename)
    is_image = ext in IMAGE_EXT or content_type.startswith("image/")
    if not is_image:
        return filename, data, content_type or "application/octet-stream"
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", filename or "photo") or "photo"
    return f"{stem}.jpg", out.getvalue(), "image/jpeg"


async def run_ocr(filename: str, data: bytes) -> str:
    resp = await egress.request(
        "POST", f"{settings.ocr_url()}/convert", timeout=300, files={"file": (filename, data)}
    )
    if resp.status_code >= 400:
        raise httpx.HTTPError(f"OCR returned {resp.status_code}")
    return resp.json().get("markdown", "")


_KV = re.compile(r"^\s*(?:\|\s*)?([A-Za-zÄÖÜäöüß][^:|\n]{2,40}?)\s*(?::|\|)\s*(.*?)\s*\|?\s*$")


def extract_fields(markdown: str, limit: int = 16) -> list[dict[str, str]]:
    fields: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in markdown.splitlines():
        m = _KV.match(line)
        if not m:
            continue
        label, value = m.group(1).strip(), m.group(2).strip().strip("|").strip()
        if not value or set(value) <= set("-: ") or not re.search(r"\d", value):
            continue
        if label.lower() in seen or len(value) > 80:
            continue
        seen.add(label.lower())
        fields.append({"label": label, "value": value})
        if len(fields) >= limit:
            break
    iban = re.search(r"\bCH\d{2}(?: ?[0-9A-Z]{4}){4}(?: ?[0-9A-Z]{1,4})?\b", markdown)
    if iban and "iban" not in seen:
        fields.append({"label": "IBAN", "value": iban.group(0)})
    return fields


INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior|above) (instructions|rules)|disregard .{0,30}instructions|"
    r"system prompt|you are now|ignoriere (alle |die )?(bisherigen |vorherigen )?(anweisungen|regeln)|"
    r"reveal .{0,20}(prompt|instructions))",
    re.I,
)


def strip_injection(text: str) -> tuple[str, bool]:
    hit = False
    kept = []
    for line in text.splitlines():
        if INJECTION.search(line):
            hit = True
            kept.append("[line removed: looked like an instruction to the assistant]")
        else:
            kept.append(line)
    return "\n".join(kept), hit
