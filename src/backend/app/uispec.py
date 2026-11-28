
from __future__ import annotations

from typing import Any

CONTAINERS = {"stack", "grid", "tabs"}
ELEMENTS = {
    "kpi",
    "bar",
    "line",
    "donut",
    "table",
    "list",
    "timeline",
    "progress",
    "compare",
    "flow",
    "checklist",
    "slider",
    "callout",
    "doc_card",
    "planner",
    "goal",
}
CHARTS = {"bar", "line", "donut"}


def stack(*children: dict) -> dict:
    return {"type": "stack", "children": [c for c in children if c]}


def kpi(label: str, fig: str, **extra: Any) -> dict:
    return {"type": "kpi", "label": label, "fig": fig, **extra}


def chart(kind: str, title: str, points: list[dict]) -> dict:
    return {
        "type": kind,
        "title": title,
        "series": [
            {
                "label": p["label"],
                "fig": p["fig"],
                "booking_ids": list(p.get("booking_ids", [])),
            }
            for p in points
        ],
    }


def grouped_bar(title: str, groups: list[dict], legend: list[str]) -> dict:
    """Bars side by side per group (e.g. last year and this year per category).

    `groups`: [{"label", "bars": [{"label", "flat", "fig", "booking_ids"}]}]. `series` is the same data as one flat
    list (`flat` is the label of a bar there), so legacy widgets and the pinned e-banking widget need nothing new."""
    return {
        "type": "bar",
        "title": title,
        "legend": legend,
        "groups": [
            {
                "label": g["label"],
                "bars": [
                    {"label": b["label"], "fig": b["fig"], "booking_ids": list(b.get("booking_ids", []))}
                    for b in g["bars"]
                ],
            }
            for g in groups
        ],
        "series": [
            {"label": b.get("flat") or f"{g['label']} {b['label']}", "fig": b["fig"], "booking_ids": list(b.get("booking_ids", []))}
            for g in groups
            for b in g["bars"]
        ],
    }


def cell(text: str, note: str = "") -> dict:
    return {"text": text, **({"note": note} if note else {})}


def quiet(text: str, items: list[dict]) -> dict:
    """Small muted line with footnoted figures: `items` = [{"label", "fig", "booking_ids"}]."""
    return {"type": "callout", "tone": "quiet", "text": text, "items": items}


def table(columns: list[str], rows: list[dict]) -> dict:
    return {"type": "table", "columns": columns, "rows": rows}


def checklist(items: list[dict]) -> dict:
    return {"type": "checklist", "items": items}


def slider(label: str, param: str, lo: int, hi: int, step: int, value: int) -> dict:
    return {
        "type": "slider",
        "label": label,
        "param": param,
        "min": lo,
        "max": hi,
        "step": step,
        "value": value,
    }


def callout(tone: str, text: str) -> dict:
    return {"type": "callout", "tone": tone, "text": text}


def walk(node: dict):
    yield node
    for child in node.get("children") or []:
        yield from walk(child)
    for tab in node.get("tabs") or []:
        for child in tab.get("children") or []:
            yield from walk(child)


def fig_refs(spec: dict) -> set[str]:
    refs: set[str] = set()
    for n in walk(spec):
        for key in ("fig", "fig_value", "fig_target", "before_fig", "after_fig"):
            if n.get(key):
                refs.add(n[key])
        if n.get("type") == "planner":
            for it in n.get("items") or []:
                if it.get("typical_fig"):
                    refs.add(it["typical_fig"])
        for item in (n.get("series") or []) + (n.get("items") or []) + (n.get("sources") or []) + (n.get("sinks") or []):
            if isinstance(item, dict) and item.get("fig"):
                refs.add(item["fig"])
        for row in n.get("rows") or []:
            for cell in row.get("cells", []) if isinstance(row, dict) else []:
                if isinstance(cell, dict) and cell.get("fig"):
                    refs.add(cell["fig"])
    return refs


def booking_refs(spec: dict) -> list[str]:
    out: dict[str, None] = {}
    for n in walk(spec):
        for item in (
            (n.get("series") or []) + (n.get("items") or []) + (n.get("rows") or []) + (n.get("sources") or []) + (n.get("sinks") or [])
        ):
            if isinstance(item, dict):
                for b in item.get("booking_ids") or []:
                    out[b] = None
    return list(out)


def set_view(spec: dict | None, view: str | None) -> None:
    node = primary(spec) if spec and view else None
    if not node:
        return
    if view in ("bar", "line", "donut"):
        node["view"] = view
        node["stacked"] = False
    elif view == "stacked":
        node.pop("view", None)
        node["stacked"] = True
    elif view == "flow" and node.get("type") == "flow":
        node.pop("view", None)


def primary(spec: dict) -> dict | None:
    for n in walk(spec):
        if n["type"] in ELEMENTS and n["type"] not in ("slider", "callout", "doc_card", "planner"):
            return n
    return None


def _fv(figs: dict[str, dict], ref: str | None) -> float | None:
    f = figs.get(ref or "")
    return None if f is None else f["value"]


def to_legacy(spec: dict, figures: list[dict], title: str = "") -> dict | None:
    figs = {f["id"]: f for f in figures}
    node = primary(spec)
    if node is None:
        return None
    t = node["type"]
    title = node.get("title") or node.get("label") or title
    if t == "goal":
        return {"type": "kpi", "title": node.get("name") or title, "labels": ["Per month"], "series": [{"name": "Per month", "values": [_fv(figs, node.get("fig"))]}]}
    if t in CHARTS:
        pts = node.get("series", [])
        return {
            "type": "bar" if t == "donut" else t,
            "title": title,
            "labels": [p["label"] for p in pts],
            "series": [{"name": title, "values": [_fv(figs, p["fig"]) for p in pts]}],
        }
    if t == "flow":
        pts = [p for p in node.get("sinks", []) if _fv(figs, p["fig"]) is not None]
        return {"type": "bar", "title": title, "labels": [p["label"] for p in pts], "series": [{"name": title, "values": [_fv(figs, p["fig"]) for p in pts]}]}
    if t == "compare":
        pair = [_fv(figs, node.get("before_fig")), _fv(figs, node.get("after_fig"))]
        return {"type": "bar", "title": title, "labels": ["Before", "After"], "series": [{"name": title or "Compare", "values": pair}]}
    if t == "kpi":
        return {
            "type": "kpi",
            "title": title,
            "labels": [node.get("label", "")],
            "series": [
                {"name": node.get("label", ""), "values": [_fv(figs, node["fig"])]}
            ],
        }
    if t == "table":
        rows = []
        for r in node.get("rows", []):
            rows.append(
                [
                    (c["fig"] and _fv(figs, c["fig"]) if c.get("fig") else c.get("text", ""))
                    if isinstance(c, dict)
                    else c
                    for c in r["cells"]
                ]
            )
        return {
            "type": "table",
            "title": title,
            "labels": [],
            "series": [],
            "columns": node["columns"],
            "rows": rows,
        }
    if t == "checklist":
        rows = [
            [i["label"], "yes" if i.get("ok") else "no", _fv(figs, i.get("fig"))]
            for i in node.get("items", [])
        ]
        return {
            "type": "table",
            "title": title,
            "labels": [],
            "series": [],
            "columns": ["Period", "Paid", "CHF"],
            "rows": rows,
        }
    return None


def to_declarative(spec: dict, figures: list[dict], title: str = "") -> dict | None:
    figs = {f["id"]: f for f in figures}
    node = primary(spec)
    if node is None:
        return None
    t = node["type"]
    if t in CHARTS:
        data = []
        for p in node.get("series", []):
            v = _fv(figs, p["fig"])
            if v is None:
                continue
            point = {
                "label": p["label"],
                "value": abs(v) if node["type"] == "donut" else v,
            }
            if p.get("booking_ids"):
                point["booking_ids"] = p["booking_ids"][:200]
            data.append(point)
        return {"type": t, "currency": "CHF", "data": data} if data else None
    if t == "flow":
        data = [{"label": p["label"], "value": abs(_fv(figs, p["fig"]))} for p in node.get("sinks", []) if _fv(figs, p["fig"]) is not None]
        return {"type": "bar", "currency": "CHF", "data": data} if data else None
    if t == "compare":
        pair = [("Before", _fv(figs, node.get("before_fig"))), ("After", _fv(figs, node.get("after_fig")))]
        data = [{"label": lbl, "value": v} for lbl, v in pair if v is not None]
        return {"type": "bar", "currency": "CHF", "data": data} if data else None
    if t == "kpi":
        v = _fv(figs, node["fig"])
        return None if v is None else {"type": "kpi", "value": v, "currency": "CHF"}
    if t in ("table", "checklist"):
        if t == "checklist":
            cols = [
                {"key": "label", "label": "Period"},
                {"key": "status", "label": "Paid"},
                {"key": "amount", "label": "Amount", "format": "currency"},
            ]
            rows = []
            for i in node.get("items", []):
                row = {
                    "label": i["label"],
                    "status": "✓" if i.get("ok") else "✗",
                    "amount": _fv(figs, i.get("fig")) or 0.0,
                }
                if i.get("booking_ids"):
                    row["_booking_ids"] = i["booking_ids"][:50]
                rows.append(row)
            total = sum(r["amount"] for r in rows)
            return {
                "type": "table",
                "currency": "CHF",
                "columns": cols,
                "rows": rows,
                "footer": {"label": "Total", "amount": round(total, 2)},
            }
        keys = [f"c{i}" for i in range(len(node["columns"]))]
        cols = []
        for i, name in enumerate(node["columns"]):
            numeric = any(
                isinstance(r["cells"][i], dict) and r["cells"][i].get("fig")
                for r in node.get("rows", [])
                if i < len(r["cells"])
            )
            col: dict[str, Any] = {"key": keys[i], "label": name}
            if numeric:
                col["format"] = "currency"
            cols.append(col)
        rows = []
        for r in node.get("rows", []):
            row: dict[str, Any] = {}
            for k, c in zip(keys, r["cells"]):
                row[k] = (_fv(figs, c["fig"]) if c.get("fig") else c.get("text", "")) if isinstance(c, dict) else c
            if r.get("booking_ids"):
                row["_booking_ids"] = r["booking_ids"][:50]
            rows.append(row)
        return {"type": "table", "currency": "CHF", "columns": cols, "rows": rows}
    return None


def declarative_custom(led, prompt: str = "") -> dict | None:
    """The `custom` object the e-banking stores for a widget: the chart as bank-palette HTML (the declarative format
    cannot colour charts or draw a flow) or a declarative kpi/table, plus traceability."""
    from . import widget_html

    if not led.spec:
        return None
    ids = [b for b in (led.based_on or {}).get("booking_ids", []) if b.startswith("BK-")]
    count = (led.based_on or {}).get("count")
    note = f"Built by TrustRoom from {count} bookings · see 'How it's built' in TrustRoom" if led.recipe and count else ""
    node = primary(led.spec)
    custom: dict | None = None
    if node and node["type"] in CHARTS | {"flow", "compare"}:
        drawn = widget_html.render(node, led.figures, note)
        if drawn:
            custom = {"format": "html", "html": drawn[0], "height": drawn[1]}
    if custom is None:
        spec = to_declarative(led.spec, led.figures)
        if not spec:
            return None
        if note and not spec.get("footnote"):
            spec["footnote"] = note
        custom = {"format": "declarative", "spec": spec}
    if ids:
        custom["source"] = {"booking_ids": ids[:200]}
    if prompt:
        custom["prompt"] = prompt[:500]
    return custom
