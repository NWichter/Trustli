
from __future__ import annotations

import hashlib
import logging
from datetime import date
from decimal import Decimal
from typing import Any

from . import docpipeline
from .banking import Banking

log = logging.getLogger("docinfo")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def swiss(amount: Decimal | float, digits: int = 2) -> str:
    return f"{abs(float(amount)):,.{digits}f}".replace(",", "'")


def display(name: str, value: Any) -> str:
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        if name.endswith("_pct") or name == "rate_pct":
            return f"{value.normalize():f} %"
        sign = "-" if value < 0 else ""
        return f"{sign}CHF {swiss(value)}"
    return str(value)


def unit_of(name: str, value: Any) -> str | None:
    if isinstance(value, Decimal):
        return "%" if name.endswith("_pct") else "CHF"
    if isinstance(value, int) and not isinstance(value, bool):
        return "count"
    return None


def flatten(fields: dict) -> list[dict]:
    out: list[dict] = []
    for name, ev in fields.items():
        if isinstance(ev, dict) and "evidence" in ev:
            out.append(_field(name, ev))
        elif isinstance(ev, list):
            for i, row in enumerate(ev, 1):
                for cell, cev in (row.get("cells") or {}).items():
                    out.append(_field(f"{name}[{i}].{cell}", cev))
    return out


def _field(name: str, ev: dict) -> dict:
    return {
        "name": name,
        "value": ev.get("value"),
        "display": display(name.split(".")[-1], _typed(ev.get("value"), name.split(".")[-1])),
        "evidence": ev.get("evidence") or None,
        "verified": bool(ev.get("verified")),
    }


def _typed(value: Any, name: str) -> Any:
    if isinstance(value, str):
        if name.endswith("_pct"):
            try:
                return Decimal(value)
            except Exception:
                return value
        try:
            if value.count(".") == 1 and value.replace(".", "").replace("-", "").isdigit():
                return Decimal(value)
        except Exception:
            pass
    return value


def public_match(match) -> dict:
    d = match.model_dump(mode="json")
    return {
        "status": d["status"],
        "applicable": d["applicable"],
        "summary": d["summary"],
        "expected": d["expected"],
        "actual": d["actual"],
        "difference": d["difference"],
        "booking_ids": d["booking_ids"],
        "scheduled_due_date": d["details"].get("scheduled_due_date"),
    }


async def analyze(token: str, entry: dict, bank=None) -> dict:
    if entry.get("analysis"):
        return entry["analysis"]
    bank = bank or Banking(token)
    doc = await docpipeline.process(entry["text"], llm=docpipeline.default_llm())
    match = None
    try:
        match = await docpipeline.match_to_account(doc, bank, entry.get("text") or "")
    except Exception as exc:  # banking errors must not fail the upload
        log.warning("match failed: %s", type(exc).__name__)
    dumped = doc.model_dump(mode="json")
    public = {
        "doc_id": entry["id"],
        "title": entry["filename"],
        "doc_type": doc.doc_type,
        "confidence": round(doc.confidence, 2),
        "fields": flatten(dumped["fields"]),
        "unverified": doc.unverified,
        "match": public_match(match) if match else None,
        "suggestions": docpipeline.suggest(doc).questions,
        "duplicate_of": None,
    }
    entry["analysis"] = {"doc": doc, "public": public, "match": match}
    return entry["analysis"]
