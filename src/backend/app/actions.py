"""Human in the loop: every action that changes something is a pending action the customer must confirm.

A pending action carries a token bound to the action id, its kind, the customer, the expiry and a hash of its
payload, so an action cannot be confirmed after the payload changed, by someone else, or after five minutes.
Nothing is executed before `confirm`; payments are never executed at all, only a prefilled form is opened.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import shutil
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlencode

from . import categorize, docstore, recipes, visitor
from .banking import Banking, BankingError

KINDS = (
    "pin_widget",
    "create_dashboard",
    "update_dashboard",
    "payment_proposal",
    "delete_document",
    "save_rule",
    "web_search",
    "advisor_handoff",
    "create_watch",
    "pin_alerts_widget",
    "save_memory",
    "set_overview",
    "save_goal",
    "save_plan",
)
TTL = timedelta(minutes=5)
PAYMENT_NOTE = "Payments are proposals only – nothing is executed."
CREATED_BY = "Team Latent"
_SECRET = os.environ.get("ACTION_SECRET") or recipes._SECRET
DATA_DIR = Path(os.environ.get("TRUSTROOM_DATA_DIR", "/tmp/trustroom"))
_lock = threading.Lock()
_records: dict[str, dict] = {}
_loaded = False


class ActionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds")




def _file() -> Path:
    return DATA_DIR / "actions.json"


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        for rec in json.loads(_file().read_text(encoding="utf-8")):
            _records[rec["id"]] = rec
    except (OSError, ValueError, KeyError):
        pass


def _save() -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _file().write_text(
            json.dumps(list(_records.values()), ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass


def wipe() -> int:
    global _loaded
    with _lock:
        removed = len(_records)
        _records.clear()
        _loaded = True
        try:
            for item in DATA_DIR.iterdir():
                if item.name == "metrics.json":
                    continue
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
        except OSError:
            pass
    return removed


def _mine(rec: dict, customer_id: str) -> bool:
    return rec["customer_id"] == customer_id and rec.get("visitor", "") == visitor.current()


def wipe_visitor() -> int:
    from .identity import PERSONAS

    v = visitor.current()
    with _lock:
        _load()
        mine = [k for k, r in _records.items() if r.get("visitor", "") == v]
        for k in mine:
            del _records[k]
        _save()
    for cid in {p["customer_id"] for p in PERSONAS if p.get("customer_id")}:
        key = hashlib.sha256(visitor.scope(cid).encode()).hexdigest()[:24]
        for sub in ("profile", "conversation", "memory"):
            (DATA_DIR / sub / f"{key}.json").unlink(missing_ok=True)
    (DATA_DIR / "demo" / f"{hashlib.sha256(v.encode()).hexdigest()[:24]}.json").unlink(missing_ok=True)
    return len(mine)


def prune_old(now: datetime | None = None) -> int:
    now = now or _now()
    removed = visitor.prune(DATA_DIR, ("profile", "conversation", "memory", "demo"), now.timestamp())
    cutoff = _iso(now - timedelta(hours=visitor.MAX_AGE_HOURS))
    with _lock:
        _load()
        old = [k for k, r in _records.items() if r.get("created_at", "") < cutoff]
        for k in old:
            del _records[k]
        if old:
            _save()
    return removed + len(old)


def reset_for_tests() -> None:
    global _loaded
    _records.clear()
    _loaded = True




def payload_hash(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def make_token(
    action_id: str, kind: str, customer_id: str, expires_at: str, phash: str
) -> str:
    msg = f"{action_id}|{kind}|{customer_id}|{expires_at}|{phash}"
    return hmac.new(_SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()[:40]




def create(
    kind: str,
    customer_id: str,
    payload: dict,
    title: str,
    fields: list[dict] | None = None,
    before: str = "",
    after: str = "",
    reversible: bool = True,
    note: str = "",
    data_used: list[str] | None = None,
) -> dict:
    if kind not in KINDS:
        raise ActionError(422, f"unknown action kind {kind}")
    with _lock:
        _load()
        action_id = "PA-" + secrets.token_hex(5).upper()
        created = _now()
        expires = _iso(created + TTL)
        rec = {
            "id": action_id,
            "kind": kind,
            "customer_id": customer_id,
            "visitor": visitor.current(),
            "title": title,
            "payload": payload,
            "payload_hash": payload_hash(payload),
            "status": "pending",
            "created_at": _iso(created),
            "expires_at": expires,
            "fields": fields or [],
            "before": before,
            "after": after,
            "reversible": reversible,
            "note": note or (PAYMENT_NOTE if kind == "payment_proposal" else ""),
            "data_used": data_used or [],
            "log": [{"at": _iso(created), "event": "proposed"}],
        }
        _records[action_id] = rec
        _save()
    return public(rec)


def public(rec: dict) -> dict:
    return {
        "id": rec["id"],
        "kind": rec["kind"],
        "title": rec["title"],
        "fields": rec["fields"],
        "before": rec["before"],
        "after": rec["after"],
        "reversible": rec["reversible"],
        "note": rec["note"],
        "data_used": rec["data_used"],
        "token": make_token(
            rec["id"],
            rec["kind"],
            rec["customer_id"],
            rec["expires_at"],
            rec["payload_hash"],
        ),
        "expires_at": rec["expires_at"],
    }


def entry(rec: dict) -> dict:
    return {
        "id": rec["id"],
        "kind": rec["kind"],
        "title": rec["title"],
        "status": rec["status"],
        "created_at": rec["created_at"],
        "expires_at": rec["expires_at"],
        "confirmed_at": rec.get("confirmed_at"),
        "cancelled_at": rec.get("cancelled_at"),
        "result": rec.get("result"),
        "log": rec["log"],
    }


def _expire(rec: dict) -> None:
    if rec["status"] == "pending" and _now() > datetime.fromisoformat(
        rec["expires_at"]
    ):
        rec["status"] = "expired"
        rec["log"].append({"at": _iso(_now()), "event": "expired"})
        _save()


def listing(customer_id: str, kind: str | None = None) -> list[dict]:
    with _lock:
        _load()
        out = []
        for rec in _records.values():
            if not _mine(rec, customer_id) or (kind and rec["kind"] != kind):
                continue
            _expire(rec)
            out.append(entry(rec))
    return sorted(out, key=lambda e: e["created_at"], reverse=True)


def confirmed_payloads(customer_id: str, kind: str) -> list[dict]:
    with _lock:
        _load()
        return [
            {"id": r["id"], "title": r["title"], **r["payload"]}
            for r in _records.values()
            if _mine(r, customer_id)
            and r["kind"] == kind
            and r["status"] == "confirmed"
            and not r.get("deleted")
        ]


def scrub_memory(customer_id: str, text: str | None = None) -> None:
    with _lock:
        _load()
        for rec in _records.values():
            if not _mine(rec, customer_id) or rec["kind"] != "save_memory":
                continue
            if text is not None and str(rec["payload"].get("text", "")).lower() != text.lower():
                continue
            rec["title"] = "Remember: (deleted)"
            rec["payload"] = {"text": "", "deleted": True}
            rec["fields"], rec["after"], rec["result"] = [], "", None
        _save()


def cancel(action_id: str, customer_id: str) -> dict:
    with _lock:
        _load()
        rec = _records.get(action_id)
        if not rec or not _mine(rec, customer_id):
            raise ActionError(404, "unknown action")
        _expire(rec)
        if rec["status"] == "confirmed" and rec["kind"] == "create_watch":
            rec["status"] = "cancelled"
            rec["deleted"] = True
        elif rec["status"] != "pending":
            raise ActionError(409, f"action is {rec['status']}")
        else:
            rec["status"] = "cancelled"
        rec["cancelled_at"] = _iso(_now())
        rec["log"].append({"at": rec["cancelled_at"], "event": "cancelled"})
        _save()
        return {"status": "cancelled", "result": None, "open_path": None}




async def confirm(action_id: str, token: str, customer_id: str, bank: Banking) -> dict:
    with _lock:
        _load()
        rec = _records.get(action_id)
        if not rec or not _mine(rec, customer_id):
            raise ActionError(404, "unknown action")
        _expire(rec)
        if rec["status"] != "pending":
            raise ActionError(409, f"action is {rec['status']}")
        expected = make_token(
            rec["id"],
            rec["kind"],
            rec["customer_id"],
            rec["expires_at"],
            payload_hash(rec["payload"]),
        )
        if not hmac.compare_digest(expected, token or ""):
            rec["log"].append({"at": _iso(_now()), "event": "rejected: invalid token"})
            _save()
            raise ActionError(403, "invalid confirmation token")
        rec["status"] = "confirming"
    try:
        result, open_path = await HANDLERS[rec["kind"]](rec, bank)
    except BankingError as exc:
        with _lock:
            rec["status"] = "pending"
            rec["log"].append({"at": _iso(_now()), "event": f"failed: {exc.detail}"})
            _save()
        raise ActionError(502, f"The bank refused the change: {exc.detail}") from exc
    except ActionError:
        with _lock:
            rec["status"] = "pending"
            _save()
        raise
    with _lock:
        rec["status"] = "confirmed"
        rec["confirmed_at"] = _iso(_now())
        rec["result"] = result
        rec["log"].append({"at": rec["confirmed_at"], "event": "confirmed"})
        _save()
    return {"status": "confirmed", "result": result, "open_path": open_path}




async def _default_dashboard(bank: Banking, wanted: str | None) -> str:
    items = (await bank.get("/dashboards")).get("items", [])
    ids = [d.get("dashboard_id") or d.get("id") for d in items]
    if wanted and wanted in ids:
        return wanted
    for d in items:
        if d.get("is_default"):
            return d.get("dashboard_id") or d.get("id")
    if ids:
        return ids[0]
    raise ActionError(404, "no dashboard")


async def _pin(rec: dict, bank: Banking):
    p = rec["payload"]
    dash = await _default_dashboard(bank, p.get("dashboard_id"))
    custom = dict(p["custom"])
    custom["created_by"] = CREATED_BY
    title = p["title"] if p["title"].startswith("TrustRoom") else "TrustRoom · " + p["title"]
    body = {"type": "custom", "title": title[:80], "custom": custom}
    resp = await bank.call("POST", f"/dashboards/{dash}/widgets", json=body)
    widget = resp.json()
    await _to_top(bank, dash, widget.get("id"))
    return {"widget_id": widget.get("id"), "dashboard_id": dash}, f"/dashboard/{dash}"


def _layout(items: list[dict]) -> list[dict]:
    widgets, col, row, row_h = [], 0, 0, 1
    for w in items:
        tpl = w.get("template")
        src = tpl if tpl else w
        pos = src.get("position") or {}
        width, height = int(pos.get("width", 1)), int(pos.get("height", 1))
        if col + width > 3:
            col, row, row_h = 0, row + row_h, 1
        keys = ("type", "title", "config", "custom") if tpl else ("id", "type", "title", "config", "custom")
        item = {k: src[k] for k in keys if src.get(k) is not None}
        item["position"] = {"col": col, "row": row, "width": width, "height": height}
        widgets.append(item)
        col, row_h = col + width, max(row_h, height)
    return widgets


async def _to_top(bank: Banking, dash: str, widget_id: str | None) -> None:
    try:
        current = await bank.get(f"/dashboards/{dash}")
        ws = current.get("widgets", [])
        if not widget_id or not any(w.get("id") == widget_id for w in ws) or ws[0].get("id") == widget_id:
            return
        first = next(w for w in ws if w.get("id") == widget_id)
        ordered = [first] + [w for w in ws if w.get("id") != widget_id]
        await bank.call("PATCH", f"/dashboards/{dash}", json={"widgets": _layout(ordered)})
    except Exception:  # noqa: BLE001 - the position is cosmetic
        return


def is_alerts_widget(w: dict) -> bool:
    c = w.get("custom") or {}
    return "/api/widgets/alerts" in str((c.get("refresh") or {}).get("url", ""))


async def has_alerts_widget(bank: Banking) -> bool:
    try:
        for d in (await bank.get("/dashboards")).get("items", []):
            ws = d.get("widgets")
            if ws is None:
                ws = (await bank.get(f"/dashboards/{d.get('dashboard_id') or d.get('id')}")).get("widgets", [])
            if any(is_alerts_widget(w) for w in ws):
                return True
    except BankingError:
        return False
    return False


async def _pin_alerts(rec: dict, bank: Banking):
    if await has_alerts_widget(bank):
        raise ActionError(409, "The alerts widget is already on your dashboard")
    return await _pin(rec, bank)


async def _create_dashboard(rec: dict, bank: Banking):
    resp = await bank.call(
        "POST", "/dashboards", json={"name": rec["payload"]["name"][:60]}
    )
    d = resp.json()
    did = d.get("dashboard_id") or d.get("id")
    return {"dashboard_id": did}, f"/dashboard/{did}"


async def _update_dashboard(rec: dict, bank: Banking):
    p = rec["payload"]
    dash = await _default_dashboard(bank, p.get("dashboard_id"))
    body: dict[str, Any] = {}
    if p.get("name"):
        body["name"] = p["name"][:60]
    if p.get("is_default"):
        body["is_default"] = True
    if p.get("widget_order") or p.get("remove_widget_ids") or p.get("add_templates"):
        current = await bank.get(f"/dashboards/{dash}")
        removed = set(p.get("remove_widget_ids") or [])
        by_id = {w["id"]: w for w in current.get("widgets", []) if w["id"] not in removed}
        wanted = p.get("widget_order") or []
        order = [i for i in wanted if i in by_id] + [i for i in by_id if i not in wanted]
        items_in = [by_id[i] for i in order] + [{"template": t} for t in (p.get("add_templates") or [])]
        widgets = _layout(items_in)
        body["widgets"] = widgets
    if not body:
        raise ActionError(422, "nothing to change")
    await bank.call("PATCH", f"/dashboards/{dash}", json=body)
    return {"dashboard_id": dash, "changed": sorted(body)}, f"/dashboard/{dash}"


async def _payment(rec: dict, bank: Banking):
    p = rec["payload"]["payment"]
    query = urlencode({k: v for k, v in p.items() if v not in (None, "")})
    return {"opened_form": True, "executed": False}, f"/payments/new?{query}"


async def _delete_document(rec: dict, bank: Banking):
    doc_id = rec["payload"]["document_id"]
    await bank.call("DELETE", f"/documents/{doc_id}")
    docstore.forget(bank.token or "", doc_id)
    return {"deleted": doc_id}, None


async def _save_rule(rec: dict, bank: Banking):
    p = rec["payload"]
    categorize.add_rule(rec["customer_id"], p["pattern"], p["category"])
    return {"pattern": p["pattern"], "category": p["category"]}, None


async def _save_memory(rec: dict, bank: Banking):
    from . import memory

    p = rec["payload"]
    try:
        entry = memory.add(rec["customer_id"], p["text"], p.get("kind", ""), p.get("replaces"))
    except memory.MemoryProblem as exc:
        raise ActionError(exc.status, exc.detail) from exc
    return {"memory_id": entry["id"], "text": entry["text"]}, None


async def _set_overview(rec: dict, bank: Banking):
    from . import profile

    profile.set_overview(rec["customer_id"], True)
    return {"overview": True}, None


async def _save_goal(rec: dict, bank: Banking):
    from . import planner

    planner.store_goal(rec["customer_id"], rec["payload"])
    return {"goal": rec["payload"]["name"]}, None


async def _save_plan(rec: dict, bank: Banking):
    from . import planner

    planner.store_plan(rec["customer_id"], rec["payload"])
    return {"plan": rec["payload"]["title"], "recipe_id": rec["payload"].get("recipe_id")}, None


async def _web_search(rec: dict, bank: Banking):
    raise ActionError(501, "Web search is not enabled in this deployment")


async def _handoff(rec: dict, bank: Banking):
    p = rec["payload"]
    return {
        "sent": False,
        "mock": True,
        "advisor": p.get("advisor"),
        "summary_items": len(p.get("items", [])),
        "note": "Mock: nothing was sent. In production the summary goes to the advisor's inbox.",
    }, None


async def _watch(rec: dict, bank: Banking):
    return {"active": True, "rule": rec["payload"]["rule"]}, None


HANDLERS: dict[str, Callable[[dict, Banking], Awaitable[tuple[dict, str | None]]]] = {
    "pin_widget": _pin,
    "create_dashboard": _create_dashboard,
    "update_dashboard": _update_dashboard,
    "payment_proposal": _payment,
    "delete_document": _delete_document,
    "save_rule": _save_rule,
    "web_search": _web_search,
    "advisor_handoff": _handoff,
    "create_watch": _watch,
    "pin_alerts_widget": _pin_alerts,
    "save_memory": _save_memory,
    "set_overview": _set_overview,
    "save_goal": _save_goal,
    "save_plan": _save_plan,
}
