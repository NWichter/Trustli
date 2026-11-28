
from __future__ import annotations

import time
from datetime import date

from . import insights, profile, visitor

CALM = (
    "\n\nTone for this customer: they may be under financial pressure. Be calm and reassuring, never alarming, no pressure and no sales language. "
    "Keep it short: the answer first, at most one or two figures per answer, plain words, no tips and no next steps unless asked, no budget or debt counselling unless they ask about debt or loans. "
    "Start with what is covered before what is at risk."
)
DETAIL = (
    "\n\nTone for this customer: they like numbers. After the answer you may add the relevant breakdown with figures, still short and factual."
)
_CACHE: dict[str, tuple[float, str, float]] = {}
TTL = 900


def clear() -> None:
    _CACHE.clear()


async def level(bank, today: str, cid: str) -> str:
    answers = profile.answers_of(cid)
    detailed = "detailed" in (answers.get("tone") or [])
    hit = _CACHE.get(visitor.scope(cid))
    if hit and time.time() - hit[0] < TTL:
        return "detail" if detailed else hit[1]
    out, typical = "", 0.0
    try:
        f = await insights.gather(bank, date.fromisoformat(today), cid)
        budget = insights._budget(f)
        if budget:
            typical = float(budget["spend"])
            if budget["tight"]:
                out = "calm"
    except Exception:  # noqa: BLE001 - the tone is optional
        out = ""
    _CACHE[visitor.scope(cid)] = (time.time(), out, typical)
    return "detail" if detailed else out


def typical_month(cid: str) -> float:
    hit = _CACHE.get(visitor.scope(cid))
    return hit[2] if hit else 0.0


def hint(lvl: str) -> str:
    return CALM if lvl == "calm" else DETAIL if lvl == "detail" else ""
