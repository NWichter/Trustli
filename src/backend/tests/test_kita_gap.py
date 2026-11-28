
import re

from test_daniela_demo import ask, plain


def test_kita_gap_matches_panel(monkeypatch):
    out = ask(monkeypatch, "Help me make a plan to pay for the Kita")
    text = plain(out["answer"])
    m = re.search(r"short by CHF\s*([\d'.]+\d)", text)
    assert m, text
    chat_gap = float(m.group(1).replace("'", ""))
    assert "is missing" not in text
    w = next(n for n in out["widget"]["spec"]["children"] if n["type"] == "planner")
    figs = out["figures"]
    figs = figs if isinstance(figs, dict) else {f["id"]: f for f in figs}
    income = sum(figs[s["fig"]]["value"] for s in w["sources"])
    spend = sum(i["value"] for i in w["items"])
    assert abs((spend - income) - chat_gap) < 0.02
