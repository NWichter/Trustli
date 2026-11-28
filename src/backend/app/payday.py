
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from . import analysis

MONTH_NAMES = [
    "", "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
]
MONTH_NAMES_DE = [
    "", "Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
    "August", "September", "Oktober", "November", "Dezember",
]
THIRTEENTH = re.compile(r"13\.?\s?(monatslohn|ml)|13th", re.I)


def day_label(d: date, lang: str = "en") -> str:
    """25 December / 25. Dezember (the year only when it is not the current one is added by the caller)."""
    return f"{d.day}. {MONTH_NAMES_DE[d.month]}" if lang == "de" else f"{d.day} {MONTH_NAMES[d.month]}"


def month_name(d: date, lang: str = "en") -> str:
    return (MONTH_NAMES_DE if lang == "de" else MONTH_NAMES)[d.month]


def wants_detail(customer_id: str) -> bool:
    from . import profile

    try:
        return "detailed" in (profile.answers_of(customer_id).get("tone") or [])
    except Exception:  # noqa: BLE001 - the preference is optional
        return False


def point_label(description: str, limit: int = 48) -> str:
    payee, _, purpose = (description or "").partition(": ")
    if not purpose:
        payee, purpose = "", description or ""
    purpose = re.split(r"\s[(–—+]|\s-\s", purpose)[0].strip(" ,;")
    if len(purpose) > limit:
        cut = purpose[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
        purpose = cut or purpose[:limit]
    return f"{payee}: {purpose}" if payee and purpose else (payee or purpose)


def main_account(ctx: analysis.Context) -> dict | None:
    return next((a for a in ctx.accounts if a.get("type") == "current"), ctx.accounts[0] if ctx.accounts else None)


def balance_of(acc: dict) -> float:
    return float(acc.get("current_balance_chf", acc.get("current_balance", 0)) or 0)


def next_salary_date(salaries: list[dict], today: date) -> date | None:
    days = sorted(int(r["date"][8:10]) for r in salaries[:3])
    if not days:
        return None
    day = days[len(days) // 2]
    y, m = today.year, today.month
    for _ in range(3):
        try:
            cand = date(y, m, day)
        except ValueError:
            cand = date(y, m, 28)
        if cand >= today:
            return cand
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return None


@dataclass
class Payday:
    main: dict
    until: date
    salary_rows: list[dict]
    salary: float
    thirteenth: bool
    now: float
    points: list[dict] = field(default_factory=list)
    paid: float = 0.0
    end: float = 0.0
    low: float = 0.0
    low_date: str = ""
    found: bool = True

    @property
    def after_salary(self) -> float:
        return round(self.end + self.salary, 2)


async def state(bank, ctx: analysis.Context, today: date) -> Payday | None:
    main = main_account(ctx)
    if not main:
        return None
    acc = main["account_id"]
    start = analysis.same_day_back(today, 13).isoformat()
    rows = await analysis.fetch_bookings(bank, start, today.isoformat(), account=acc, direction="credit")
    salaries = sorted([r for r in rows if r["type"] == "salary" and not THIRTEENTH.search(r["text"])], key=lambda r: r["date"], reverse=True)
    last3 = salaries[:3]
    until = next_salary_date(salaries, today)
    found = until is not None
    if until is None:
        until = today + timedelta(days=30)
    thirteenth = any(
        THIRTEENTH.search(r["text"]) and r["date"][5:7] == f"{until.month:02d}" and int(r["date"][:4]) == until.year - 1
        for r in rows
    )
    prev = await bank.get(f"/accounts/{acc}/balance-preview", {"to": until.isoformat()})
    points = [p for p in prev.get("points", []) if p["date"] <= until.isoformat()]
    now = float(prev.get("current_balance", balance_of(main)))
    end = float(points[-1]["balance"]) if points else now
    low_pt = min(points, key=lambda p: float(p["balance"])) if points else None
    return Payday(
        main=main,
        until=until,
        salary_rows=last3,
        salary=round(float(median(r["amount"] for r in last3)), 2) if last3 else 0.0,
        thirteenth=thirteenth,
        now=now,
        points=points,
        paid=round(sum(abs(float(p["amount"])) for p in points), 2),
        end=end,
        low=min(float(low_pt["balance"]), now) if low_pt else now,
        low_date=low_pt["date"] if low_pt else "",
        found=found,
    )
