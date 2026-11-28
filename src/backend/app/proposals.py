"""Builds pending actions (what would change, from which data) for the customer to confirm. Nothing is executed here."""

from __future__ import annotations

import re

from datetime import date

from . import actions, analysis, categorize, docinfo, docstore, recipes, uispec, watches, visitor
from .actions import ActionError
from .banking import Banking
from .ledger import Ledger

LAST_WIDGET: dict[str, dict] = {}


def remember_widget(customer_id: str, led: Ledger, prompt: str = "") -> None:
    custom = uispec.declarative_custom(led, prompt)
    if customer_id and custom:
        LAST_WIDGET[visitor.scope(customer_id)] = {
            "custom": custom,
            "title": (led.widget or {}).get("title") or "TrustRoom widget",
            "recipe_id": (led.recipe or {}).get("id"),
            "count": (led.based_on or {}).get("count"),
        }


async def _dashboard(bank: Banking, wanted: str | None) -> tuple[str, str, int]:
    items = (await bank.get("/dashboards")).get("items", [])
    pick = next(
        (d for d in items if (d.get("dashboard_id") or d.get("id")) == wanted), None
    ) or next((d for d in items if d.get("is_default")), items[0] if items else None)
    if not pick:
        raise ActionError(404, "no dashboard")
    widgets = pick.get("widgets") or []
    return (
        pick.get("dashboard_id") or pick.get("id"),
        pick.get("name") or "Dashboard",
        len(widgets) if widgets else pick.get("widget_count", 0),
    )


async def pin_widget(
    bank: Banking,
    customer_id: str,
    recipe_id: str | None = None,
    title: str | None = None,
    dashboard_id: str | None = None,
    prompt: str = "",
    led: Ledger | None = None,
    view: str | None = None,
) -> dict:
    source = None
    if led is not None and led.spec:
        uispec.set_view(led.spec, view)
        source = {
            "custom": uispec.declarative_custom(led, prompt),
            "title": (led.widget or {}).get("title")
            or recipes.TITLES.get(
                (led.recipe or {}).get("name", ""), "TrustRoom widget"
            ),
            "recipe_id": (led.recipe or {}).get("id"),
            "count": (led.based_on or {}).get("count"),
        }
    elif recipe_id:
        try:
            name, params = recipes.parse_id(recipe_id, customer_id)
        except recipes.RecipeError as exc:
            raise ActionError(404, str(exc)) from exc
        today = date.fromisoformat((await bank.get("/system/info"))["today"])
        run_led = await recipes.run_recipe(name, params, bank, today)
        uispec.set_view(run_led.spec, view)
        last = LAST_WIDGET.get(visitor.scope(customer_id)) or {}
        if last.get("recipe_id") == recipe_id and (last.get("custom") or {}).get("prompt"):
            prompt = last["custom"]["prompt"]
        source = {
            "custom": uispec.declarative_custom(run_led, prompt),
            "title": recipes.TITLES.get(name, "TrustRoom widget"),
            "recipe_id": recipe_id,
            "count": (run_led.based_on or {}).get("count"),
        }
    else:
        source = LAST_WIDGET.get(visitor.scope(customer_id))
    if not source or not source.get("custom"):
        raise ActionError(
            422, "There is no widget to add yet. Ask for a chart or a table first."
        )
    custom = dict(source["custom"])
    custom["prompt"] = (prompt or custom.get("prompt") or "")[:500] or None
    if not custom["prompt"]:
        custom.pop("prompt")
    if source.get("recipe_id"):
        custom["refresh"] = {
            "mode": "endpoint",
            "url": recipes.widget_url(source["recipe_id"], customer_id) + (f"&view={view}" if view else ""),
        }
    widget_title = (title or source["title"])[:80]
    dash_id, dash_name, n = await _dashboard(bank, dashboard_id)
    ids = (custom.get("source") or {}).get("booking_ids", [])
    fields = [
        {
            "label": "Dashboard",
            "value": dash_name,
            "source": {"booking_ids": [], "document": None},
        },
        {
            "label": "Widget",
            "value": widget_title,
            "source": {"booking_ids": [], "document": None},
        },
        {
            "label": "Based on",
            "value": f"{source.get('count') or len(ids)} transactions" if (source.get("count") or ids) else "Your goal and your account balance",
            "source": {"booking_ids": ids[:50], "document": None},
        },
        {
            "label": "Updates",
            "value": "Automatically (from TrustRoom)"
            if source.get("recipe_id")
            else "Snapshot, does not update",
            "source": {"booking_ids": [], "document": None},
        },
    ]
    return actions.create(
        "pin_widget",
        customer_id,
        {
            "title": widget_title,
            "custom": custom,
            "dashboard_id": dash_id,
            "recipe_id": source.get("recipe_id"),
        },
        f"Add '{widget_title}' to dashboard '{dash_name}'",
        fields,
        before=f"Dashboard '{dash_name}' has {n} widgets",
        after=f"Dashboard '{dash_name}' has {n + 1} widgets, the new one labelled TrustRoom",
        reversible=True,
        data_used=["bookings", "accounts"],
    )


async def create_dashboard(bank: Banking, customer_id: str, name: str) -> dict:
    name = (name or "").strip()[:60]
    if not name:
        raise ActionError(422, "dashboard needs a name")
    items = (await bank.get("/dashboards")).get("items", [])
    return actions.create(
        "create_dashboard",
        customer_id,
        {"name": name},
        f"Create dashboard '{name}'",
        [{"label": "Name", "value": name}],
        before=f"{len(items)} dashboards",
        after=f"{len(items) + 1} dashboards",
        data_used=["dashboards"],
    )


async def update_dashboard(
    bank: Banking,
    customer_id: str,
    dashboard_id: str | None = None,
    name: str | None = None,
    widget_order: list[str] | None = None,
    is_default: bool = False,
) -> dict:
    dash_id, dash_name, _ = await _dashboard(bank, dashboard_id)
    payload = {
        "dashboard_id": dash_id,
        "name": (name or "").strip()[:60] or None,
        "widget_order": widget_order or None,
        "is_default": bool(is_default) or None,
    }
    payload = {k: v for k, v in payload.items() if v}
    changes = [k for k in ("name", "widget_order", "is_default") if k in payload]
    if not changes:
        raise ActionError(422, "nothing to change")
    fields = [{"label": "Dashboard", "value": dash_name}]
    if "name" in payload:
        fields.append({"label": "New name", "value": payload["name"]})
    if "widget_order" in payload:
        fields.append(
            {"label": "New order", "value": f"{len(payload['widget_order'])} widgets"}
        )
    return actions.create(
        "update_dashboard",
        customer_id,
        payload,
        f"Change dashboard '{dash_name}'",
        fields,
        before=f"Dashboard '{dash_name}' as it is",
        after="Changes applied: " + ", ".join(changes),
        data_used=["dashboards"],
    )


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", str(text).lower().replace("_", " ")).strip()


def _best(entries: list[dict], text: str, keys: tuple[str, ...]) -> dict | None:
    want = _norm(text)
    if not want:
        return None
    words = set(want.split()) - {"the", "my", "widget", "a", "an", "to", "from", "dashboard"}
    best, score = None, 0
    for e in entries:
        hay = [_norm(e.get(k) or "") for k in keys]
        pts = 10 if any(want == h for h in hay) else 0
        pts += 5 if any(want in h or (h and h in want) for h in hay) else 0
        pts += sum(1 for w in words if any(w in h.split() or w.rstrip("s") in h for h in hay))
        if pts > score:
            best, score = e, pts
    return best if score >= 2 else None


async def dashboard_change(
    bank: Banking,
    customer_id: str,
    dashboard: str | None = None,
    rename_to: str | None = None,
    remove_widget: str | None = None,
    add_widget: str | None = None,
    move_to_top: str | None = None,
) -> dict:
    items = (await bank.get("/dashboards")).get("items", [])
    for d in items:
        d.setdefault("dashboard_id", d.get("id"))
    pick = (_best(items, dashboard, ("name", "dashboard_id")) if dashboard else None) or next(
        (d for d in items if d.get("is_default")), items[0] if items else None
    )
    if not pick:
        raise ActionError(404, "no dashboard")
    dash_id, dash_name = pick["dashboard_id"], pick.get("name") or "Dashboard"
    widgets = pick.get("widgets") or []
    if not widgets and dash_id:
        widgets = (await bank.get(f"/dashboards/{dash_id}")).get("widgets", [])

    def label(w: dict) -> str:
        return w.get("title") or w.get("type", "widget").replace("_", " ")

    payload: dict = {"dashboard_id": dash_id}
    fields = [{"label": "Dashboard", "value": dash_name}]
    changes: list[str] = []
    if rename_to and rename_to.strip():
        payload["name"] = rename_to.strip()[:60]
        fields.append({"label": "New name", "value": payload["name"]})
        changes.append(f"renamed to '{payload['name']}'")
    if remove_widget:
        w = _best(widgets, remove_widget, ("title", "type"))
        if not w:
            names = ", ".join(label(x) for x in widgets) or "none"
            raise ActionError(422, f"I could not find a widget '{remove_widget}' on dashboard '{dash_name}'. It has: {names}.")
        payload["remove_widget_ids"] = [w["id"]]
        fields.append({"label": "Remove widget", "value": label(w)})
        changes.append(f"'{label(w)}' removed")
    if move_to_top:
        w = _best(widgets, move_to_top, ("title", "type"))
        if not w:
            raise ActionError(422, f"I could not find a widget '{move_to_top}' on dashboard '{dash_name}'.")
        payload["widget_order"] = [w["id"]] + [x["id"] for x in widgets if x["id"] != w["id"]]
        fields.append({"label": "Move to the top", "value": label(w)})
        changes.append(f"'{label(w)}' moved to the top")
    if add_widget:
        catalog = (await bank.get("/widget-catalog")).get("items", [])
        entry = _best([c for c in catalog if c.get("template")], add_widget, ("title", "type", "description"))
        if not entry:
            raise ActionError(422, f"I could not find a widget '{add_widget}' in the widget catalog.")
        payload["add_templates"] = [entry["template"]]
        fields.append({"label": "Add widget", "value": entry.get("title") or entry["type"]})
        changes.append(f"'{entry.get('title') or entry['type']}' added")
    if not changes:
        raise ActionError(422, "nothing to change")
    return actions.create(
        "update_dashboard",
        customer_id,
        payload,
        f"Change dashboard '{dash_name}'",
        fields,
        before=f"Dashboard '{dash_name}' with {len(widgets)} widgets",
        after="Prepared, applied only after you confirm: " + ", ".join(changes),
        data_used=["dashboards"],
    )


async def latest_reminder_id(bank: Banking, token: str) -> str | None:
    try:
        items = (await bank.get("/documents")).get("items", [])
    except Exception:
        return None
    for d in sorted(items, key=lambda x: x.get("uploaded_at") or "", reverse=True):
        try:
            entry = await docstore.get(token, d["id"])
            if (await docinfo.analyze(token, entry, bank))["public"]["doc_type"] == "payment_reminder":
                return d["id"]
        except Exception:
            continue
    return None


async def payment_proposal(
    bank: Banking, token: str, customer_id: str, document_id: str
) -> dict:
    entry = await docstore.get(token, document_id)
    result = await docinfo.analyze(token, entry, bank)
    fields = {f["name"]: f for f in result["public"]["fields"]}
    needed = {
        "creditor": "name",
        "iban": "iban",
        "total_due": "amount",
        "pay_by": "date",
    }
    missing = [n for n in needed if n not in fields or not fields[n]["verified"]]
    if result["public"]["doc_type"] != "payment_reminder" or missing:
        raise ActionError(
            422,
            "This document does not contain a payment with verified creditor, IBAN, amount and due date.",
        )
    amount = f"{float(fields['total_due']['value']):.2f}"
    ref = fields.get("qr_reference")
    message = (
        ref["value"] if ref and ref["verified"] else None
    ) or f"Rechnung {fields.get('invoice_number', {}).get('value', '')}".strip()
    payment = {
        "iban": str(fields["iban"]["value"]).replace(" ", ""),
        "name": fields["creditor"]["value"],
        "amount": amount,
        "currency": "CHF",
        "date": str(fields["pay_by"]["value"]),
        "message": message,
    }
    ev = lambda n: fields[n]["evidence"]  # noqa: E731
    src = {"booking_ids": [], "document": entry["filename"]}
    rows = [
        {
            "label": "Pay to",
            "value": payment["name"],
            "source": {**src, "evidence": ev("creditor")},
        },
        {
            "label": "IBAN",
            "value": fields["iban"]["display"],
            "source": {**src, "evidence": ev("iban")},
        },
        {
            "label": "Amount",
            "value": fields["total_due"]["display"],
            "source": {**src, "evidence": ev("total_due")},
        },
        {
            "label": "Pay by",
            "value": fields["pay_by"]["display"],
            "source": {**src, "evidence": ev("pay_by")},
        },
        {"label": "Message", "value": message, "source": src},
    ]
    return actions.create(
        "payment_proposal",
        customer_id,
        {"payment": payment, "document_id": document_id},
        f"Prepare payment of {fields['total_due']['display']} to {payment['name']}",
        rows,
        before="No payment prepared",
        after="The payment form opens prefilled. You review and confirm it there.",
        reversible=True,
        note=actions.PAYMENT_NOTE,
        data_used=[entry["filename"]],
    )


async def standing_order_3a(
    bank: Banking, customer_id: str, amount: float | None, led: Ledger
) -> tuple[dict | None, str]:
    ph = recipes.ph
    accounts = (await bank.get("/accounts")).get("items", [])
    p3a = next((a for a in accounts if a.get("type") == "pillar3a"), None)
    if not p3a:
        return None, (
            "I do not see a pillar 3a account at this bank. Opening one is done together with your advisor, "
            "and I do not compare or recommend providers."
        )
    debit = next((a for a in accounts if a.get("type") == "current"), None)
    try:
        orders = (await bank.get("/standing-orders")).get("items", [])
    except Exception:  # noqa: BLE001 - the existing order is only a hint
        orders = []
    current = next(
        (
            o
            for o in orders
            if o.get("credit_account_id") == p3a["account_id"] and o.get("status", "active") == "active"
        ),
        None,
    )
    if not amount and current:
        f = led.add_figure(
            "Monthly standing order to your pillar 3a account",
            float(current.get("amount") or 0),
            "CHF",
            source_api="standing-orders",
        )
        return None, (
            f"You already have a standing order of {ph(f)} per month to your pillar 3a account. "
            "Tell me the amount if you want to set up another one, and I will prepare the form for you to confirm."
        )
    if not amount:
        return None, (
            "Which monthly amount should the standing order to your pillar 3a account have? "
            "Tell me the amount and I will prepare the form for you to confirm. I do not recommend an amount."
        )
    amount = round(float(amount), 2)
    if amount <= 0 or amount > 100000:
        return None, "I could not prepare this: the amount is not usable."
    f_amt = led.add_figure("Amount of the standing order you asked for", amount, "CHF", source_api="your request")
    src = {"booking_ids": [], "api": "accounts"}
    payment = {
        "iban": str(p3a.get("iban") or "").replace(" ", ""),
        "name": p3a.get("name") or "Vorsorgekonto Säule 3a",
        "amount": f"{amount:.2f}",
        "currency": "CHF",
        "message": "Einzahlung Säule 3a",
    }
    if debit:
        payment["account"] = debit["account_id"]
    rows = [
        {"label": "Pay to", "value": payment["name"], "source": src},
        {"label": "IBAN", "value": p3a.get("iban") or "", "source": src},
        {"label": "Amount", "value": f"CHF {amount:,.2f}".replace(",", "'"), "source": {"booking_ids": [], "api": "your request"}},
        {"label": "How often", "value": "Monthly: tick 'Save as standing order' on the form", "source": {"booking_ids": [], "api": "your request"}},
        {"label": "From", "value": (debit or {}).get("name") or "your current account", "source": src},
    ]
    card = actions.create(
        "payment_proposal",
        customer_id,
        {"payment": payment, "purpose": "standing_order_3a"},
        f"Prepare a standing order of CHF {amount:,.2f} to your pillar 3a account".replace(",", "'"),
        rows,
        before="No standing order set up",
        after="The payment form opens prefilled. There you tick 'Save as standing order', choose how often and confirm it yourself.",
        reversible=True,
        note="Nothing is set up by TrustRoom; you confirm the standing order in your e-banking.",
        data_used=["accounts"],
    )
    return card, (
        f"I prepared a form for a payment of {ph(f_amt)} to your pillar 3a account. Please review the card and confirm; "
        "on the form you tick 'Save as standing order' and choose how often. Nothing is set up before you confirm there."
    )


async def delete_document(
    bank: Banking, token: str, customer_id: str, document_id: str
) -> dict:
    meta = await bank.get(f"/documents/{document_id}")
    return actions.create(
        "delete_document",
        customer_id,
        {"document_id": document_id},
        f"Delete document '{meta.get('filename', document_id)}'",
        [{"label": "Document", "value": meta.get("filename", document_id)}],
        before="Document stored in your e-banking",
        after="Document removed",
        reversible=False,
        data_used=["documents"],
    )


async def save_memory(customer_id: str, text: str, kind: str = "", replaces: str | None = None) -> dict:
    from . import memory

    clean, reason = memory.check(text)
    if reason:
        raise ActionError(422, "I did not save this. " + reason)
    kind = kind if kind in memory.KINDS else memory.guess_kind(clean)
    old = None
    if replaces:
        old = next((e for e in memory.listing(customer_id) if e["id"] == replaces), None)
        if not old:
            raise ActionError(404, "unknown memory")
    elif any(e["text"].lower() == clean.lower() for e in memory.listing(customer_id)):
        raise ActionError(409, "I already remember this.")
    return actions.create(
        "save_memory",
        customer_id,
        {"text": clean, "kind": kind, "replaces": replaces},
        "Remember: " + clean,
        [
            {"label": "Remember", "value": clean},
            {"label": "Type", "value": kind},
            {"label": "Used for", "value": "Understanding your situation in later answers; never for numbers"},
        ],
        before=old["text"] if old else "Not remembered",
        after=clean,
        reversible=True,
        note="Stored inside your bank. Never used for training or marketing. You can edit or delete it in Settings.",
        data_used=["what you told me"],
    )


async def save_rule(customer_id: str, pattern: str, category: str) -> dict:
    pattern = (pattern or "").strip()[:60]
    if not pattern or category not in categorize.CATEGORIES:
        raise ActionError(
            422, f"pattern and a category from {list(categorize.CATEGORIES)} are needed"
        )
    return actions.create(
        "save_rule",
        customer_id,
        {"pattern": pattern, "category": category},
        f"Always file '{pattern}' under {category.replace('_', ' ')}",
        [
            {"label": "Text contains", "value": pattern},
            {"label": "Category", "value": category.replace("_", " ")},
        ],
        before="Standard categories",
        after=f"Bookings containing '{pattern}' count as {category.replace('_', ' ')} in your analyses",
        data_used=["bookings"],
    )


async def advisor_handoff(
    bank: Banking,
    customer_id: str,
    led: Ledger | None = None,
    recipe_id: str | None = None,
    note: str = "",
) -> dict:
    """Mock: a summary of the selected results for the advisor named in the customer profile. Nothing is sent."""
    customer = await bank.get("/customer", retry=True)
    advisor = customer.get("advisor") or {
        "name": customer.get("advisor_name"),
        "phone": customer.get("advisor_phone"),
        "email": customer.get("advisor_email"),
    }
    if not advisor or not advisor.get("name"):
        raise ActionError(404, "No advisor is assigned to this customer")
    if led is None and recipe_id:
        try:
            name, params = recipes.parse_id(recipe_id, customer_id)
            today = date.fromisoformat((await bank.get("/system/info", retry=True))["today"])
            led = await recipes.run_recipe(name, params, bank, today)
        except recipes.RecipeError as exc:
            raise ActionError(404, str(exc)) from exc
    items: list[dict] = []
    if led is not None:
        used = set(led.widget_figs) or {f["id"] for f in led.figures[:6]}
        for f in led.figures:
            if f["id"] in used and len(items) < 15:
                items.append(
                    {
                        "label": f["label"],
                        "display": f.get("display"),
                        "booking_ids": f["source_booking_ids"][:20],
                    }
                )
    based = (led.based_on or {}) if led is not None else {}
    summary = (led.summary if led is not None and led.summary else "")[:500]
    first_name = (customer.get("first_name") or "").strip()
    fields = [
        {
            "label": "Advisor",
            "value": f"{advisor.get('name')}",
            "source": {"booking_ids": [], "document": None},
        },
        {
            "label": "Contact",
            "value": " · ".join(
                x for x in (advisor.get("phone"), advisor.get("email")) if x
            ),
            "source": {"booking_ids": [], "document": None},
        },
        {
            "label": "Summary",
            "value": f"{len(items)} selected results"
            + (
                f", based on {based['count']} transactions"
                if based.get("count")
                else ""
            ),
            "source": {
                "booking_ids": (based.get("booking_ids") or [])[:50],
                "document": None,
            },
        },
    ]
    if note:
        fields.append(
            {
                "label": "Your note",
                "value": note[:200],
                "source": {"booking_ids": [], "document": None},
            }
        )
    return actions.create(
        "advisor_handoff",
        customer_id,
        {
            "advisor": advisor,
            "items": items,
            "summary": summary,
            "note": note[:500],
            "customer": first_name,
        },
        f"Hand over to {advisor.get('name')}",
        fields,
        before="Nothing shared with your advisor",
        after="A summary of the selected results is prepared for your advisor (demo: nothing is sent)",
        reversible=False,
        note="Demo: nothing is sent to the bank.",
        data_used=["customer profile", "selected results"],
    )


async def create_watch(customer_id: str, rule: dict, text: str = "", why: str = "") -> dict:
    try:
        clean = watches.validate(rule)
    except (ValueError, KeyError, TypeError) as exc:
        raise ActionError(422, f"I could not turn this into a rule: {exc}") from exc
    desc = watches.describe(clean)
    same = [w for w in actions.confirmed_payloads(customer_id, "create_watch") if w.get("rule") == clean]
    if same:
        raise ActionError(409, "You already have this alert: " + desc)
    return actions.create(
        "create_watch",
        customer_id,
        {"rule": clean, "text": text[:300]},
        f"New alert: {clean['label']}",
        [
            {"label": "Rule", "value": desc},
            *([{"label": "Why this amount", "value": why[:300]}] if why else []),
            {"label": "Checked", "value": "Each time you open TrustRoom"},
        ],
        before="No alert",
        after=desc,
        reversible=True,
        data_used=["bookings", "upcoming payments"]
        if clean["type"] != "balance_below"
        else ["accounts"],
    )


async def set_overview(customer_id: str) -> dict:
    from . import profile

    if profile.load_state(customer_id).get("overview"):
        raise ActionError(409, "The overview on entry is already on.")
    return actions.create(
        "set_overview",
        customer_id,
        {"overview": True},
        "Show a short overview when I open the room",
        [
            {"label": "Shows", "value": "What changed, anything unusual and your goals, in a few cards"},
            {"label": "When", "value": "Each time you open TrustRoom"},
        ],
        before="Nothing is shown unless you ask",
        after="A short overview is shown when you open the room",
        reversible=True,
        note="You can turn it off in Settings at any time.",
        data_used=["bookings", "accounts", "what you told me"],
    )


async def pin_alerts_widget(bank: Banking, customer_id: str, dashboard_id: str | None = None) -> dict:
    if await actions.has_alerts_widget(bank):
        raise ActionError(409, "Your alerts are already shown on the dashboard.")
    dash_id, dash_name, n = await _dashboard(bank, dashboard_id)
    try:
        today = date.fromisoformat((await bank.get("/system/info"))["today"])
    except Exception:
        today = date.today()
    try:
        results = await watches.check_all(customer_id, bank, today)
    except Exception:
        results = []
    custom = watches.alerts_custom(results, today)
    custom["prompt"] = watches.ALERTS_PROMPT
    custom["refresh"] = {
        "mode": "endpoint",
        "url": recipes.alerts_url(customer_id),
        "interval_seconds": 60,
    }
    return actions.create(
        "pin_alerts_widget",
        customer_id,
        {"title": watches.ALERTS_TITLE, "custom": custom, "dashboard_id": dash_id},
        "Show my TrustRoom alerts on the dashboard",
        [
            {"label": "Dashboard", "value": dash_name},
            {"label": "Widget", "value": watches.ALERTS_TITLE},
            {"label": "Shows", "value": "One row per active alert, triggered alerts first"},
            {"label": "Updates", "value": "Automatically (from TrustRoom)"},
        ],
        before=f"Dashboard '{dash_name}' has {n} widgets",
        after=f"Dashboard '{dash_name}' has {n + 1} widgets, the new one labelled TrustRoom",
        reversible=True,
        note="The e-banking bell is not connected to TrustRoom, so alerts appear as a dashboard widget.",
        data_used=["bookings", "accounts"],
    )
