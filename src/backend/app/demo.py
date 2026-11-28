
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from datetime import date, timedelta

from . import actions, samples, visitor
from .banking import Banking, BankingError
from .ledger import Ledger

DEFAULT_DELAY = 90
MIN_DELAY, MAX_DELAY = 5, 900
WINDOW_DAYS = 14
BILL_ALERT = {
    "id": "demo-bill-reminder",
    "label": "Bill reminder: tell me before a payment reminder is due",
    "set_up_by": "demo setup",
}
REMINDER_TEXT = re.compile(r"mahnung|mahngeb|zahlungserinnerung|reminder", re.I)
PARTS = re.compile(r"\(CHF\s*([\d'.]+)\)\s*\+\s*Mahngeb\w*\s*CHF\s*([\d'.]+)", re.I)
INVOICE_NO = re.compile(r"Rechnung\s+Nr\.?\s*([\w-]+)", re.I)
KIND_WORDS = (
    ("zahnarzt", "dentist bill"),
    ("arzt", "doctor's bill"),
    ("praxis", "doctor's bill"),
)
_lock = threading.Lock()


def _file(scope: str = ""):
    scope = scope or visitor.current()
    key = hashlib.sha256(scope.encode()).hexdigest()[:24] if scope else "no-visitor"
    return actions.DATA_DIR / "demo" / f"{key}.json"


def _read(scope: str = "") -> dict:
    try:
        return json.loads(_file(scope).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(state: dict, scope: str = "") -> None:
    path = _file(scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def clamp_delay(raw) -> int:
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        return DEFAULT_DELAY
    return max(MIN_DELAY, min(MAX_DELAY, value))


def start(delay=None, now: float | None = None, scope: str = "") -> dict:
    state = {
        "run": secrets.token_hex(4),
        "started_at": time.time() if now is None else now,
        "delay": clamp_delay(delay if delay is not None else DEFAULT_DELAY),
        "alert": BILL_ALERT,
        "scope": visitor.short(scope or visitor.current()),
        "shown": {},
        "closed": {},
    }
    with _lock:
        _write(state, scope)
    return state


def stop(scope: str = "") -> None:
    with _lock:
        _file(scope).unlink(missing_ok=True)


def current(scope: str = "") -> dict | None:
    state = _read(scope)
    return state if state.get("run") else None


def on(scope: str | None = None) -> bool:
    if scope is None:
        from . import visitor

        scope = visitor.current()
    return current(scope) is not None


def view(customer_id: str, now: float | None = None, scope: str = "") -> dict:
    state = current(scope)
    if not state:
        return {"on": False}
    now = time.time() if now is None else now
    due_at = state["started_at"] + state["delay"]
    return {
        "on": True,
        "run": state["run"],
        "delay": state["delay"],
        "elapsed": round(max(0.0, now - state["started_at"]), 1),
        "fire_in": round(max(0.0, due_at - now), 1),
        "shown": customer_id in state.get("shown", {}),
        "closed": customer_id in state.get("closed", {}),
        "alert": state.get("alert"),
    }


def mark(
    customer_id: str, event: str, run: str | None = None, now: float | None = None, scope: str = ""
) -> bool:
    if event not in ("shown", "closed"):
        raise ValueError("event must be shown or closed")
    with _lock:
        state = current(scope)
        if not state or (run and run != state["run"]):
            return False
        bucket = state.setdefault(event, {})
        if customer_id in bucket:
            return False
        bucket[customer_id] = time.time() if now is None else now
        _write(state, scope)
    return True


def _num(raw: str) -> float:
    return float(raw.replace("'", ""))


def _kind(payee: str) -> str:
    low = payee.lower()
    return next((word for key, word in KIND_WORDS if key in low), "bill")


def _short_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


async def reminder(bank: Banking, customer_id: str, today: date) -> dict | None:
    try:
        data = await bank.get(
            "/upcoming-payments",
            {
                "from": today.isoformat(),
                "to": (today + timedelta(days=WINDOW_DAYS)).isoformat(),
            },
        )
    except BankingError:
        return None
    bills = sorted(
        (
            u
            for u in data.get("items", [])
            if u.get("type") in ("qr_bill", "ebill", "domestic")
            and REMINDER_TEXT.search(u.get("description") or "")
        ),
        key=lambda u: u.get("due_date") or "",
    )
    if not bills:
        return None
    bill = bills[0]
    amount = float(bill.get("amount_chf", bill.get("amount", 0)))
    due = date.fromisoformat(bill["due_date"])
    desc = bill.get("description") or ""
    payee = bill.get("payee_name") or ""
    led = Ledger()
    parts = None
    m = PARTS.search(desc)
    if m:
        invoice, fee = _num(m.group(1)), _num(m.group(2))
        if abs(invoice + fee - amount) < 0.005:
            parts = [
                {"label": "Invoice", "value": invoice, "source": "upcoming-payments"},
                {"label": "Reminder fee", "value": fee, "source": "upcoming-payments", "op": "plus"},
            ]
    kind = _kind(payee)
    f_amount = led.add_figure(
        f"{kind.capitalize()}: {payee}, due {due.isoformat()}",
        amount,
        source_api="upcoming-payments",
        parts=parts,
    )
    account_id = bill.get("debit_account_id")
    covered = None
    f_after = None
    try:
        preview = await bank.get(
            f"/accounts/{account_id}/balance-preview", {"to": due.isoformat()}
        )
        accounts = (await bank.get("/accounts")).get("items", [])
        name = next(
            (a.get("name") for a in accounts if a.get("account_id") == account_id),
            account_id,
        )
        point = next(
            (
                p
                for p in preview.get("points", [])
                if p.get("date") == bill["due_date"]
                and abs(abs(float(p.get("amount", 0))) - amount) < 0.005
            ),
            None,
        )
        if point is not None:
            after = float(point["balance"])
            covered = after >= 0
            f_after = led.add_figure(
                f"{name} after this bill on {due.isoformat()}",
                after,
                source_api="balance-preview",
            )
    except (BankingError, KeyError, TypeError, ValueError):
        pass
    if covered is True:
        cover = f"Your balance covers it [{f_after}]."
    elif covered is False:
        cover = f"Your balance would not cover it yet [{f_after}]."
    else:
        cover = ""
    shown = f"{amount:,.2f}".replace(",", "'")
    text = f"Reminder: your {kind} of CHF {shown} [{f_amount}] is due on {_short_date(due)}. {cover}".strip()
    persona = samples.PERSONA_DIR.get(customer_id)
    letter = next(
        (s[0] for s in samples.CATALOG.get(persona or "", []) if s[2] == "reminder"),
        None,
    )
    number = INVOICE_NO.search(desc)
    return {
        "id": f"bill:{bill.get('source_id') or bill['due_date']}",
        "label": "From your reminders",
        "title": f"{kind.capitalize()} due on {_short_date(due)}",
        "text": text,
        "figures": led.figures,
        "payee": payee,
        "amount": round(amount, 2),
        "due_date": bill["due_date"],
        "invoice": number.group(1) if number else None,
        "covered": covered,
        "account_id": account_id,
        "source_id": bill.get("source_id"),
        "letter_sample": letter,
    }
