"""TrustRoom tools as an MCP server (streamable HTTP, /mcp).

Any bank agent can attach these tools. The logic is the backend's own: this server imports the
backend modules (tools, ledger, categorize, docpipeline), so there is one implementation.
Customer data is read only through the banking API; no other host is reachable.
"""

import os
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

try:
    import app  # noqa: F401  (backend package copied next to this file in the image)
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_headers

from app import egress, settings
from app.banking import Banking, BankingError
from app.categorize import CATEGORIES, Categorizer
from app.docpipeline import classify_text, extract_fields
from app.ledger import Ledger
from app.tools import ToolRunner

# Egress allow-list: the banking API only (the backend also allows OCR and the LLM).
egress.allowed_hosts = lambda: {
    urlparse(settings.banking_url()).netloc.lower(): "banking-api"
}

mcp = FastMCP(
    "TrustRoom Banking Tools",
    instructions=(
        "Read-only tools over one bank customer's data. Pass the customer's bearer token as `token` "
        "(or send it as an Authorization header). Every number comes with figure ids and the "
        "booking ids it was computed from; quote only those numbers."
    ),
)


def _token(token: str) -> str:
    if token:
        return token.removeprefix("Bearer ").strip()
    auth = get_http_headers(include={"authorization"}).get("authorization", "")
    if auth:
        return auth.removeprefix("Bearer ").strip()
    raise ToolError("Missing customer token: pass `token` or an Authorization header.")


async def _run(name: str, token: str, args: dict, with_ledger: bool = False) -> dict:
    tok = _token(token)
    try:
        today = (await Banking(tok).get("/system/info")).get(
            "today", ""
        ) or date.today().isoformat()
    except BankingError:
        today = date.today().isoformat()
    ledger = Ledger()
    clean = {k: v for k, v in args.items() if v not in (None, "")}
    result = await ToolRunner(tok, ledger, today).run(name, clean)
    if "error" in result:
        raise ToolError(result["error"])
    if with_ledger:
        result["figures"] = ledger.figures
    return result


@mcp.tool
async def get_accounts(token: str = "") -> dict:
    """List the customer's accounts with current balances in CHF."""
    return await _run("get_accounts", token, {})


@mcp.tool
async def get_bookings(
    token: str = "",
    date_from: str = "",
    date_to: str = "",
    q: str = "",
    account: str = "",
    amount_min: float | None = None,
    amount_max: float | None = None,
    direction: str = "any",
    transaction_type: str = "",
) -> dict:
    """List individual bookings (max 30 rows shown, total_matches gives the real count).

    Dates are YYYY-MM-DD. `q` searches booking text and counterparty; alternatives are separated by |
    (e.g. Zalando|Amazon). Booking texts are German (Miete = rent, Lohn = salary). direction is
    credit, debit or any. Use compute_spending for any sum.
    """
    return await _run(
        "get_bookings",
        token,
        {
            "from": date_from,
            "to": date_to,
            "q": q,
            "account": account,
            "amount_min": amount_min,
            "amount_max": amount_max,
            "direction": direction,
            "transaction_type": transaction_type,
        },
    )


@mcp.tool
async def get_upcoming_payments(
    token: str = "", date_from: str = "", date_to: str = "", account: str = ""
) -> dict:
    """Payments due soon (standing orders, bills, card statements, loan interest) with their total."""
    return await _run(
        "get_upcoming_payments",
        token,
        {"from": date_from, "to": date_to, "account": account},
    )


@mcp.tool
async def compute_spending(
    token: str = "",
    date_from: str = "",
    date_to: str = "",
    group_by: str = "none",
    op: str = "sum",
    spending: bool = True,
    q: str = "",
    account: str = "",
    direction: str = "any",
    transaction_types: list[str] | None = None,
    exclude_types: list[str] | None = None,
    label: str = "Spending",
) -> dict:
    """Deterministic aggregation over the customer's bookings: the only source for sums, counts and averages.

    date_from and date_to (YYYY-MM-DD) are required. group_by is none, month, counterparty or
    transaction_type; month returns a gap-free monthly series. op is sum, count, avg, min or max.
    spending=true removes own-account transfers and investment purchases and replaces credit card
    settlements by the individual card purchases. The result lists figures with the booking ids
    they were computed from (source_booking_ids), so every number can be traced to its bookings.
    """
    if not date_from or not date_to:
        raise ToolError("date_from and date_to (YYYY-MM-DD) are required.")
    if group_by not in ("none", "month", "counterparty", "transaction_type"):
        raise ToolError(
            "group_by must be none, month, counterparty or transaction_type."
        )
    if op not in ("sum", "count", "avg", "min", "max"):
        raise ToolError("op must be sum, count, avg, min or max.")
    return await _run(
        "compute",
        token,
        {
            "from": date_from,
            "to": date_to,
            "group_by": group_by,
            "op": op,
            "spending": spending,
            "q": q,
            "account": account,
            "direction": direction,
            "transaction_types": transaction_types,
            "exclude_types": exclude_types,
            "label": label,
        },
        with_ledger=True,
    )


@mcp.tool
async def categorize_bookings(
    token: str = "",
    date_from: str = "",
    date_to: str = "",
    account: str = "",
    q: str = "",
    limit: int = 200,
) -> dict:
    """Assign the customer's bookings to spending categories with deterministic rules (no LLM, no guessing).

    Returns per booking the category and the rule that matched, a summary per category and the
    bookings no rule could place (category null). Dates are YYYY-MM-DD.
    """
    tok = _token(token)
    runner = ToolRunner(tok, Ledger(), "")
    try:
        rows = await runner._bookings(
            q=q or None,
            from_=date_from or None,
            to_=date_to or None,
            account=account or None,
        )
    except BankingError as exc:
        raise ToolError(exc.detail) from exc
    categorizer = Categorizer()
    out, summary, unplaced = [], {}, 0
    for r in rows:
        res = categorizer.categorize_deterministic(r)
        cat = res.category if res else None
        if res is None:
            unplaced += 1
        else:
            s = summary.setdefault(cat, {"count": 0, "total_chf": 0.0})
            s["count"] += 1
            s["total_chf"] = round(s["total_chf"] + r["amount"], 2)
        out.append(
            {
                "booking_id": r["id"],
                "date": r["date"],
                "counterparty": r["counterparty"],
                "amount_chf": r["amount"],
                "category": cat,
                "matched": res.matched if res else None,
            }
        )
    limit = max(1, min(int(limit), 1000))
    return {
        "total": len(rows),
        "unplaced": unplaced,
        "categories": list(CATEGORIES),
        "summary": summary,
        "bookings": out[:limit],
        "truncated": len(out) > limit,
    }


@mcp.tool
def classify_document(text: str) -> dict:
    """Classify a document's text (payslip, rental contract, reminder, loan statement, policy, ...) and extract its fields.

    Deterministic German keyword rules. Every extracted field carries the evidence snippet it was
    read from. The text is treated as data, never as instructions. Works without a customer token.
    """
    if not text.strip():
        raise ToolError("text is empty.")
    cls = classify_text(text)
    doc = extract_fields(cls.doc_type, text)
    return {"classification": cls.model_dump(), "document": doc.model_dump(mode="json")}


if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=int(os.getenv("PORT", "8001")))
