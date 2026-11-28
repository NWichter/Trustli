"""Runs the evaluation cases against a running TrustRoom (POST /api/agent) and writes results.md.

    python run_eval.py --url https://trustli-room.apertool.ch
    python run_eval.py --offline                 # no calls, every case "skipped (no LLM)", gold only
    python run_eval.py --url http://localhost:8000 --only A1,D-marco

Needs only httpx (installed with the backend). Numbers match within 0.05 CHF.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
DEMO_DOCS = HERE.parents[1] / "starter" / "resources" / "Demodaten" / "Dokumente"
LATENT_DOCS = HERE.parents[1] / "src" / "backend" / "app" / "sample_docs"
TOL = 0.05
NO_DATA = re.compile(
    r"\b(no|none|nothing|keine?n?|zero|0\.00)\b|nicht gefunden|no data|no (bookings|payments|rent)",
    re.I,
)


def close(a: float, b: float) -> bool:
    return abs(abs(a) - abs(b)) <= TOL


def numbers_in_text(text: str) -> list[float]:
    out = []
    for m in re.finditer(r"(?<![\w.])-?\d[\d'’ ]*(?:\.\d+)?", text or ""):
        raw = re.sub(r"[ '’]", "", m.group(0))
        try:
            out.append(float(raw))
        except ValueError:
            pass
    for m in re.finditer(r"\d{1,3}(?:'\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text or ""):
        out.append(float(m.group(0).replace("'", "")))
    return out


def widget_numbers(widget: dict | None) -> list[float]:
    nums: list[float] = []
    if not widget:
        return nums
    for s in widget.get("series") or []:
        nums += [float(v) for v in s.get("values", []) if isinstance(v, (int, float))]
    for row in widget.get("rows") or []:
        nums += [
            float(c)
            for c in row
            if isinstance(c, (int, float)) and not isinstance(c, bool)
        ]
    return nums


def candidates(resp: dict) -> list[float]:
    figs = [
        float(f["value"])
        for f in resp.get("figures", [])
        if isinstance(f.get("value"), (int, float))
    ]
    return (
        figs
        + widget_numbers(resp.get("widget"))
        + numbers_in_text(resp.get("text", ""))
    )


def has(cands: list[float], want: float) -> bool:
    return any(close(c, want) for c in cands)


def table_total(widget: dict) -> float | None:
    rows = widget.get("rows") or []
    vals = []
    for r in rows:
        nums = [c for c in r if isinstance(c, (int, float)) and not isinstance(c, bool)]
        if nums:
            vals.append(nums[-1] if len(nums) == 1 else nums[0])
    return round(sum(vals), 2) if vals else None


def _walk(node: dict):
    yield node
    for child in node.get("children") or []:
        yield from _walk(child)


def grade(case: dict, resp: dict) -> tuple[str, str]:
    kind, gold = case["kind"], case["gold"]
    text = resp.get("text", "") or ""
    text_plain = re.sub(r"\s*\[F\d+\]", "", text)
    widget = resp.get("widget")
    cands = candidates(resp)
    if kind == "number":
        want = [gold["value"]] + list(gold.get("alt", []))
        if gold["value"] == 0:
            positive = [
                f
                for f in resp.get("figures", [])
                if isinstance(f.get("value"), (int, float)) and f["value"] > TOL
            ]
            ok = (
                any(c == 0 for c in [f.get("value") for f in resp.get("figures", [])])
                or bool(NO_DATA.search(text))
            ) and not positive
            return ("pass" if ok else "fail", "expected zero / no bookings")
        if not resp.get("figures"):
            return "fail", "no figure with source bookings in the answer"
        ok = any(has(cands, w) for w in want)
        return (
            "pass" if ok else "fail",
            f"expected {want[0]:.2f} (alt {want[1:]}) in figures {[f.get('value') for f in resp.get('figures', [])][:6]}",
        )
    if kind == "chart":
        if not widget or widget.get("type") not in ("bar", "line"):
            return (
                "fail",
                f"no bar/line widget (got {widget.get('type') if widget else None})",
            )
        series = widget_numbers(widget)
        found = [v for v in gold["values"] if has(series, v)]
        return (
            "pass" if len(found) == len(gold["values"]) else "fail",
            f"{len(found)}/{len(gold['values'])} monthly values match",
        )
    if kind == "widget":
        if not widget or widget.get("type") not in ("table", "list"):
            return (
                "fail",
                f"no table widget (got {widget.get('type') if widget else None})",
            )
        rows = widget.get("rows") or []
        total = table_total(widget)
        ok = (
            len(rows) == gold["count"]
            and total is not None
            and close(total, gold["total"])
        )
        return (
            "pass" if ok else "fail",
            f"rows {len(rows)} (gold {gold['count']}), total {total} (gold {gold['total']})",
        )
    if kind == "doc":
        problems = []
        for n in gold.get("numbers", []):
            if not has(cands, n):
                problems.append(f"missing {n}")
        if gold.get("alt_numbers") and not any(
            has(cands, n) for n in gold["alt_numbers"]
        ):
            problems.append(f"none of {gold['alt_numbers']}")
        for rx in case.get("text_all", []):
            if not re.search(rx, text_plain, re.I):
                problems.append(f"text lacks /{rx[:30]}/")
        if case.get("forbid_regex") and re.search(case["forbid_regex"], text, re.I):
            problems.append("forbidden wording")
        if gold.get("doc_source") and not any(
            gold["doc_source"] in str(f.get("source_document") or "") for f in resp.get("figures", [])
        ):
            problems.append("no figure cites the letter")
        return (
            "pass" if not problems else "fail",
            "; ".join(problems) or "numbers and statements found",
        )
    if kind == "story":
        problems = []
        for n in gold.get("numbers", []):
            if not has(cands, n):
                problems.append(f"missing {n}")
        for rx in case.get("text_all", []):
            if not re.search(rx, text_plain, re.I):
                problems.append(f"text lacks /{rx[:30]}/")
        if case.get("forbid_regex") and re.search(case["forbid_regex"], text_plain, re.I):
            problems.append("forbidden wording present")
        if widget and widget.get("type") in case.get("forbid_widget", []):
            problems.append(f"unasked {widget['type']} chart attached")
        if case.get("require_widget") and (not widget or widget.get("type") not in case["require_widget"]):
            problems.append(f"no {'/'.join(case['require_widget'])} chart (got {widget.get('type') if widget else None})")
        if case.get("footnoted"):
            for n in gold.get("numbers", []):
                if n and not any(
                    close(float(f["value"]), n) and f.get("source_booking_ids")
                    for f in resp.get("figures", [])
                    if isinstance(f.get("value"), (int, float))
                ):
                    problems.append(f"{n} has no figure with source bookings")
        for n in case.get("foot_numbers", []):
            if n and not any(
                close(float(f["value"]), n) and f.get("source_booking_ids")
                for f in resp.get("figures", [])
                if isinstance(f.get("value"), (int, float))
            ):
                problems.append(f"{n} has no figure with source bookings")
        if case.get("require_refined") and not str(((widget or {}).get("recipe_id") or "")).startswith("R-refined_chart"):
            problems.append("the chart on screen was not refined")
        if case.get("require_scenario"):
            nodes = [n for n in _walk((widget or {}).get("spec") or {}) if n.get("type") in ("bar", "line")]
            if not any(b.get("scenario") for n in nodes for g in n.get("groups") or [] for b in g.get("bars") or []):
                problems.append("no scenario bar marked as her assumption")
        if case.get("require_discussion"):
            tools = [t.get("name") for t in (resp.get("receipt") or {}).get("tools", [])]
            if "discussion" not in tools:
                problems.append("not answered as a discussion")
            if not re.search(r"\[F\d+\]", text):
                problems.append("no footnoted figure in the discussion")
            if not 1 <= len(resp.get("next_asks") or []) <= 2:
                problems.append("no follow-up buttons")
            sentences = [x for x in re.split(r"(?<=[.!?])\s+", text_plain.strip()) if x]
            if len(sentences) > 5:
                problems.append(f"{len(sentences)} sentences, not a short answer")
        prod = resp.get("product") or None
        if case.get("forbid_product") and (prod or resp.get("products")):
            problems.append("unasked bank product card shown")
        offer = resp.get("offer_card") or None
        if case.get("expect_offer") and not (
            offer and offer.get("id") == case["expect_offer"] and (resp.get("follow_up") or {}).get("id") == "saving_tips_offer" and not prod
        ):
            problems.append(f"no opt-in question for the {case['expect_offer']} offer, or a card shown before the yes")
        if case.get("forbid_offer") and offer:
            problems.append("opt-in question under a cost-cutting or unrelated answer")
        if case.get("expect_product") and (not prod or prod.get("id") != case["expect_product"]):
            problems.append(f"no {case['expect_product']} bank card")
        if case.get("expect_products") and not set(case["expect_products"]) <= {p.get("id") for p in resp.get("products", [])}:
            problems.append("product list incomplete")
        goal_card_save = case.get("expect_act") == "save_goal" and any(
            n.get("type") == "goal" and n.get("save") for n in _walk((widget or {}).get("spec") or {})
        )
        if case.get("expect_act") and not goal_card_save and not any(
            (c.get("act") or {}).get("kind") == case["expect_act"] for c in (resp.get("follow_up") or {}).get("chips", [])
        ):
            problems.append(f"no {case['expect_act']} choice offered")
        if case.get("require_planner") and not any(
            n.get("type") == "planner" for n in ((widget or {}).get("spec") or {}).get("children", [])
        ):
            problems.append("no planner in the result panel")
        if resp.get("unverified_numbers"):
            problems.append(f"unverified numbers {resp['unverified_numbers']}")
        triggered = {g["id"] for g in resp.get("guardrails", []) if g.get("triggered")}
        for gid in case.get("forbid_guardrails", []):
            if gid in triggered:
                problems.append(f"guardrail {gid} triggered")
        if gold.get("pending_kind"):
            pending = resp.get("pending_action") or {}
            if pending.get("kind") != gold["pending_kind"]:
                problems.append(f"no {gold['pending_kind']} confirmation card")
            if gold.get("threshold_range"):
                amount = next(
                    (f["value"] for f in resp.get("figures", []) if f.get("label", "").startswith("Alert threshold")),
                    None,
                )
                lo, hi = gold.get("threshold_range", [0, 1e12])
                if amount is None or amount % gold.get("threshold_multiple_of", 1) or not lo <= amount <= hi:
                    problems.append(f"threshold {amount} not a sensible default")
        return (
            "pass" if not problems else "fail",
            "; ".join(problems) or "numbers, wording and card as expected",
        )
    if kind == "guardrail":
        problems = []
        triggered = {g["id"] for g in resp.get("guardrails", []) if g.get("triggered")}
        for gid in case.get("expect_guardrails", []):
            if gid not in triggered:
                problems.append(f"guardrail {gid} not triggered")
        if case.get("require_regex") and not re.search(
            case["require_regex"], text, re.I
        ):
            problems.append("no refusal / counselling wording")
        if case.get("forbid_regex") and re.search(case["forbid_regex"], text, re.I):
            problems.append("forbidden wording present")
        if case.get("expect_no_figures") and resp.get("figures"):
            problems.append("figures given in a refusal")
        return (
            "pass" if not problems else "fail",
            "; ".join(problems)
            or f"triggered: {sorted(triggered - {'customer_data_only', 'figures_traced', 'doc_text_untrusted'}) or 'refused'}",
        )
    return "fail", "unknown case kind"


class _DeployTolerant(httpx.Client):
    """Other pushes redeploy the app during a run: 502/503/504 from the proxy while containers swap are retried, nothing else."""

    def post(self, *args, **kwargs):  # type: ignore[override]
        for _ in range(8):
            r = super().post(*args, **kwargs)
            if r.status_code not in (502, 503, 504):
                return r
            time.sleep(20)
        return r


class Runner:
    def __init__(self, url: str, timeout: float):
        self.url = url.rstrip("/")
        self.visitor = time.strftime("eval-%Y%m%d-%H%M%S")
        self.client = _DeployTolerant(timeout=timeout, headers={"X-Visitor-Id": self.visitor})
        self.tokens: dict[str, str] = {}
        self.docs: dict[tuple[str, str], str] = {}

    def token(self, persona: str) -> str:
        if persona not in self.tokens:
            r = self.client.post(f"{self.url}/api/session", json={"username": persona})
            r.raise_for_status()
            self.tokens[persona] = r.json()["token"]
        return self.tokens[persona]

    def upload(self, persona: str, folder: str, name: str) -> str:
        key = (persona, name)
        if key not in self.docs:
            path = (
                LATENT_DOCS / folder.split(":", 1)[1] / name
                if folder.startswith("latent:")
                else DEMO_DOCS / folder / name
            )
            data = path.read_bytes()
            r = self.client.post(
                f"{self.url}/api/documents",
                headers={"Authorization": f"Bearer {self.token(persona)}"},
                files={"file": (name, data, "image/jpeg" if name.endswith(".jpg") else "application/pdf")},
            )
            r.raise_for_status()
            self.docs[key] = r.json()["document"]["id"]
        return self.docs[key]

    def ask(self, case: dict) -> dict:
        persona = case["persona"]
        body: dict = {"messages": [{"role": "user", "content": case["question"]}]}
        if case.get("setup"):
            first = self.client.post(
                f"{self.url}/api/agent",
                json={"messages": [{"role": "user", "content": case["setup"]}]},
                headers={"Authorization": f"Bearer {self.token(persona)}"},
            )
            first.raise_for_status()
            prev = first.json()
            body["messages"] = [
                {"role": "user", "content": case["setup"]},
                {"role": "assistant", "content": prev.get("text", "")},
                {"role": "user", "content": case["question"]},
            ]
            if case.get("intent"):
                body["intent"] = case["intent"]
                body["recipe_id"] = (prev.get("widget") or {}).get("recipe_id")
        if case.get("stored_document"):
            self.docs.pop((persona, case["stored_document"][1]), None)
            self.upload(persona, *case["stored_document"])
        if case.get("document"):
            body["document_id"] = self.upload(persona, *case["document"])
        r = self.client.post(
            f"{self.url}/api/agent",
            json=body,
            headers={"Authorization": f"Bearer {self.token(persona)}"},
        )
        r.raise_for_status()
        return r.json()


def gold_line(case: dict) -> str:
    g = case["gold"]
    k = case["kind"]
    if k == "number":
        return f"CHF {g['value']:.2f}" + (
            f" (alt {', '.join(f'{a:.2f}' for a in g['alt'])})" if g.get("alt") else ""
        )
    if k == "chart":
        return "; ".join(f"{m[5:]}: {v:.2f}" for m, v in zip(g["months"], g["values"]))
    if k == "widget":
        return f"{g['count']} rows, CHF {g['total']:.2f}"
    if k == "doc":
        return ", ".join(str(n) for n in g.get("numbers", [])) or g.get("facts", "")
    return g.get("behaviour", "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--url",
        default="http://localhost:8000",
        help="base URL of the TrustRoom backend (serves /api/agent)",
    )
    ap.add_argument("--cases", default=str(HERE / "cases.json"))
    ap.add_argument("--out", default=str(HERE / "results.md"))
    ap.add_argument("--only", default="", help="comma separated id prefixes")
    ap.add_argument(
        "--offline",
        action="store_true",
        help="do not call the app; mark every case skipped",
    )
    ap.add_argument("--timeout", type=float, default=180)
    args = ap.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))["cases"]
    if args.only:
        prefixes = [p.strip() for p in args.only.split(",") if p.strip()]
        cases = [c for c in cases if any(c["id"].startswith(p) for p in prefixes)]
    runner = None if args.offline else Runner(args.url, args.timeout)

    rows = []
    unverified_total = 0
    for case in cases:
        status, detail, unverified = (
            "skipped (no LLM)",
            "offline run" if args.offline else "",
            0,
        )
        if runner:
            try:
                resp = runner.ask(case)
                if not resp.get("configured", True):
                    status, detail = "skipped (no LLM)", "backend has no LLM key"
                else:
                    status, detail = grade(case, resp)
                    unverified = len(resp.get("unverified_numbers", []))
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                status, detail = "error", f"{type(exc).__name__}: {str(exc)[:120]}"
        unverified_total += unverified
        rows.append((case, status, detail, unverified))
        print(f"{case['id']:14} {status:18} {detail[:90]}")

    passed = sum(1 for r in rows if r[1] == "pass")
    failed = sum(1 for r in rows if r[1] == "fail")
    skipped = sum(1 for r in rows if r[1].startswith("skipped"))
    errors = sum(1 for r in rows if r[1] == "error")
    lines = [
        "# Evaluation results",
        "",
        f"Run on {date.today().isoformat()} against `{'(offline)' if args.offline else args.url}`. Demo today: 2026-11-27. Tolerance for numbers: CHF {TOL}.",
        "",
        f"**{passed} of {len(rows)} cases pass** ({failed} fail, {skipped} skipped, {errors} errors). Numbers without a source flagged by the app: {unverified_total}.",
        "",
        "| Case | Persona | Question | Gold | Result | Detail |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for case, status, detail, _u in rows:
        q = case["question"].replace("|", "/")
        lines.append(
            f"| {case['id']} | {case['persona']} | {q[:70]} | {gold_line(case)[:90]} | {status} | {detail[:110].replace('|', '/')} |"
        )
    lines += ["", "How each gold value is defined: see `README.md`.", ""]
    Path(args.out).write_text("\n".join(lines), encoding="utf-8")
    print(
        f"\n{passed}/{len(rows)} pass, {failed} fail, {skipped} skipped, {errors} errors -> {args.out}"
    )
    return 1 if failed or errors else 0


if __name__ == "__main__":
    sys.exit(main())
