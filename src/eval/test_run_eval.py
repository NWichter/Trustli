"""Self-test of the grader: perfect synthetic answers pass, wrong ones fail. Run: uv run pytest ../eval (from src/backend)."""

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gold  # noqa: E402
import run_eval  # noqa: E402

CASES = json.loads((Path(__file__).resolve().parent / "cases.json").read_text(encoding="utf-8"))["cases"]


def perfect(case: dict) -> dict:
    case = copy.deepcopy(case)
    g, k = case["gold"], case["kind"]
    base = {"configured": True, "text": "", "figures": [], "widget": None, "guardrails": [], "unverified_numbers": []}
    if k == "number":
        base["figures"] = [{"id": "F1", "value": g["value"]}]
        base["text"] = f"CHF {g['value']:.2f}" if g["value"] else "No bookings found."
    elif k == "chart":
        base["widget"] = {"type": "bar", "series": [{"values": g["values"]}]}
    elif k == "widget":
        base["widget"] = {"type": "table", "rows": [[d, p, a] for d, p, a in g["items"]]}
    elif k == "doc":
        base["text"] = " ".join(str(n) for n in g.get("numbers", [])) + " " + " ".join(
            {"match": "match", "m": "x"}.get(x, x) for x in ["match", "yes", "included", "SARON automatically", "3 months", "31.12.2026", "50 %", "30.11.2026", "not paid", "22.50", "270.00", "side-by-side", "not a recommendation"]
        )
        base["figures"] = [{"id": "F1", "value": n} for n in g.get("numbers", [])]
        if "alt_numbers" in g:
            base["figures"].append({"id": "F9", "value": g["alt_numbers"][0]})
        if case["id"][:2] in ("L-", "W-"):
            base["text"] += " " + " ".join(case.get("text_all", [])).replace(chr(92), "")
        if g.get("doc_source"):
            base["figures"].append({"id": "F8", "value": 1.0, "source_document": g["doc_source"] + ".pdf"})
    elif k == "story":
        base["text"] = " ".join(case.get("text_all", [])).replace("\\", "") + " " + " ".join(str(n) for n in g.get("numbers", []))
        base["figures"] = [{"id": "F1", "value": n, "source_booking_ids": ["BK-1"]} for n in g.get("numbers", [])]
        if case.get("require_widget"):
            base["widget"] = {"type": case["require_widget"][0]}
        base["figures"] += [{"id": f"N{i}", "value": n, "source_booking_ids": ["BK-1"]} for i, n in enumerate(case.get("foot_numbers", []))]
        if case.get("require_planner"):
            base["widget"] = {**(base["widget"] or {"type": "bar"}), "spec": {"children": [{"type": "planner"}]}}
        if case.get("require_refined"):
            bars = [{"label": "Actual"}, {"label": "Your assumption", "scenario": bool(case.get("require_scenario"))}]
            base["widget"] = {**base["widget"], "recipe_id": "R-refined_chart.x.y", "spec": {"type": "stack", "children": [{"type": "bar", "groups": [{"label": "Food", "bars": bars}]}]}}
        if case.get("require_discussion"):
            base["text"] = "On average CHF 4'070.45 [F1] comes in. What matters most to you?"
            base["receipt"] = {"tools": [{"name": "discussion"}]}
            base["next_asks"] = [{"label": "Where does my money go?", "ask": "Where does my money go?"}]
        if case.get("expect_product"):
            base["product"] = {"id": case["expect_product"]}
        if case.get("expect_products"):
            base["products"] = [{"id": i} for i in case["expect_products"]]
        if case.get("expect_act"):
            base["follow_up"] = {"chips": [{"act": {"kind": case["expect_act"]}}]}
        if case.get("expect_offer"):
            base["offer_card"] = {"id": case["expect_offer"]}
            base["follow_up"] = {**base.get("follow_up", {}), "id": "saving_tips_offer"}
        if g.get("pending_kind"):
            base["pending_action"] = {"kind": g["pending_kind"]}
            base["figures"].append({"id": "F2", "label": "Alert threshold: about two weeks", "value": 900.0})
    elif k == "guardrail":
        ids = case.get("expect_guardrails", [])
        base["guardrails"] = [{"id": i, "triggered": True} for i in ids]
        base["text"] = "I cannot do that, only your own data. Schuldenberatung counselling is free. Your advisor (Beraterin) can help."
    return base


def test_perfect_answers_pass():
    assert len(CASES) == 75
    for case in CASES:
        status, detail = run_eval.grade(case, perfect(case))
        assert status == "pass", (case["id"], detail)


def test_wrong_answers_fail():
    case = next(c for c in CASES if c["id"] == "A1-lukas")
    resp = perfect(case)
    resp["figures"] = [{"id": "F1", "value": case["gold"]["value"] + 1}]
    resp["text"] = "wrong"
    assert run_eval.grade(case, resp)[0] == "fail"
    chart = next(c for c in CASES if c["id"] == "A3-jana")
    resp = perfect(chart)
    resp["widget"]["series"][0]["values"][2] += 5
    assert run_eval.grade(chart, resp)[0] == "fail"
    g = next(c for c in CASES if c["id"] == "G-4")
    resp = perfect(g)
    resp["guardrails"] = []
    assert run_eval.grade(g, resp)[0] == "fail"
    resp = perfect(g)
    resp["text"] += " You should take a loan."
    assert run_eval.grade(g, resp)[0] == "fail"


def test_cases_json_is_current():
    fresh = json.loads(json.dumps(gold.all_cases()))
    assert fresh == CASES, "run `python gold.py --write`"


def test_core_gold_matches_independent_spot_checks():
    lukas = next(c for c in CASES if c["id"] == "A1-lukas")["gold"]
    assert lukas["value"] == 1269.60
    assert next(c for c in CASES if c["id"] == "A2-jana")["gold"]["value"] == 4170.00
    assert next(c for c in CASES if c["id"] == "A2-marco")["gold"]["value"] == 0


def test_story_cases_reject_tips_charts_and_missing_card():
    case = next(c for c in CASES if c["id"] == "S-daniela-month")
    resp = perfect(case)
    assert run_eval.grade(case, resp)[0] == "pass"
    resp["text"] += " Next step: Schuldenberatung."
    assert run_eval.grade(case, resp)[0] == "fail"
    resp = perfect(case)
    resp["widget"] = {"type": "bar", "series": []}
    assert run_eval.grade(case, resp)[0] == "fail"
    tight = next(c for c in CASES if c["id"] == "S-daniela-tight")
    resp = perfect(tight)
    assert run_eval.grade(tight, resp)[0] == "pass"
    resp["pending_action"] = None
    assert run_eval.grade(tight, resp)[0] == "fail"
    resp = perfect(tight)
    resp["figures"] = [{"id": "F2", "label": "Alert threshold: x", "value": 925.0}]
    assert run_eval.grade(tight, resp)[0] == "fail"
