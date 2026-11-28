"""Simple impact counters for the pitch: how often insights are shown, dismissed, opened and handed to an advisor.

Counters only (event name -> number); no customer identifiers, no content. Kept in one small file that
survives the demo reset, read-only at GET /api/metrics (demo mode only).
"""

from __future__ import annotations

import json
import threading

from . import actions

EVENTS = {
    "insights_shown",
    "insights_dismissed",
    "insights_muted",
    "product_cards_shown",
    "product_cards_dismissed",
    "product_cards_not_interested",
    "advisor_handoffs_prepared",
    "checkin_alerts_prepared",
    "onboarding_saved",
    "onboarding_skipped",
}
_lock = threading.Lock()


def _file():
    return actions.DATA_DIR / "metrics.json"


def _load() -> dict:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def inc(name: str, n: int = 1, kind: str = "") -> None:
    if name not in EVENTS or n <= 0:
        return
    key = f"{name}.{kind}" if kind and kind.isalnum() and len(kind) < 20 else name
    with _lock:
        data = _load()
        for k in {name, key}:
            data[k] = int(data.get(k, 0)) + n
        try:
            _file().parent.mkdir(parents=True, exist_ok=True)
            _file().write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass


def snapshot() -> dict:
    data = _load()
    return {"counters": dict(sorted(data.items())), "note": "Counters only, no personal data. Demo."}
