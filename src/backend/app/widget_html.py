"""Charts for the e-banking dashboard as self-contained HTML with inline SVG.

The template's declarative widget colours charts with its own red/yellow/blue tokens and cannot draw a flow, so
charts are drawn here in the bank palette. The HTML needs no script: the template shows it in a sandboxed iframe.
"""

from __future__ import annotations

import math
import re
from html import escape
from typing import Any

PRIMARY = "#2E6B66"
SOFT = "#7FB0AA"
DARK = "#245652"
PALE = "#B5CFCC"
TINT = "#E7F0EF"
GREY = "#5B6870"
LIGHT_GREY = "#C2C8C8"
TEXT = "#12202A"
BORDER = "#E6E8E8"
SERIES = [PRIMARY, SOFT, DARK, PALE, GREY, LIGHT_GREY]
W = 420


def chf(v: float) -> str:
    return "CHF " + f"{v:,.2f}".replace(",", "'")


def short(v: float) -> str:
    a = abs(v)
    s = f"{a / 1000:.1f}k" if a >= 10000 else f"{a:,.0f}".replace(",", "'")
    return ("-" if v < 0 else "") + s


def _t(s: Any, n: int = 22) -> str:
    s = str(s)
    return escape(s if len(s) <= n else s[: n - 1] + "…", quote=False)


def _colors(n: int) -> list[str]:
    if n == 2:
        return [SOFT, PRIMARY]
    return [SERIES[i % len(SERIES)] for i in range(n)]


def _text(
    x: float,
    y: float,
    s: str,
    size: float = 10,
    anchor: str = "start",
    fill: str = TEXT,
    weight: int = 400,
) -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}" font-weight="{weight}">{s}</text>'


def _page(body: str, footnote: str) -> str:
    note = f'<p class="n">{escape(footnote, quote=False)}</p>' if footnote else ""
    return (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        "<style>html,body{height:100%;margin:0}body{display:flex;flex-direction:column;background:#fff;color:"
        + TEXT
        + ";"
        'font-family:Inter,system-ui,-apple-system,"Segoe UI",sans-serif}'
        ".c{flex:1;min-height:0}svg{width:100%;height:100%;display:block}"
        ".n{margin:0;padding:2px 4px 4px;font-size:11px;color:"
        + GREY
        + "}</style></head><body>"
        '<div class="c">' + body + "</div>" + note + "</body></html>"
    )


def _svg(h: float, inner: str, label: str, defs: str = "") -> str:
    return (
        f'<svg viewBox="0 0 {W} {h:.0f}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="{escape(label)}">'
        f"<defs>{defs}</defs>{inner}</svg>"
    )


HATCH = (
    f'<pattern id="h" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
    f'<rect width="6" height="6" fill="{TINT}"/><line x1="0" y1="0" x2="0" y2="6" stroke="{PRIMARY}" stroke-width="3"/></pattern>'
)


def _legend(names: list[str], colors: list[str], scen: set[int], y: float) -> str:
    out, x = [], 6.0
    for i, n in enumerate(names):
        fill = "url(#h)" if i in scen else colors[i]
        stroke = f' stroke="{PRIMARY}" stroke-dasharray="2 2"' if i in scen else ""
        out.append(
            f'<rect x="{x:.1f}" y="{y - 8:.1f}" width="10" height="10" rx="2" fill="{fill}"{stroke}/>'
        )
        out.append(_text(x + 14, y, _t(n, 24), 10, fill=GREY))
        x += 24 + min(len(n), 24) * 5.4
    return "".join(out)




def _spread(pos: list[float], lo: float, hi: float, gap: float) -> list[float]:
    out = list(pos)
    for i in range(1, len(out)):
        out[i] = max(out[i], out[i - 1] + gap)
    if out and out[-1] > hi:
        out[-1] = hi
        for i in range(len(out) - 2, -1, -1):
            out[i] = min(out[i], out[i + 1] - gap)
    return [max(lo, v) for v in out]


def _column(
    items: list[tuple[str, float]], height: float, top: float
) -> list[tuple[float, float]]:
    n = len(items)
    gap = 5.0 if n > 1 else 0.0
    total = sum(v for _, v in items) or 1.0
    avail = height - gap * (n - 1)
    hs = [max(3.0, v / total * avail) for _, v in items]
    scale = avail / (sum(hs) or 1.0)
    hs = [h * scale for h in hs]
    segs, y = [], top
    for h in hs:
        segs.append((y, h))
        y += h + gap
    return segs


def flow(
    title: str,
    sources: list[tuple[str, float]],
    sinks: list[tuple[str, float]],
    footnote: str,
) -> tuple[str, int]:
    n = max(len(sources), len(sinks))
    H = max(230.0, 30.0 * n + 24)
    top, height = 8.0, H - 16
    xl, xr, nw = 126.0, 294.0, 8.0
    ls = _column(sources, height, top)
    rs = _column(sinks, height, top)
    tot_s = sum(v for _, v in sources) or 1.0
    tot_k = sum(v for _, v in sinks) or 1.0
    out_off = [0.0] * len(sources)
    in_off = [0.0] * len(sinks)
    ribbons = []
    mid = (xl + nw + xr) / 2
    for si, (_, sv) in enumerate(sources):
        sy, sh = ls[si]
        for ki, (_, kv) in enumerate(sinks):
            share = kv / tot_k
            h1 = sh * share
            ky, kh = rs[ki]
            h2 = kh * (sv / tot_s)
            y1, y2 = sy + out_off[si], ky + in_off[ki]
            out_off[si] += h1
            in_off[ki] += h2
            x1, x2 = xl + nw, xr
            d = (
                f"M{x1:.1f},{y1:.1f}C{mid:.1f},{y1:.1f} {mid:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
                f"L{x2:.1f},{y2 + h2:.1f}C{mid:.1f},{y2 + h2:.1f} {mid:.1f},{y1 + h1:.1f} {x1:.1f},{y1 + h1:.1f}Z"
            )
            ribbons.append(f'<path d="{d}" fill="{SOFT}" fill-opacity="0.45"/>')
    parts = list(ribbons)

    def side(
        items: list[tuple[str, float]],
        segs: list[tuple[float, float]],
        x: float,
        left: bool,
        color: str,
    ) -> None:
        centers = [y + h / 2 for y, h in segs]
        ys = _spread(centers, top + 10, H - 14, 26.0)
        for (label, v), (y, h), ly in zip(items, segs, ys):
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{nw}" height="{h:.1f}" rx="1.5" fill="{color}"/>'
            )
            tx = x - 6 if left else x + nw + 6
            anchor = "end" if left else "start"
            parts.append(_text(tx, ly - 1, _t(label, 19), 10.5, anchor, TEXT, 600))
            parts.append(_text(tx, ly + 10.5, escape(chf(v), quote=False), 9.5, anchor, GREY))

    side(sources, ls, xl, True, DARK)
    side(sinks, rs, xr, False, PRIMARY)
    return _page(_svg(H, "".join(parts), title), footnote), int(min(430, H * 0.92 + 30))




def _axis(lo: float, hi: float, top: float, bot: float, left: float) -> tuple[str, Any]:
    span = (hi - lo) or 1.0

    def y(v: float) -> float:
        return bot - (v - lo) / span * (bot - top)

    grid = []
    for i in range(4):
        v = lo + span * i / 3
        grid.append(
            f'<line x1="{left}" x2="{W - 6}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="{BORDER}"/>'
        )
        grid.append(_text(left - 4, y(v) + 3, short(v), 9, "end", GREY))
    return "".join(grid), y


_MONTH_RE = re.compile(r"^(\d{4}-\d{2}(-\d{2})?|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?( \d{2,4})?)$", re.I)


def _temporal(labels: list[str]) -> bool:
    return bool(labels) and all(_MONTH_RE.match(str(x).strip()) for x in labels)


def _rotate(labels: list[str]) -> bool:
    return len(labels) >= 4 and max(len(str(x)) for x in labels) > 5


def _xlabels(labels: list[str], xs: list[float], y: float) -> str:
    n = len(labels)
    if _rotate(labels):
        return "".join(
            f'<text x="{xs[i]:.1f}" y="{y - 14:.1f}" font-size="10" text-anchor="end" fill="{GREY}" transform="rotate(-35 {xs[i]:.1f} {y - 14:.1f})">{_t(labels[i], 11)}</text>'
            for i in range(n)
        )
    step = max(1, math.ceil(n / 7))
    return "".join(
        _text(xs[i], y, _t(labels[i], 10), 10, "middle", GREY) for i in range(0, n, step)
    )


def bars(
    groups: list[dict], legend: list[str], stacked: bool, footnote: str, title: str
) -> tuple[str, int]:
    """groups: [{"label", "bars": [{"label", "value", "scenario"}]}]; a plain chart is one bar per group."""
    k = max(len(g["bars"]) for g in groups)
    names = (
        legend
        if legend and k > 1
        else [b["label"] for b in groups[0]["bars"]]
        if k > 1
        else []
    )
    colors = _colors(k) if k > 1 else [PRIMARY]
    scen = {i for g in groups for i, b in enumerate(g["bars"]) if b.get("scenario")}
    vals = [b["value"] for g in groups for b in g["bars"]]
    if stacked:
        pos = [sum(max(0, b["value"]) for b in g["bars"]) for g in groups]
        neg = [sum(min(0, b["value"]) for b in g["bars"]) for g in groups]
        hi, lo = max(pos + [0]), min(neg + [0])
    else:
        hi, lo = max(vals + [0]), min(vals + [0])
    legend_h = 18 if names else 0
    H = 250.0
    left, top, bot = 38.0, 14.0 + legend_h, H - 26 - (24 if _rotate([g["label"] for g in groups]) else 0)
    grid, y = _axis(lo, hi or 1, top, bot, left)
    n = len(groups)
    slot = (W - 6 - left) / n
    show_vals = n * (1 if stacked else k) <= 8
    parts = [grid]
    xs = []
    for gi, g in enumerate(groups):
        x0 = left + gi * slot
        xs.append(x0 + slot / 2)
        inner = slot * 0.7
        if stacked:
            acc = 0.0
            for bi, b in enumerate(g["bars"]):
                v = max(0, b["value"])
                y1, y2 = y(acc + v), y(acc)
                fill = "url(#h)" if b.get("scenario") else colors[bi]
                parts.append(
                    f'<rect x="{x0 + (slot - inner) / 2:.1f}" y="{y1:.1f}" width="{inner:.1f}" height="{max(0.5, y2 - y1):.1f}" fill="{fill}"/>'
                )
                acc += v
        else:
            bw = inner / len(g["bars"])
            for bi, b in enumerate(g["bars"]):
                v = b["value"]
                x = x0 + (slot - inner) / 2 + bi * bw
                yt, yb = sorted((y(v), y(0)))
                fill = "url(#h)" if b.get("scenario") else colors[bi]
                stroke = (
                    f' stroke="{PRIMARY}" stroke-dasharray="3 2"'
                    if b.get("scenario")
                    else ""
                )
                parts.append(
                    f'<rect x="{x:.1f}" y="{yt:.1f}" width="{max(1.0, bw - 1.5):.1f}" height="{max(0.5, yb - yt):.1f}" rx="1.5" fill="{fill}"{stroke}/>'
                )
                if show_vals:
                    parts.append(
                        _text(
                            x + (bw - 1.5) / 2,
                            (yt - 3) if v >= 0 else yb + 10,
                            short(v),
                            9,
                            "middle",
                            TEXT,
                            600,
                        )
                    )
    parts.append(
        f'<line x1="{left}" x2="{W - 6}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="{LIGHT_GREY}"/>'
    )
    parts.append(_xlabels([g["label"] for g in groups], xs, H - 10))
    if names:
        parts.append(_legend(names, colors, scen, 12))
    return _page(_svg(H, "".join(parts), title, HATCH), footnote), 290


def line(
    series: list[dict], labels: list[str], footnote: str, title: str
) -> tuple[str, int]:
    """series: [{"name", "values": [float|None]}]"""
    allv = [v for s in series for v in s["values"] if v is not None]
    hi, lo = max(allv + [0]), min(allv + [0])
    multi = len(series) > 1
    legend_h = 18 if multi else 0
    H = 250.0
    left, top, bot = 38.0, 14.0 + legend_h, H - 26 - (24 if _rotate(labels) else 0)
    grid, y = _axis(lo, hi or 1, top, bot, left)
    n = len(labels)
    xs = [
        left + 8 + (W - 6 - left - 16) * (i / (n - 1) if n > 1 else 0.5)
        for i in range(n)
    ]
    colors = _colors(len(series)) if multi else [PRIMARY]
    parts = [grid]
    for si, s in enumerate(series):
        pts = [(xs[i], y(v)) for i, v in enumerate(s["values"]) if v is not None]
        if len(pts) > 1:
            parts.append(
                f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}" fill="none" stroke="{colors[si]}" stroke-width="2.2" stroke-linejoin="round"/>'
            )
        dots = n <= 14
        for a, b in pts if dots else pts[-1:]:
            parts.append(
                f'<circle cx="{a:.1f}" cy="{b:.1f}" r="2.8" fill="{colors[si]}"/>'
            )
        if n <= 6 and not multi:
            parts += [
                _text(a, b - 7, short(v), 9, "middle", TEXT, 600)
                for (a, b), v in zip(pts, [v for v in s["values"] if v is not None])
            ]
    parts.append(_xlabels(labels, xs, H - 10))
    if multi:
        parts.append(_legend([s["name"] for s in series], colors, set(), 12))
    return _page(_svg(H, "".join(parts), title), footnote), 290


def donut(
    points: list[tuple[str, float]], footnote: str, title: str
) -> tuple[str, int]:
    pts = [(lbl, abs(v)) for lbl, v in points if v]
    total = sum(v for _, v in pts) or 1.0
    cx, cy, r, sw = 100.0, 110.0, 70.0, 30.0
    colors = _colors(len(pts))
    parts, a0 = [], -math.pi / 2
    circ = 2 * math.pi * r
    acc = 0.0
    for (_, v), c in zip(pts, colors):
        frac = v / total
        parts.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{c}" stroke-width="{sw}" '
            f'stroke-dasharray="{max(0.0, frac * circ - 1.2):.2f} {circ:.2f}" stroke-dashoffset="{-acc * circ:.2f}" transform="rotate(-90 {cx} {cy})"/>'
        )
        acc += frac
    parts.append(_text(cx, cy - 2, "Total", 10, "middle", GREY))
    parts.append(_text(cx, cy + 12, escape(short(total), quote=False), 14, "middle", TEXT, 700))
    n = len(pts)
    step = min(26.0, 200.0 / max(1, n))
    y0 = 110 - step * n / 2 + 10
    for i, ((lbl, v), c) in enumerate(zip(pts, colors)):
        y = y0 + i * step
        parts.append(
            f'<rect x="196" y="{y - 9:.1f}" width="10" height="10" rx="2" fill="{c}"/>'
        )
        parts.append(
            _text(
                212,
                y,
                f"{_t(lbl, 18)} · {v / total * 100:.0f}%",
                10.5,
                fill=TEXT,
                weight=600,
            )
        )
        parts.append(_text(212, y + 10.5, escape(chf(v), quote=False), 9.5, fill=GREY))
    return _page(_svg(220, "".join(parts), title), footnote), 270




def _fv(figs: dict[str, dict], ref: str | None) -> float | None:
    f = figs.get(ref or "")
    return None if f is None else f["value"]


def render(
    node: dict, figures: list[dict], footnote: str = ""
) -> tuple[str, int] | None:
    figs = {f["id"]: f for f in figures}
    title = node.get("title") or ""
    t = node["type"]
    view = node.get("view")
    if t == "compare":
        pair = [
            ("Before", _fv(figs, node.get("before_fig"))),
            ("After", _fv(figs, node.get("after_fig"))),
        ]
        groups = [
            {"label": lbl, "bars": [{"label": lbl, "value": v}]}
            for lbl, v in pair
            if v is not None
        ]
        return bars(groups, [], False, footnote, title) if groups else None
    if t == "flow" and view not in ("bar", "line", "donut"):
        src = [
            (p["label"], abs(v))
            for p in node.get("sources", [])
            if (v := _fv(figs, p["fig"])) and v > 0
        ]
        snk = [
            (p["label"], abs(v))
            for p in node.get("sinks", [])
            if (v := _fv(figs, p["fig"])) and v > 0
        ]
        return flow(title, src, snk, footnote) if src and snk else None
    series_src = node.get("sinks") if t == "flow" else node.get("series")
    if node.get("groups") and t != "flow":
        groups = []
        for g in node["groups"]:
            bs = [
                {"label": b["label"], "value": v, "scenario": bool(b.get("scenario"))}
                for b in g["bars"]
                if (v := _fv(figs, b["fig"])) is not None
            ]
            if bs:
                groups.append({"label": g["label"], "bars": bs})
        if not groups:
            return None
        legend = list(node.get("legend") or [])
        if (view == "line" or t == "line") and _temporal([g["label"] for g in groups]):
            k = max(len(g["bars"]) for g in groups)
            names = legend or [b["label"] for b in groups[0]["bars"]]
            series = [
                {
                    "name": names[i] if i < len(names) else f"Series {i + 1}",
                    "values": [
                        g["bars"][i]["value"] if i < len(g["bars"]) else None
                        for g in groups
                    ],
                }
                for i in range(k)
            ]
            return line(series, [g["label"] for g in groups], footnote, title)
        return bars(groups, legend, node.get("stacked") is True, footnote, title)
    pts = [
        (p["label"], v)
        for p in series_src or []
        if (v := _fv(figs, p["fig"])) is not None
    ]
    if not pts:
        return None
    kind = view if view in ("bar", "line", "donut") else ("bar" if t == "flow" else t)
    if kind == "donut":
        return donut(pts, footnote, title)
    if kind == "line" and _temporal([lbl for lbl, _ in pts]):
        return line(
            [{"name": title, "values": [v for _, v in pts]}],
            [lbl for lbl, _ in pts],
            footnote,
            title,
        )
    return bars(
        [
            {
                "label": lbl,
                "bars": [{"label": lbl, "value": abs(v) if t == "flow" else v}],
            }
            for lbl, v in pts
        ],
        [],
        False,
        footnote,
        title,
    )
