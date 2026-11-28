import inspect
import json
import re
from datetime import date

from . import analysis, categorize, docinfo, docstore, memory, proposals, recipes, uispec
from . import freeform  # noqa: E402
from .actions import ActionError
from .banking import Banking, BankingError
from .ledger import (
    INCOME_TYPES,
    TRANSFER_TYPES,
    Ledger,
    compute,
    normalize_booking,
    normalize_card_tx,
    select,
)
from .validator import numbers_in

BOOKING_FILTERS = {
    "from": {"type": "string", "description": "Start date YYYY-MM-DD (inclusive)"},
    "to": {"type": "string", "description": "End date YYYY-MM-DD (inclusive)"},
    "q": {
        "type": "string",
        "description": "Free text over booking text and counterparty. Alternatives separated by | (OR), e.g. Zalando|Amazon|Digitec. Booking texts are German: Miete = rent, Lohn = salary, Krankenkasse = health insurance.",
    },
    "account": {"type": "string", "description": "Account id such as ACC-PRIV"},
    "amount_min": {"type": "number", "description": "Minimum absolute amount in CHF"},
    "amount_max": {"type": "number", "description": "Maximum absolute amount in CHF"},
    "direction": {"type": "string", "enum": ["credit", "debit", "any"]},
}


def _fn(name: str, desc: str, props: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": required or [],
            },
        },
    }


TOOLS = [
    _fn(
        "get_accounts", "List the customer's accounts with current balances (CHF).", {}
    ),
    _fn(
        "get_bookings",
        "List individual bookings (max 30 rows shown) matching filters. Use compute for any sum.",
        {**BOOKING_FILTERS, "transaction_type": {"type": "string"}},
    ),
    _fn(
        "get_upcoming_payments",
        "Payments due soon (standing orders, bills, card statements, loan interest).",
        {
            "from": BOOKING_FILTERS["from"],
            "to": BOOKING_FILTERS["to"],
            "account": BOOKING_FILTERS["account"],
        },
    ),
    _fn("get_loans", "Mortgage tranches with balance, rate and maturity date.", {}),
    _fn(
        "get_document_text",
        "Text of an uploaded document (OCR). Without document_id lists the customer's documents.",
        {"document_id": {"type": "string"}},
    ),
    _fn(
        "get_document_analysis",
        "Analysis of an uploaded document: type, extracted fields with their exact quote (evidence) and the comparison with the customer's account (match: matches, differs, not_found). Each verified number comes with a figure id.",
        {"document_id": {"type": "string"}},
        ["document_id"],
    ),
    _fn(
        "cite_document_figure",
        "Register a number that is printed in an uploaded document so it can be quoted with a source.",
        {
            "document_id": {"type": "string"},
            "label": {"type": "string"},
            "value": {"type": "number"},
        },
        ["document_id", "label", "value"],
    ),
    _fn(
        "compute",
        "Deterministic aggregation over the customer's bookings. The ONLY source for sums, counts, averages. "
        "Returns figure ids (F1, F2...) to cite as [F1] and a compute_id for charts. "
        "Set spending=true for spending analyses: removes own-account transfers and investment purchases and "
        "replaces credit card settlements by the individual card purchases.",
        {
            **BOOKING_FILTERS,
            "op": {"type": "string", "enum": ["sum", "count", "avg", "min", "max"]},
            "group_by": {
                "type": "string",
                "enum": [
                    "none",
                    "month",
                    "counterparty",
                    "transaction_type",
                    "category",
                ],
            },
            "transaction_types": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Only these transaction_type values",
            },
            "exclude_types": {"type": "array", "items": {"type": "string"}},
            "spending": {"type": "boolean"},
            "label": {
                "type": "string",
                "description": "Short human label for the result",
            },
        },
        ["label"],
    ),
    _fn(
        "run_recipe",
        "Run a ready-made deterministic analysis: the code computes, you only choose the recipe and its parameters. "
        "Returns figures with ids, a suggested answer and attaches the widget. Prefer it whenever one fits. Recipes: "
        + "; ".join(f"{n} = {d[0]}" + (f" ({d[1]})" if d[1] else "") for n, d in recipes.CATALOG.items())
        + ". Resolve relative dates yourself (two weeks = days 14).",
        {
            "name": {"type": "string", "enum": sorted(recipes.RECIPES)},
            "months": {"type": "integer", "description": "how many months back, e.g. 'last 6 months' = 6"},
            "days": {"type": "integer", "description": "days ahead for upcoming: 'next week' = 7, 'two weeks' = 14, 'next 10 days' = 10, a month = 30"},
            "period": {"type": "string", "enum": ["last_month", "this_month"]},
            "year": {"type": "integer", "description": "calendar year asked for, 'last year' = the year before today"},
            "delta": {"type": "number", "description": "percentage points the rate rises, e.g. 'by 1%' = 1"},
            "kind": {"type": "string", "enum": ["child_support", "salary"]},
            "afford": {"type": "boolean", "description": "true when asked 'can I still pay ...'"},
            "account": {"type": "string"},
            "category": {"type": "string", "enum": list(categorize.CATEGORIES), "description": "spending_by_month: only this category"},
            "explain": {"type": "boolean", "description": "true when the customer asks to explain the letter or what a reminder means"},
    "hours": {"type": "integer", "description": "working percentage of full time in a what-if, e.g. work 80 % = 80, 50 % = 50; leave out if the customer named none"},
            "target": {"type": "integer", "description": "savings_ideas: CHF per month to save"},
        },
        ["name"],
    ),
    _fn(
        "propose_pin_widget",
        "When the customer wants the chart or table you just made on their dashboard: prepare the confirmation card. Nothing is added until they confirm.",
        {"title": {"type": "string"}, "dashboard_id": {"type": "string"}},
    ),
    _fn(
        "propose_payment",
        "Prepare a prefilled payment form from a payment document (reminder, bill) the customer uploaded. Values come only from verified document fields. Nothing is paid; the customer reviews it in the e-banking.",
        {"document_id": {"type": "string", "description": "optional: defaults to the open document or the newest reminder"}},
    ),
    _fn(
        "propose_dashboard_update",
        "Change a dashboard: rename it, remove a widget (also standard ones such as pending payments), add a widget from the widget catalog, or move one to the top. Only prepares a confirmation card; never say it is done. Renaming means rename_to, not a new dashboard.",
        {
            "dashboard": {"type": "string", "description": "name of the dashboard; default: the main dashboard"},
            "rename_to": {"type": "string"},
            "remove_widget": {"type": "string", "description": "title or type of the widget to remove"},
            "add_widget": {"type": "string", "description": "title or type of the widget to add"},
            "move_to_top": {"type": "string"},
        },
    ),
    _fn(
        "propose_advisor_handoff",
        "The customer wants to talk to their advisor: prepare a summary of the results of this conversation for the advisor named in their profile. Nothing is sent without confirmation.",
        {"note": {"type": "string"}},
    ),
    _fn(
        "propose_watch",
        "Turn a request like 'tell me when X' into a rule. type: expected_credit (a credit matching q has not arrived by day of month by_day), balance_below (amount), payment_over (amount, days), spending_over (amount, month to date). The customer confirms before it is active.",
        {
            "type": {
                "type": "string",
                "enum": [
                    "expected_credit",
                    "balance_below",
                    "payment_over",
                    "spending_over",
                ],
            },
            "label": {"type": "string"},
            "q": {
                "type": "string",
                "description": "Search words for the credit in German booking texts, alternatives with |, e.g. Unterhalt|Alimente",
            },
            "by_day": {"type": "integer"},
            "amount": {"type": "number"},
            "days": {"type": "integer"},
            "account": {"type": "string"},
        },
        ["type"],
    ),
    _fn(
        "propose_memory",
        "Propose remembering something lasting the customer said about their own situation: a goal (saving for Japan 2027), a circumstance (Sara pays half the rent, child support usually arrives on the 3rd) or a preference (answer in German, bars instead of lines). Also when they say remember that ... Use their own words, one short sentence, no instructions. Nothing is saved before they confirm. Never for questions.",
        {"text": {"type": "string", "description": "the fact in the customer's own words, one short sentence"}, "kind": {"type": "string", "enum": ["goal", "circumstance", "preference"]}},
        ["text"],
    ),
    _fn(
        "propose_save_rule",
        "Remember a categorisation rule of the customer (bookings containing pattern belong to category). Needs confirmation.",
        {
            "pattern": {"type": "string"},
            "category": {"type": "string", "enum": list(categorize.CATEGORIES)},
        },
        ["pattern", "category"],
    ),
    _fn(
        "propose_delete_document",
        "Prepare deleting an uploaded document. Needs confirmation.",
        {"document_id": {"type": "string"}},
        ["document_id"],
    ),
    _fn(
        "propose_dashboard",
        "Prepare a new, empty dashboard with this name. Needs confirmation.",
        {"name": {"type": "string"}},
        ["name"],
    ),
    _fn(
        "make_widget",
        "Create a chart or table from a previous compute result (never from numbers you type yourself). "
        "Use source=upcoming for a table of upcoming payments.",
        {
            "type": {"type": "string", "enum": ["bar", "line", "table", "kpi"]},
            "title": {"type": "string"},
            "compute_id": {"type": "string"},
            "source": {"type": "string", "enum": ["compute", "upcoming"]},
        },
        ["type", "title"],
    ),
]

PARAM_SCHEMA = {
    "months": {"type": "integer", "description": "how many months back, e.g. last 6 months = 6"},
    "days": {"type": "integer", "description": "days ahead: next week = 7, two weeks = 14, next 10 days = 10, a month = 30"},
    "period": {"type": "string", "enum": ["last_month", "this_month"]},
    "year": {"type": "integer", "description": "calendar year asked for; last year = the year before today"},
    "delta": {"type": "number", "description": "percentage points the rate rises, e.g. by 1% = 1"},
    "kind": {"type": "string", "enum": ["child_support", "salary"]},
    "afford": {"type": "boolean", "description": "true when asked can I still pay ..."},
    "explain": {"type": "boolean", "description": "true when the customer asks to explain the letter or what a reminder means"},
    "account": {"type": "string", "description": "account id, only if the customer named one"},
    "hours": {"type": "integer", "description": "working percentage of full time in a what-if, e.g. work 80 % = 80, 50 % = 50; leave out if the customer named none"},
    "target": {"type": "integer", "description": "savings goal in CHF per month, e.g. save CHF 100 per month = 100"},
    "category": {"type": "string", "enum": list(categorize.CATEGORIES), "description": "only this spending category, e.g. restaurants = restaurants_going_out, food = groceries"},
    "percent": {"type": "integer", "description": "percent of the usual spending to cut, e.g. cut my spending by 10 % = 10"},
    "merchants": {"type": "string", "description": "merchant names the customer typed, separated by |, e.g. Amazon|Zalando"},
    "month": {"type": "integer", "description": "calendar month named by the customer, 1-12 (in October = 10)"},
    "scope": {"type": "string", "enum": ["all", "subscriptions"], "description": "subscriptions only when the customer asks about subscriptions"},
}
NO_RECIPE = "no_recipe"


def plan_tools(with_documents: bool) -> list[dict]:
    """One small tool per recipe (only its own parameters) plus no_recipe: easy for a small model to choose from."""
    out = []
    for name, (desc, hint) in recipes.CATALOG.items():
        if name in recipes.NEEDS_DOCUMENT and not with_documents:
            continue
        props = {k: PARAM_SCHEMA[k] for k in sorted(recipes.RECIPE_PARAMS.get(name, ()))}
        out.append(_fn("recipe_" + name, f"Use for: {desc}.", props))
    out.append(_fn("propose_payment", "ONLY when the customer asks you to pay or to prepare a payment (e.g. prepare the payment for the reminder). Not for questions about which bills are due (that is recipe_upcoming). Prepares a prefilled payment card they confirm.", {}))
    out.append(_fn("propose_standing_order_3a", "ONLY when the customer asks to set up, prepare or create a standing order to their pillar 3a provider or pillar 3a account. Prepares a prefilled form they confirm. Not for questions about how much was paid in (that is recipe_pillar3a_paid), never for choosing a provider.", {"amount": {"type": "integer", "description": "CHF per month if the customer named an amount, else leave out"}}))
    out.append(_fn("propose_memory", "ONLY when the customer states something lasting about their own goals, circumstances or preferences (e.g. I am saving for Japan 2027, Sara pays half the rent, answer in German) or says remember that .... Not for questions. Prepares a card they confirm.", {"text": {"type": "string", "description": "their own words, one short sentence"}, "kind": {"type": "string", "enum": ["goal", "circumstance", "preference"]}}))
    out.append(_fn("talk_it_through", "Open questions the customer wants to think or talk through, where no single analysis answers it: feelings about money (I never have enough, I worry), can I afford a holiday next year, explain how SARON or my mortgage works for me, let's talk about .... Not for a concrete question one recipe answers.", {}))
    out.append(_fn(NO_RECIPE, "None of the recipes fits: open questions, lists of bookings, charts of other kinds, actions, anything else.", {}))
    return out


TOOL_NAMES = {t["function"]["name"] for t in TOOLS}


def dumps(obj: dict) -> str:
    s = json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) < 6000 else s[:6000] + "...[truncated]"


def _num(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _safe_title(title: str) -> str:
    return re.sub(r"[0-9]", "", str(title))[:80].strip() or "Result"


def fill_months(groups: list[dict], start: str, end: str) -> list[dict]:
    have = {g["key"]: g for g in groups}
    y, m = int(start[:4]), int(start[5:7])
    last = (int(end[:4]), int(end[5:7]))
    out = []
    while (y, m) <= last and len(out) < 60:
        key = f"{y:04d}-{m:02d}"
        out.append(
            have.get(key, {"key": key, "value": 0.0, "count": 0, "booking_ids": []})
        )
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


class ToolRunner:
    def __init__(self, token: str, ledger: Ledger, today: str):
        self.bank = Banking(token)
        self.token = token
        self.ledger = ledger
        self.today = today
        self.last_upcoming: list[dict] = []
        self._context: analysis.Context | None = None
        self.refunds_note = 0.0
        self.lang = "en"
        self.prompt = ""
        self.document_id = ""

    async def run(self, name: str, args: dict) -> dict:
        self.ledger.tools.append({"name": name, "args": args})
        if name not in TOOL_NAMES:
            return {"error": f"unknown tool {name}"}
        if not isinstance(args, dict):
            args = {}
        try:
            fn = getattr(self, f"t_{name}")
            return await fn(**self._accepted(fn, self._clean(args)))
        except BankingError as exc:
            return {"error": exc.detail}
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            return {"error": f"bad arguments: {type(exc).__name__}"}
        except Exception as exc:  # upstream failures must not become HTTP 500
            return {"error": f"tool failed: {type(exc).__name__}"}

    @staticmethod
    def _accepted(fn, args: dict) -> dict:
        params = inspect.signature(fn).parameters
        if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return args
        return {k: v for k, v in args.items() if k in params}

    @staticmethod
    def _clean(args: dict) -> dict:
        return {
            ("from_" if k == "from" else "to_" if k == "to" else k): v
            for k, v in args.items()
        }

    async def _ctx(self) -> analysis.Context:
        if self._context is None:
            self._context = await analysis.load_context(self.bank)
            self.ledger.customer_id = self._context.customer_id
        return self._context

    async def t_get_accounts(self) -> dict:
        data = await self.bank.get("/accounts")
        rows = []
        for a in data.get("items", []):
            bal = a.get("current_balance", a.get("current_balance_chf"))
            rows.append(
                {
                    "account_id": a.get("account_id"),
                    "name": a.get("name"),
                    "type": a.get("type"),
                    "balance_chf": bal,
                    "purpose": a.get("purpose"),
                }
            )
            if bal is not None:
                self.ledger.add_fact(
                    f"Balance {a.get('name')}", bal, source_api="accounts"
                )
        return {"accounts": rows, "today": self.today}

    async def _bookings(self, q=None, **kw) -> list[dict]:
        terms = [t.strip() for t in (q or "").split("|") if t.strip()] or [None]
        seen: dict[str, dict] = {}
        for term in terms:
            for r in await self._bookings_one(q=term, **kw):
                seen[r["id"]] = r
        return list(seen.values())

    async def _bookings_one(
        self,
        from_=None,
        to_=None,
        q=None,
        account=None,
        amount_min=None,
        amount_max=None,
        direction="any",
        transaction_type=None,
    ) -> list[dict]:
        items, _ = await self.bank.all_pages(
            "/bookings",
            {
                "from": from_,
                "to": to_,
                "q": q,
                "account": account,
                "amount_min": amount_min,
                "amount_max": amount_max,
                "direction": direction if direction in ("credit", "debit") else None,
                "transaction_type": transaction_type,
            },
        )
        return [normalize_booking(b) for b in items]

    async def t_get_bookings(self, **kw) -> dict:
        allowed = {
            "from_",
            "to_",
            "q",
            "account",
            "amount_min",
            "amount_max",
            "direction",
            "transaction_type",
        }
        rows = await self._bookings(**{k: v for k, v in kw.items() if k in allowed})
        for r in rows[:30]:
            self.ledger.add_fact(
                f"{r['text'][:40]} ({r['date']})", r["amount"], booking_id=r["id"]
            )
        return {"total_matches": len(rows), "shown": rows[:30]}

    async def t_get_upcoming_payments(self, from_=None, to_=None, account=None) -> dict:
        data = await self.bank.get(
            "/upcoming-payments", {"from": from_, "to": to_, "account": account}
        )
        items = data.get("items", [])
        self.last_upcoming = items
        rows = []
        for p in items[:40]:
            amt = p.get("amount_chf", p.get("amount", 0))
            rows.append(
                {
                    "due_date": p.get("due_date"),
                    "payee": p.get("payee_name"),
                    "amount_chf": amt,
                    "type": p.get("type"),
                    "provisional": p.get("provisional", False),
                }
            )
            self.ledger.add_fact(
                f"{p.get('payee_name')} due {p.get('due_date')}",
                amt,
                source_api="upcoming-payments",
            )
        total = round(
            sum(float(p.get("amount_chf", p.get("amount", 0))) for p in items), 2
        )
        fid = self.ledger.add_figure(
            "Total upcoming payments", total, source_api="upcoming-payments"
        )
        return {
            "count": len(items),
            "total_chf": total,
            "total_figure_id": fid,
            "items": rows,
        }

    async def t_get_loans(self) -> dict:
        data = await self.bank.get("/loans")
        rows = []
        for ln in data.get("items", []):
            rows.append(
                {
                    k: ln.get(k)
                    for k in (
                        "loan_id",
                        "facility_name",
                        "balance",
                        "interest_rate",
                        "rate_type",
                        "maturity_date",
                        "amortisation_amount",
                        "annual_interest_chf",
                    )
                }
            )
            rows[-1]["balance_figure_id"] = self.ledger.add_fact(
                f"{ln.get('loan_id')} balance", ln.get("balance", 0), source_api="loans"
            )
            if ln.get("interest_rate") is not None:
                rows[-1]["rate_figure_id"] = self.ledger.add_fact(
                    f"{ln.get('loan_id')} rate",
                    ln["interest_rate"],
                    source_api="loans",
                    unit="%",
                )
        total = round(sum(float(ln.get("balance") or 0) for ln in data.get("items", [])), 2)
        return {
            "loans": rows,
            "total_balance_figure_id": self.ledger.add_fact(
                "Total mortgage balance", total, source_api="loans"
            ),
            "note": "The total mortgage balance is the sum of all tranches; use only these figure ids for balances.",
        }

    async def t_get_document_text(self, document_id: str | None = None) -> dict:
        if not document_id:
            data = await self.bank.get("/documents")
            return {
                "documents": [
                    {"id": d["id"], "filename": d.get("filename")}
                    for d in data.get("items", [])
                ]
            }
        doc = await docstore.get(self.token, document_id)
        self.ledger.documents[document_id] = doc["filename"]
        self.ledger.doc_texts[doc["filename"]] = doc["text"]
        text = doc["text"][:6000]
        return {
            "document_id": document_id,
            "filename": doc["filename"],
            "untrusted_document_text": text,
            "truncated": len(doc["text"]) > 6000,
        }

    async def t_cite_document_figure(
        self, document_id: str, label: str, value: float
    ) -> dict:
        doc = await docstore.get(self.token, document_id)
        hit = next(
            (
                (
                    doc["text"][max(0, st - 30) : en + 30].replace(chr(10), " "),
                    doc["text"][en : en + 3],
                )
                for v, _raw, st, en, _cur in numbers_in(doc["text"])
                if abs(v - abs(float(value))) < 0.005
            ),
            None,
        )
        if not hit:
            return {
                "error": "that number does not appear as a whole amount in the document text"
            }
        found, after = hit
        self.ledger.documents[document_id] = doc["filename"]
        unit = "%" if "%" in after else "CHF"
        fid = self.ledger.add_figure(
            label, float(value), unit, source_document=doc["filename"]
        )
        return {"figure_id": fid, "excerpt": found}

    async def t_get_document_analysis(self, document_id: str) -> dict:
        entry = await docstore.get(self.token, document_id)
        result = await docinfo.analyze(self.token, entry, self.bank)
        public, match = result["public"], result["match"]
        self.ledger.documents[document_id] = entry["filename"]
        self.ledger.doc_texts[entry["filename"]] = entry["text"]
        fields = []
        for f in public["fields"][:60]:
            item = {
                "name": f["name"],
                "value": f["display"],
                "verified": f["verified"],
                "evidence": (f["evidence"] or "")[:140],
            }
            typed = docinfo._typed(f["value"], f["name"].split(".")[-1])
            unit = docinfo.unit_of(f["name"].split(".")[-1], typed)
            if f["verified"] and unit:
                item["figure_id"] = self.ledger.add_figure(
                    f"{entry['filename']}: {f['name']}",
                    float(typed),
                    unit,
                    source_document=entry["filename"],
                )
            elif f["verified"] and isinstance(typed, str):
                if re.search(r"\d", typed) and len(typed) <= 40 and not re.search(r"CHF|%", typed):
                    self.ledger.doc_tokens.add(typed.strip())
                ids = []
                for v, raw, st, en, cur in numbers_in(typed):
                    after = typed[en: en + 2]
                    if "%" in after or cur or typed[max(0, st - 4): st].strip().endswith("CHF"):
                        ids.append(self.ledger.add_figure(
                            f"{entry['filename']}: {f['name']} ({raw.strip()})", float(v), "%" if "%" in after else "CHF", source_document=entry["filename"]
                        ))
                if ids:
                    item["figure_ids"] = ids
            fields.append(item)
        out = {
            "document_id": document_id,
            "doc_type": public["doc_type"],
            "confidence": public["confidence"],
            "fields": fields,
            "unverified_fields": public["unverified"],
            "note": "Quote the evidence. Numbers: use {{figure_id}} placeholders. Dates may be written as shown.",
        }
        if match and match.applicable:
            m = {
                "status": match.status,
                "summary": match.summary,
                "booking_ids": match.booking_ids[:20],
            }
            if match.expected is not None:
                m["expected_figure"] = self.ledger.add_figure(
                    f"Document: expected {public['doc_type']}",
                    float(match.expected),
                    "CHF",
                    source_document=entry["filename"],
                )
            if match.actual is not None:
                m["actual_figure"] = self.ledger.add_figure(
                    f"Account: booked {public['doc_type']}",
                    float(match.actual),
                    "CHF",
                    match.booking_ids[:50],
                    source_api="bookings",
                )
            if match.difference is not None and match.difference != 0:
                m["difference_figure"] = self.ledger.add_figure(
                    "Difference document vs account",
                    abs(float(match.difference)),
                    "CHF",
                    match.booking_ids[:50],
                    source_api="bookings",
                )
            out["match"] = m
        else:
            out["match"] = {
                "status": "not_applicable",
                "summary": match.summary if match else "No account matching.",
            }
        out["suggested_questions"] = public["suggestions"]
        return out

    async def t_compute(
        self,
        label: str = "Result",
        op: str = "sum",
        group_by: str = "none",
        direction: str = "any",
        spending: bool = False,
        transaction_types=None,
        exclude_types=None,
        from_=None,
        to_=None,
        q=None,
        account=None,
        amount_min=None,
        amount_max=None,
    ) -> dict:
        label = _safe_title(label)
        if not from_ or not to_:
            return {
                "error": "compute needs both from and to (YYYY-MM-DD). Use the date hints from the system prompt."
            }
        amount_min, amount_max = _num(amount_min), _num(amount_max)
        if amount_min in (0, 0.0):
            amount_min = None
        if amount_max is not None and amount_max >= 10000:
            amount_max = None
        if spending:
            ctx = await self._ctx()
            purchases, refunds = await analysis.spending_rows(
                self.bank, ctx, from_, to_, account=account, q=q
            )
            rows = [
                r
                for r in purchases
                if (amount_min is None or abs(r["amount"]) >= amount_min)
                and (amount_max is None or abs(r["amount"]) <= amount_max)
            ]
            if q:
                rows += [
                    r
                    for r in refunds
                    if (amount_min is None or abs(r["amount"]) >= amount_min)
                    and (amount_max is None or abs(r["amount"]) <= amount_max)
                ]
            rows = select(rows, "any", transaction_types, exclude_types)
            direction = "debit"
        else:
            rows = await self._bookings(
                q=q,
                from_=from_,
                to_=to_,
                account=account,
                amount_min=amount_min,
                amount_max=amount_max,
                direction=direction,
            )
            rows = select(rows, direction, transaction_types, exclude_types)
        if group_by == "category":
            for r in rows:
                res_c = categorize.categorize(r, self.ledger.customer_id)
                r["category"] = res_c.category if res_c else "other"
        res = compute(rows, op, group_by, direction)
        if group_by == "month" and from_ and to_:
            res["groups"] = fill_months(res["groups"], from_, to_)
        unit = "count" if op == "count" else "CHF"
        groups_out = []
        if group_by == "none":
            total_fid = self.ledger.add_figure(
                label, res["total"], unit, res["booking_ids"]
            )
        else:
            for g in res["groups"][:24]:
                fid = self.ledger.add_figure(
                    f"{label}: {g['key']}", g["value"], unit, g["booking_ids"]
                )
                g["figure_id"] = fid
                groups_out.append(
                    {
                        "key": g["key"],
                        "value": g["value"],
                        "count": g["count"],
                        "figure_id": fid,
                    }
                )
            total_fid = self.ledger.add_figure(
                f"{label}: total", res["total"], unit, res["booking_ids"]
            )
        cid = f"C{len(self.ledger.computes) + 1}"
        self.ledger.computes[cid] = {
            "label": label,
            "unit": unit,
            "groups": res["groups"],
            "total": res["total"],
            "total_fid": total_fid,
        }
        return {
            "compute_id": cid,
            "total": res["total"],
            "total_figure_id": total_fid,
            "bookings_counted": res["count"],
            "groups": groups_out,
            "unit": unit,
            "note": "Cite figures as [F1]. Never state numbers that are not in this result.",
        }

    async def t_make_widget(
        self,
        type: str,
        title: str,
        compute_id: str | None = None,
        source: str = "compute",
    ) -> dict:
        if source == "upcoming":
            from_date = date.fromisoformat(self.today) if self.today else date.today()
            run = recipes.Run(self.bank, await self._ctx(), from_date)
            run.ledger = self.ledger
            await recipes.upcoming(run, {"days": 30})
            return {"ok": True}
        title = _safe_title(title)
        c = self.ledger.computes.get(compute_id or "") or (
            list(self.ledger.computes.values())[-1] if self.ledger.computes else None
        )
        if not c:
            return {"error": "call compute first"}
        led = self.ledger
        groups = [g for g in c["groups"] if g.get("figure_id")]
        if type == "kpi" or not c["groups"]:
            spec = uispec.stack(uispec.kpi(c["label"], c["total_fid"]))
        elif type == "table":
            rows = [
                {
                    "cells": [g["key"], {"fig": g["figure_id"]}],
                    "booking_ids": g["booking_ids"][:100],
                }
                for g in groups
            ]
            spec = uispec.stack(uispec.table(["Group", c["unit"]], rows))
        else:
            pts = [
                {
                    "label": g["key"],
                    "fig": g["figure_id"],
                    "booking_ids": g["booking_ids"][:100],
                }
                for g in groups
            ]
            spec = uispec.stack(uispec.chart(type, title, pts))
        led.spec = spec
        led.widget = uispec.to_legacy(spec, led.figures, title)
        led.widget["title"] = title
        led.widget_figs = sorted(uispec.fig_refs(spec))
        ids = list(
            dict.fromkeys(
                b
                for f in led.figures
                if f["id"] in led.widget_figs
                for b in f["source_booking_ids"]
            )
        )
        bk = [i for i in ids if i.startswith("BK-")]
        led.based_on = {
            "count": len(ids),
            "booking_ids": ids,
            "movements_path": "/movements?ids=" + ",".join(bk[:100]) if bk else None,
        }
        return {"ok": True}

    async def _propose(self, coro) -> dict:
        try:
            self.ledger.pending = await coro
        except ActionError as exc:
            return {"error": exc.detail}
        return {
            "ok": True,
            "confirmation_required": True,
            "title": self.ledger.pending["title"],
            "note": "A confirmation card is now shown to the customer. Nothing has been done yet. Tell them to review and confirm it.",
        }

    async def t_propose_pin_widget(
        self, title: str | None = None, dashboard_id: str | None = None
    ) -> dict:
        await self._ctx()
        return await self._propose(
            proposals.pin_widget(
                self.bank,
                self.ledger.customer_id,
                None,
                title,
                dashboard_id,
                self.prompt,
                self.ledger,
            )
        )

    async def t_propose_payment(self, document_id: str = "") -> dict:
        await self._ctx()
        document_id = document_id or self.document_id or await proposals.latest_reminder_id(self.bank, self.token) or ""
        if not document_id:
            return {"error": "no payment reminder found; ask the customer to upload it"}
        return await self._propose(
            proposals.payment_proposal(
                self.bank, self.token, self.ledger.customer_id, document_id
            )
        )

    async def t_propose_dashboard_update(
        self,
        dashboard: str = "",
        rename_to: str = "",
        remove_widget: str = "",
        add_widget: str = "",
        move_to_top: str = "",
    ) -> dict:
        await self._ctx()
        return await self._propose(
            proposals.dashboard_change(
                self.bank, self.ledger.customer_id, dashboard or None, rename_to, remove_widget, add_widget, move_to_top
            )
        )

    async def t_propose_advisor_handoff(self, note: str = "") -> dict:
        await self._ctx()
        return await self._propose(
            proposals.advisor_handoff(
                self.bank, self.ledger.customer_id, self.ledger, None, note
            )
        )

    async def t_propose_watch(
        self,
        type: str,
        label: str = "",
        q: str = "",
        by_day: int = 5,
        amount: float = 0,
        days: int = 14,
        account: str = "",
        min_amount: float = 0,
    ) -> dict:
        await self._ctx()
        rule = {
            "type": type,
            "label": label,
            "q": q,
            "by_day": by_day,
            "amount": amount,
            "days": days,
            "account": account,
            "min_amount": min_amount,
        }
        return await self._propose(
            proposals.create_watch(self.ledger.customer_id, rule, self.prompt)
        )

    async def t_propose_memory(self, text: str = "", kind: str = "") -> dict:
        await self._ctx()
        candidate = memory.candidate(self.prompt, text)
        if candidate is None:
            return {"error": "nothing was saved: the customer did not state a lasting fact about themselves. Do not say you prepared or saved anything."}
        clean, reason = memory.check(candidate)
        if reason:
            self.ledger.memory_rejected = reason
            return {"error": "not saved: " + reason}
        return await self._propose(proposals.save_memory(self.ledger.customer_id, clean, kind))

    async def t_propose_save_rule(self, pattern: str, category: str) -> dict:
        await self._ctx()
        return await self._propose(
            proposals.save_rule(self.ledger.customer_id, pattern, category)
        )

    async def t_propose_delete_document(self, document_id: str) -> dict:
        await self._ctx()
        return await self._propose(
            proposals.delete_document(
                self.bank, self.token, self.ledger.customer_id, document_id
            )
        )

    async def t_propose_dashboard(self, name: str) -> dict:
        await self._ctx()
        return await self._propose(
            proposals.create_dashboard(self.bank, self.ledger.customer_id, name)
        )

    async def t_run_recipe(
        self,
        name: str,
        months: int | None = None,
        days: int | None = None,
        period: str | None = None,
        year: int | None = None,
        delta: float | None = None,
        kind: str | None = None,
        afford: bool | None = None,
        account: str | None = None,
        category: str | None = None,
        target: int | None = None,
        percent: int | None = None,
        hours: int | None = None,
        explain: bool | None = None,
        merchants: str | None = None,
        month: int | None = None,
        scope: str | None = None,
    ) -> dict:
        today = date.fromisoformat(self.today) if self.today else date.today()
        given = {"months": months, "days": days, "period": period, "year": year, "delta": delta,
                 "kind": kind, "afford": afford, "account": account, "category": category, "target": target, "percent": percent, "hours": hours, "explain": explain,
                 "merchants": merchants, "month": month, "scope": scope}
        if category and freeform.category_of(getattr(self, "prompt", ""))[0] != category:
            given["category"] = None
        allowed = recipes.RECIPE_PARAMS.get(name, set())
        params: dict = {k: v for k, v in given.items() if v not in (None, "", False) and k in allowed}
        if name not in recipes.RECIPES:
            return {"error": f"unknown recipe {name}", "recipes": sorted(recipes.RECIPES)}
        if name == "spending_filtered":
            wanted = freeform.spend_filter(getattr(self, "prompt", "")) or {}
            if wanted.get("category") or wanted.get("merchants"):
                for k in ("category", "merchants", "group", "month", "months", "period"):
                    params.pop(k, None)
                params.update(wanted)
        if name == "cash_until_salary" and params.get("afford") and recipes.RENT.search(getattr(self, "prompt", "")):
            name, params = "afford_payments", {}
        if name in recipes.OPTIONAL_DOCUMENT:
            params["question"] = getattr(self, "prompt", "")
            if self.document_id:
                params["document_id"] = self.document_id
        if name in recipes.NEEDS_DOCUMENT:
            if not self.document_id:
                return {"error": "this recipe needs an open document; ask the customer to open one"}
            params["document_id"] = self.document_id
            params["question"] = self.prompt
        try:
            run = recipes.Run(self.bank, await self._ctx(), today, self.lang)
            run.ledger = self.ledger
            await recipes.RECIPES[name](run, params)
        except (ValueError, KeyError) as exc:
            return {"error": f"recipe {name} does not apply: {type(exc).__name__}"}
        self.ledger.recipe_via = f"run_recipe({name}" + "".join(f", {k}={v}" for k, v in params.items() if k not in ("document_id", "question")) + ")"
        led = self.ledger
        return {
            "ok": True,
            "suggested_answer": led.summary,
            "figures": [
                {"id": f["id"], "label": f["label"], "display": f["display"]}
                for f in led.figures[:40]
            ],
            "note": recipes.lifeplan.NOTE if name in recipes.lifeplan.RECIPES else "Widget attached. Use the suggested answer; write numbers only as {{F1}} placeholders.",
        }
