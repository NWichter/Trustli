
from __future__ import annotations

import hashlib
import json
import os
from collections import OrderedDict
from pathlib import Path

from .banking import Banking, BankingError

_who: OrderedDict[str, str] = OrderedDict()
_tokens: dict[str, str] = {}
PERSONAS = json.loads((Path(__file__).parent / "personas.json").read_text(encoding="utf-8"))


async def customer_id(token: str) -> str:
    key = hashlib.sha256(token.encode()).hexdigest()
    if key not in _who:
        _who[key] = (await Banking(token).get("/customer", retry=True)).get("customer_id", "")
        while len(_who) > 256:
            _who.popitem(last=False)
    cid = _who[key]
    if cid:
        _tokens[cid] = token
    return cid


async def token_for(cid: str) -> str | None:
    """Last known token of this customer; in demo mode (DEMO_LOGIN=1) a fresh persona login as fallback."""
    token = _tokens.get(cid)
    if token:
        try:
            await Banking(token).get("/customer")
            return token
        except BankingError:
            _tokens.pop(cid, None)
    if os.environ.get("DEMO_LOGIN") == "1":
        persona = next((p for p in PERSONAS if p["customer_id"] == cid), None)
        if persona:
            resp = await Banking().call(
                "POST", "/auth/login", json={"username": persona["login"], "password": f"{persona['login']}2026"}
            )
            _tokens[cid] = resp.json()["token"]
            return _tokens[cid]
    return None


def clear() -> None:
    _who.clear()
    _tokens.clear()
