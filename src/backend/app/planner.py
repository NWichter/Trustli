
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from statistics import median

from . import amounts, analysis, categorize, payday, uispec
from . import demo
from .ledger import Ledger
from .recipes import RecipeError, Run, ph

FIXED_CATS = (
    "housing_rent",
    "insurance_health",
    "taxes",
    "loan_interest_amortisation",
    "utilities_telecom",
    "childcare_education",
    "fees",
    "savings_transfers",
)
INCOME_CATS = {"income_salary", "income_other"}
PARAM_KEYS = (
    "items",
    "month",
    "goal",
    "amount",
    "label",
    "target",
    "by",
    "monthly",
    "rest",
    "topic",
    "question",
)


CREDIT = re.compile(
    r"\b(loans?|credits?|darlehen|kredit\w*|mortgages?|hypothek\w*|leasing|invest\w*|etfs?|stocks?|aktien|crypto|bitcoin)\b",
    re.I,
)
SAVE_VERB = re.compile(
    r"\b(save|saving|savings|spar\w*|ansparen|put aside|set aside|zurücklegen|beiseite)\b",
    re.I,
)
FIT_WORDS = re.compile(
    r"\b(enough|reicht|reichen|fit|fits|possible|möglich|geht|schaff\w*|manage|afford|leisten|can i|kann ich|is it ok)\b",
    re.I,
)
GOAL_WORD = re.compile(r"\b(goal|ziel|sparziel)\b", re.I)
SHOULD_BUY = re.compile(
    r"\b(should|shall)\s+(i|we)\s+(buy|get|purchase|order)\b|\bsoll(?:en|te|ten)?\s+(?:ich|wir)\b.{0,40}\b(kaufen|anschaffen|bestellen)\b",
    re.I,
)
PER_MONTH = re.compile(
    r"\b(per month|a month|each month|monthly|pro monat|im monat|monatlich|jeden monat)\b",
    re.I,
)
AFFORD = re.compile(
    r"\b(afford|leisten|anschaffen|gönnen)\b|\b(can|could|may|kann|könnte)\s+(i|we|ich|wir)\b.{0,25}\b(buy|get|purchase|kaufen|spend|ausgeben|treat)\b"
    r"|\b(should|shall|sollen|sollte|sollten)\s+(i|we|ich|wir)\b.{0,25}\b(buy|get|purchase|kaufen)\b"
    r"|\b(is it ok|is it okay|would it be ok|what if)\b.{0,25}\b(i|we)\s+(buy|get|purchase)\b",
    re.I,
)
GOAL_CREATE = re.compile(
    r"\b(create|make|set up|start|add|new|open|erstell\w*|anleg\w*|neues?)\b.{0,25}\b(goal|ziel|sparziel)\b"
    r"|\b(i want to|i'd like to|i would like to|help me|let me|ich möchte|ich will)\s+(save|start saving|spar\w*)\s+(up\s+)?(for|für)\b"
    r"|\bsav(e|ing)\s+up\s+for\b",
    re.I,
)
VAGUE_LABEL = re.compile(r"^(this|that|it|them|something|das|dies|es)$", re.I)
SPEND_VERB = re.compile(
    r"\b(spend|budget|plan\w*|ausgeben|ausgabe\w*|einplanen|budgetier\w*|allocate|reserve|gönnen)\b",
    re.I,
)
LEFT_WORDS = re.compile(
    r"\b(left|remain\w*|übrig|bleibt|verbleib\w*|rest|plan|planen|next month|nächsten monat|how much|wie viel|wieviel|what'?s left|whats left)\b",
    re.I,
)
PAST_ONLY = re.compile(r"\b(spent|ausgegeben|paid)\b", re.I)
PLAN_RX = re.compile(
    r"\b(make|build|create|draw|help|show|set up|erstell\w*|mach\w*|zeig\w*|hilf\w*|plane?)\b.{0,40}\b(plan|planner|planung|budget)\b|\b(budget planner|planner|finanzplan)\b",
    re.I,
)
PLAN_GOAL = re.compile(
    r"\b(?:pay(?:ing)?(?:\s+for)?|bezahlen|cover|finanzier\w*|deck\w*)\s+(?:my |the |our |die |den |das |meine |unsere )?([\w ]{3,30}?)(?=[,.?!;]|\s+(?:where|wo|and|und|how|wie|but|aber)\b|$)",
    re.I,
)
PRODUCT_ASK = re.compile(
    r"\b(what|which|was|welche)\b.{0,40}\b(offer\w*|products?|angebot\w*|bietet|bieten|have you|do you have)\b.{0,50}\b(saving|savings|save|spar\w*|pension|retirement|vorsorge|3a|child|children|kids?|youth|kinder|emergency|notgroschen|budget)\b"
    r"|\b(what|which)\b.{0,25}\b(bank|you)\b.{0,15}\b(offer|offers|provide|have)\b.{0,30}\b(saving|savings|pension|retirement|3a|children|kids)\b"
    r"|\bwas bietet\b.{0,30}\b(bank|ihr)\b.{0,30}\b(spar\w*|vorsorge|3a|rente|kinder)\b",
    re.I,
)


def product_topic(q: str) -> str:
    if re.search(r"pension|retire\w*|vorsorge|rente|3a", q, re.I):
        return "pension"
    if re.search(r"child|children|kids?|youth|kinder|lina", q, re.I):
        return "child"
    if re.search(r"budget", q, re.I):
        return "budget"
    return "saving"


def route(question: str, today: date | None = None) -> tuple[str, dict] | None:
    q = question or ""
    today = today or date.today()
    if len(q) > 400:
        return None
    if PRODUCT_ASK.search(q) and not CREDIT.search(q):
        return "bank_products", {"topic": product_topic(q)}
    if CREDIT.search(q):
        return None
    found = amounts.find_amounts(q)
    deadline = amounts.parse_deadline(q, today)
    if found and (SAVE_VERB.search(q) or GOAL_WORD.search(q)):
        a = found[0].value
        if deadline and deadline > today:
            label = _goal_label(q)
            return "savings_goal", {
                "target": a,
                "by": deadline.isoformat(),
                "label": label,
            }
        if PER_MONTH.search(q) and FIT_WORDS.search(q):
            return "savings_goal", {"monthly": a, "label": _goal_label(q)}
        if not PER_MONTH.search(q) and not re.search(r"\b(where|how|wo|wie)\b", q, re.I):
            label = _goal_label(q)
            if label or GOAL_WORD.search(q):
                return "savings_goal", {"target": a, "label": label}
    if SHOULD_BUY.search(q) and demo.on():
        label = _purchase_label(q)
        if found:
            return "afford_amount", {"amount": found[0].value, "label": label}
        return "purchase_check", {"label": label}
    if (
        not found
        and demo.on()
        and SAVE_VERB.search(q)
        and not re.search(r"\b(where|how|wo|wie|much|viel)\b", q, re.I)
        and (label := _goal_label(q))
    ):
        return "goal_amount", {"label": label}
    if not found and GOAL_CREATE.search(q):
        label = _goal_label(q)
        if label and not VAGUE_LABEL.match(label):
            return "goal_ask", {"label": label}
    if (
        found
        and AFFORD.search(q)
        and not re.search(r"\b(rent|miete|bill|rechnung|mahnung|reminder)\b", q, re.I)
    ):
        return "afford_amount", {"amount": found[0].value, "label": _purchase_label(q)}
    items, rest = amounts.parse_items(q)
    if (
        items
        and (SPEND_VERB.search(q) or rest)
        and LEFT_WORDS.search(q)
        and not (
            PAST_ONLY.search(q)
            and not re.search(r"\b(want|wanna|will|plan|budget|möchte|will)\b", q, re.I)
        )
    ):
        params: dict = {
            "items": [
                {"label": i.label, "key": i.key, "amount": i.amount} for i in items
            ],
            "month": amounts.parse_month(q, today),
        }
        if rest:
            params["rest"] = "savings"
        return "budget_plan", params
    if PLAN_RX.search(q) and not found:
        m = PLAN_GOAL.search(q)
        if m:
            label = m.group(1).strip()
            key = amounts.topic_key(label)
            return "budget_plan", {
                "items": [],
                "month": "next",
                "goal": {"label": label, "key": key},
            }
        if re.search(r"\b(plan|planner|budget)\b", q, re.I) and re.search(
            r"\b(where|wo|save|sparen|budget planner|planner)\b", q, re.I
        ):
            return "budget_plan", {"items": [], "month": "next"}
    return None


def _goal_label(q: str) -> str:
    m = re.search(
        r"\b(?:for|für|fürs)\s+(?:a |an |my |the |ein |eine |meine[ns]? |einen )?(?!chf\b|fr\b)([A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß'’ -]{2,30}?)(?=\s+(?:by|until|till|bis|zum|in|im|before|is|ist|of|von|costs?|kostet|with|mit|worth|at|chf|fr)\b|\s*[-–:=]|\s*\d|[,.?!]|$)",
        q,
        re.I,
    )
    if m:
        return m.group(1).strip()
    m = re.search(
        r"\b(?:goal|ziel)\s*:?\s+(?:is\s+|ist\s+)?(?:a |an |my |the |ein |eine )?([A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß'’ -]{2,30}?)(?=\s+(?:is|ist|of|von|by|bis|for|für|with|at|chf|fr)\b|\s*[-–:=]|\s*\d|[,.?!]|$)",
        q,
        re.I,
    )
    if m and not SAVE_VERB.match(m.group(1)):
        return m.group(1).strip()
    return ""


AMOUNT_WORDS = re.compile(
    r"(?:chf|sfr\.?|fr\.)\s*\d[\d'’.,]*(?:\.-|-)?|\d[\d'’.,]*\s*(?:\.-|-|francs?|franken|fränkli|stutz|chf|fr\.?)?(?![\w])",
    re.I,
)


def _purchase_label(q: str) -> str:
    q = AMOUNT_WORDS.sub(" ", q or "")
    q = re.sub(r"\s{2,}", " ", q)
    m = re.search(
        r"\b(?:afford|buy|get|purchase|kaufen|leisten|anschaffen)\s+(?:a |an |the |my |ein |eine |einen |mir )*(?:new |neue[ns]? )?([A-Za-zÄÖÜäöüß][\wÄÖÜäöüß -]{2,30}?)(?=\s+(?:for|um|zu|at|bei|that|which)\b|[,.?!]|\s*\d|$)",
        q,
        re.I,
    )
    return m.group(1).strip() if m else ""




@dataclass
class Base:
    start: str
    end: str
    months: int
    income: list[dict] = field(default_factory=list)
    cats: dict[str, dict] = field(default_factory=dict)

    @property
    def income_total(self) -> float:
        return round(sum(i["avg"] for i in self.income), 2)

    @property
    def out_total(self) -> float:
        return round(sum(c["avg"] for c in self.cats.values()), 2)


def _ids(rows: list[dict]) -> list[str]:
    return list(dict.fromkeys(r["id"] for r in rows if r.get("id")))


async def baseline(run: Run) -> Base:
    cached = getattr(run, "_planner_base", None)
    if cached:
        return cached
    months = 3
    start, end = analysis.months_back(run.today, months)
    purchases, _ = await analysis.spending_rows(run.bank, run.ctx, start, end)
    credits = await analysis.fetch_bookings(run.bank, start, end, direction="credit")
    base = Base(start, end, months)
    cid = run.ctx.customer_id
    for r in purchases:
        res = categorize.categorize(r, cid)
        cat = res.category if res else "other"
        if cat in INCOME_CATS:
            continue
        c = base.cats.setdefault(cat, {"rows": []})
        c["rows"].append(r)
    for c in base.cats.values():
        c["avg"] = round(analysis.sum_abs(c["rows"]) / months, 2)
    groups: dict[str, list[dict]] = {}
    for r in credits:
        if r["amount"] <= 0 or run.ctx.is_own_transfer(r):
            continue
        res = categorize.categorize(r, cid)
        if r["type"] != "salary" and not (res and res.category in INCOME_CATS):
            continue
        key = (
            "salary"
            if r["type"] == "salary"
            else (r["counterparty"] or r["text"][:30]).strip().lower()
        )
        groups.setdefault(key, []).append(r)
    for key, rows in groups.items():
        by_month: dict[str, float] = {}
        for r in rows:
            by_month[r["date"][:7]] = by_month.get(r["date"][:7], 0.0) + r["amount"]
        if len(by_month) < 2:
            continue
        avg = round(float(median(by_month.values())), 2)
        if avg < 100:
            continue
        text = " ".join(f"{r['text']} {r['counterparty']}" for r in rows[:1])
        label = (
            "Salary"
            if key == "salary"
            else "Child support"
            if re.search(r"unterhalt|child support|alimente", text, re.I)
            else f"Regular income from {rows[0]['counterparty'] or 'a payer'}"
        )
        base.income.append({"label": label, "avg": avg, "rows": rows})
    base.income.sort(key=lambda i: -i["avg"])
    run._planner_base = base  # type: ignore[attr-defined]
    return base


def _de_income(label: str) -> str:
    return {"Salary": "Lohn", "Child support": "Unterhalt"}.get(
        label, label.replace("Regular income from", "Regelmässiges Einkommen von")
    )




def _slider(value: float, typical: float | None = None) -> tuple[int, int, int]:
    top = max(value, typical or 0.0, 100.0) * 1.6
    step = 5 if top <= 400 else 10 if top <= 3000 else 50
    return 0, int(-(-top // 50) * 50), step


def _cat_label(cat: str, lang: str) -> str:
    base = categorize.category_label(cat)
    if lang != "de":
        return base
    de = {
        "groceries": "Lebensmittel",
        "restaurants_going_out": "Restaurants und Ausgehen",
        "online_shopping": "Online-Einkäufe",
        "transport": "Verkehr",
        "housing_rent": "Miete",
        "utilities_telecom": "Nebenkosten und Telefon",
        "insurance_health": "Krankenkasse",
        "subscriptions_media": "Abos und Medien",
        "travel": "Reisen",
        "health_pharmacy": "Apotheke und Gesundheit",
        "childcare_education": "Kinderbetreuung und Schule",
        "taxes": "Steuern",
        "savings_transfers": "Sparüberträge",
        "loan_interest_amortisation": "Kreditzinsen und Rückzahlung",
        "cash": "Bargeld",
        "fees": "Gebühren",
        "other": "Übrige Ausgaben",
    }
    return de.get(cat, base)


def build_lines(
    run: Run, base: Base, items: list[dict], goal: dict | None
) -> list[dict]:
    lang = run.lang
    lines: list[dict] = []
    covered: set[str] = set()

    def typical_of(cats: list[str]) -> tuple[float | None, list[dict]]:
        rows = [r for c in cats for r in base.cats.get(c, {}).get("rows", [])]
        if not cats or not any(c in base.cats for c in cats):
            return None, []
        return round(sum(base.cats[c]["avg"] for c in cats if c in base.cats), 2), rows

    for it in items:
        key = it.get("key") or ""
        cats = amounts.topic_categories(key) if key else []
        if key and key not in amounts.TOPICS and key not in categorize.CATEGORIES:
            cats = []
        label = (
            amounts.topic_label(key, lang)
            if key in amounts.TOPICS
            else (
                _cat_label(key, lang)
                if key in categorize.CATEGORIES
                else str(it.get("label") or "Other").strip().capitalize()[:40]
            )
        )
        typ, rows = typical_of(cats)
        k = key or re.sub(r"\W+", "_", label.lower())
        existing = next((ln for ln in lines if ln["key"] == k), None)
        if existing:
            existing["value"] = round(existing["value"] + float(it["amount"]), 2)
        else:
            lines.append(
                {
                    "key": k,
                    "label": label,
                    "cats": cats,
                    "kind": "planned",
                    "value": round(float(it["amount"]), 2),
                    "typical": typ,
                    "rows": rows,
                }
            )
        covered.update(cats)
    if goal:
        gk = goal.get("key") or amounts.topic_key(goal.get("label", "")) or ""
        cats = amounts.topic_categories(gk) if gk else []
        typ, rows = typical_of(cats)
        gl = (
            amounts.topic_label(gk, lang)
            if gk in amounts.TOPICS
            else str(goal.get("label") or "Goal").strip().capitalize()[:40]
        )
        val = float(goal["amount"]) if goal.get("amount") is not None else (typ or 0.0)
        lines.insert(
            0,
            {
                "key": "goal",
                "label": gl,
                "cats": cats,
                "kind": "goal",
                "value": round(val, 2),
                "typical": typ,
                "rows": rows,
                "typed": goal.get("amount") is not None,
            },
        )
        covered.update(cats)
    for cat, c in sorted(
        base.cats.items(), key=lambda kv: (kv[0] not in FIXED_CATS, -kv[1]["avg"])
    ):
        if cat in covered or c["avg"] < 1:
            continue
        lines.append(
            {
                "key": cat,
                "label": _cat_label(cat, lang),
                "cats": [cat],
                "rows": c["rows"],
                "kind": "fixed" if cat in FIXED_CATS else "usual",
                "value": c["avg"],
                "typical": c["avg"],
            }
        )
    return lines


def totals(base: Base, lines: list[dict]) -> dict:
    inc = base.income_total
    planned = round(sum(ln["value"] for ln in lines if ln["kind"] == "planned"), 2)
    goal = round(sum(ln["value"] for ln in lines if ln["kind"] == "goal"), 2)
    fixed = round(sum(ln["value"] for ln in lines if ln["kind"] == "fixed"), 2)
    usual = round(sum(ln["value"] for ln in lines if ln["kind"] == "usual"), 2)
    return {
        "income": inc,
        "planned": planned,
        "goal": goal,
        "fixed": fixed,
        "usual": usual,
        "left_fixed": round(inc - planned - goal - fixed, 2),
        "left": round(inc - planned - goal - fixed - usual, 2),
    }


def _planner_node(
    run: Run,
    led: Ledger,
    base: Base,
    lines: list[dict],
    title: str,
    fig_income: list[tuple[str, str, list[str]]],
    goal_label: str | None,
    month: str = "next",
) -> dict:
    ctx = f"{base.start[:7]} {run.t('to', 'bis')} {base.end[:7]}"
    nodes = []
    for ln in lines:
        ids = _ids(ln.get("rows", []))
        typical_fig = None
        if ln.get("typical") is not None:
            typical_fig = led.add_figure(
                run.t(
                    f"Usual per month, {ln['label']} (average of the last three months, {ctx})",
                    f"Üblich pro Monat, {ln['label']} (Durchschnitt der letzten drei Monate, {ctx})",
                ),
                ln["typical"],
                "CHF",
                ids,
            )
        if ln["kind"] in ("planned",) or (ln["kind"] == "goal" and ln.get("typed")):
            fig = led.add_figure(
                run.t(f"Your amount: {ln['label']}", f"Ihr Betrag: {ln['label']}"),
                ln["value"],
                "CHF",
            )
        else:
            fig = typical_fig or led.add_figure(
                run.t(f"{ln['label']} per month", f"{ln['label']} pro Monat"),
                ln["value"],
                "CHF",
            )
        lo, hi, step = _slider(ln["value"], ln.get("typical"))
        nodes.append(
            {
                "key": ln["key"],
                "label": ln["label"],
                "kind": ln["kind"],
                "fig": fig,
                "typical_fig": typical_fig if typical_fig != fig else None,
                "value": ln["value"],
                "min": lo,
                "max": hi,
                "step": step,
                "locked": ln["kind"] == "fixed",
                "booking_ids": ids[:60],
            }
        )
    return {
        "type": "planner",
        "title": title,
        "sources": [
            {"label": lab, "fig": fid, "booking_ids": ids[:60]}
            for lab, fid, ids in fig_income
        ],
        "items": nodes,
        "goal_label": goal_label,
        "month": month,
        "labels": {
            "left": run.t("Left per month", "Übrig pro Monat"),
            "income": run.t("Money in per month", "Einnahmen pro Monat"),
            "usual": run.t("usual", "üblich"),
            "covered": run.t("covered", "gedeckt"),
            "short": run.t("short by", "es fehlen"),
            "fixed": run.t("fixed", "fix"),
            "reset": run.t("Reset", "Zurücksetzen"),
            "save": run.t("Save as my plan", "Als meinen Plan speichern"),
            "pin": run.t("Add to dashboard", "Zum Dashboard"),
            "steps": run.t(
                "Give me a concrete action plan", "Gib mir einen konkreten Aktionsplan"
            ),
            "first": run.t("Where could I save first?", "Wo könnte ich zuerst sparen?"),
            "first_ask": run.t("Where does my money go?", "Wohin geht mein Geld?"),
            "hint": run.t(
                "Move the sliders: the numbers update at once and nothing is saved until you choose.",
                "Verschieben Sie die Regler: die Zahlen ändern sich sofort, gespeichert wird erst auf Ihren Wunsch.",
            ),
        },
    }


def _month_label(run: Run, spec: str) -> tuple[date, str]:
    d = amounts.month_start(spec, run.today)
    return d, payday.month_name(d, run.lang)


async def budget_plan(run: Run, params: dict) -> Ledger:
    q = str(params.get("question") or "")
    items = params.get("items")
    rest = params.get("rest") == "savings"
    goal = params.get("goal") if isinstance(params.get("goal"), dict) else None
    if items is None:
        parsed, rest = amounts.parse_items(q)
        items = [{"label": i.label, "key": i.key, "amount": i.amount} for i in parsed]
    items = [
        i
        for i in items
        if isinstance(i, dict)
        and isinstance(i.get("amount"), (int, float))
        and 0 <= i["amount"] <= 10_000_000
    ][:12]
    spec_month = str(params.get("month") or amounts.parse_month(q, run.today))
    mdate, mname = _month_label(run, spec_month)
    base = await baseline(run)
    if not base.income and not base.cats:
        raise RecipeError("no data")
    lines = build_lines(run, base, items, goal)
    t = totals(base, lines)
    led = run.ledger
    ctx = f"{base.start[:7]} {run.t('to', 'bis')} {base.end[:7]}"

    f_inc = led.add_figure(
        run.t(
            f"Expected money in per month (regular credits, average of the last three months, {ctx})",
            f"Erwartete Einnahmen pro Monat (regelmässige Gutschriften, Durchschnitt der letzten drei Monate, {ctx})",
        ),
        t["income"],
        "CHF",
        [i for inc in base.income for i in _ids(inc["rows"])],
    )
    inc_figs = []
    for inc in base.income:
        lab = inc["label"] if run.lang != "de" else _de_income(inc["label"])
        inc_figs.append(
            (
                lab,
                led.add_figure(
                    run.t(
                        f"{inc['label']}, per month (typical)",
                        f"{lab}, pro Monat (üblich)",
                    ),
                    inc["avg"],
                    "CHF",
                    _ids(inc["rows"]),
                ),
                _ids(inc["rows"]),
            )
        )
    inc_names = run.t(" and ", " und ").join(
        l.lower() if run.lang != "de" else l for l, _, _ in inc_figs
    ) or run.t("no regular income found", "kein regelmässiges Einkommen gefunden")

    planned = [ln for ln in lines if ln["kind"] == "planned"]
    goal_line = next((ln for ln in lines if ln["kind"] == "goal"), None)
    fixed_ids = [i for ln in lines if ln["kind"] == "fixed" for i in _ids(ln["rows"])]
    usual_ids = [i for ln in lines if ln["kind"] == "usual" for i in _ids(ln["rows"])]
    f_fixed = led.add_figure(
        run.t(
            f"Other fixed costs per month (average of the last three months, {ctx})",
            f"Übrige fixe Kosten pro Monat (Durchschnitt der letzten drei Monate, {ctx})",
        ),
        t["fixed"],
        "CHF",
        fixed_ids,
    )
    f_usual = led.add_figure(
        run.t(
            f"Usual other spending per month (average of the last three months, {ctx})",
            f"Übliche übrige Ausgaben pro Monat (Durchschnitt der letzten drei Monate, {ctx})",
        ),
        t["usual"],
        "CHF",
        usual_ids,
    )

    def left_phrase(v: float, tag: str) -> tuple[str, str]:
        if v >= 0:
            f = led.add_figure(
                run.t(f"Left per month ({tag})", f"Übrig pro Monat ({tag})"), v, "CHF"
            )
            return run.t(f"{ph(f)} would be left", f"blieben {ph(f)} übrig"), f
        f = led.add_figure(
            run.t(f"Short per month ({tag})", f"Es fehlen pro Monat ({tag})"),
            abs(v),
            "CHF",
        )
        return run.t(f"you would be {ph(f)} short", f"es fehlten {ph(f)}"), f

    if goal_line is not None:
        a_total = round(t["planned"] + t["fixed"] + t["usual"], 2)
        f_a = led.add_figure(
            run.t(
                f"Usual spending without {goal_line['label']} per month",
                f"Übliche Ausgaben ohne {goal_line['label']} pro Monat",
            ),
            a_total,
            "CHF",
            fixed_ids + usual_ids,
        )
        free = round(t["income"] - a_total, 2)
        f_g = led.add_figure(
            run.t(f"{goal_line['label']} per month", f"{goal_line['label']} pro Monat"),
            goal_line["value"],
            "CHF",
            [] if goal_line.get("typed") else _ids(goal_line["rows"]),
        )
        gl = goal_line["label"].lower() if run.lang != "de" else goal_line["label"]
        if goal_line["value"] <= 0:
            summary = run.t(
                f"I found no usual {gl} amount in your bookings. Enter the monthly amount in the panel and the plan shows where it could come from.",
                f"Ich habe keinen üblichen Betrag für {gl} in Ihren Buchungen gefunden. Geben Sie den Monatsbetrag im Panel ein, dann zeigt der Plan, woher er kommen könnte.",
            )
        else:
            gap = t["left"]
            all_ids = [i for inc in base.income for i in _ids(inc["rows"])] + fixed_ids + usual_ids
            if gap >= 0:
                f_l = led.add_figure(
                    run.t(
                        f"Left per month after {goal_line['label']} and usual costs",
                        f"Übrig pro Monat nach {goal_line['label']} und üblichen Kosten",
                    ),
                    gap,
                    "CHF",
                    all_ids,
                )
                tail = run.t(
                    f"you would still have {ph(f_l)} left a month including the {gl}",
                    f"es blieben Ihnen auch mit {gl} noch {ph(f_l)} pro Monat",
                )
            else:
                f_s = led.add_figure(
                    run.t(
                        f"Short per month including {goal_line['label']}",
                        f"Es fehlen pro Monat inklusive {goal_line['label']}",
                    ),
                    abs(gap),
                    "CHF",
                    all_ids,
                )
                tail = run.t(
                    f"you are short by {ph(f_s)} a month including the {gl}",
                    f"es fehlen Ihnen inklusive {gl} {ph(f_s)} pro Monat",
                )
            summary = run.t(
                f"{gl.capitalize()} costs about {ph(f_g)} a month. With your income of {ph(f_inc)} and your usual costs, {tail}; move the sliders to see where you could save.",
                f"{gl.capitalize()} kostet etwa {ph(f_g)} pro Monat. Bei Ihren Einnahmen von {ph(f_inc)} und Ihren üblichen Kosten gilt: {tail}; verschieben Sie die Regler, um zu sehen, wo Sie sparen könnten.",
            )
        title = run.t("Plan per month", "Plan pro Monat")
    else:
        item_figs = [
            (
                ln,
                led.add_figure(
                    run.t(f"Your amount: {ln['label']}", f"Ihr Betrag: {ln['label']}"),
                    ln["value"],
                    "CHF",
                ),
            )
            for ln in planned
        ]
        parts = [
            run.t(f"{ph(f)} for {ln['label'].lower()}", f"{ph(f)} für {ln['label']}")
            for ln, f in item_figs
        ]
        joined = run.t(" and ", " und ").join(
            [", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts
        )
        p1, _ = left_phrase(t["left_fixed"], "after fixed costs")
        if rest and t["left_fixed"] >= 0:
            p1 = run.t(
                f"{ph(led.add_figure('Left for savings per month', t['left_fixed'], 'CHF'))} would go to savings",
                f"{ph(led.add_figure('Left for savings per month', t['left_fixed'], 'CHF'))} gingen ins Sparen",
            )
        p2, _ = left_phrase(t["left"], "after usual other spending")
        lead = run.t(
            f"For {mname} you can expect about {ph(f_inc)} ({inc_names}). ",
            f"Für {mname} können Sie mit etwa {ph(f_inc)} rechnen ({inc_names}). ",
        )
        if joined:
            body = run.t(
                f"After {joined} and {ph(f_fixed)} of other fixed costs, {p1}; with your usual other spending of {ph(f_usual)}, {p2}.",
                f"Nach {joined} und {ph(f_fixed)} übrigen fixen Kosten {p1}; mit Ihren üblichen übrigen Ausgaben von {ph(f_usual)} {p2}.",
            )
        else:
            body = run.t(
                f"After {ph(f_fixed)} of fixed costs and {ph(f_usual)} of usual spending, {p2}.",
                f"Nach {ph(f_fixed)} fixen Kosten und {ph(f_usual)} üblichen Ausgaben {p2}.",
            )
        summary = lead + body
        title = run.t(f"Plan for {mname}", f"Plan für {mname}")
    led.fixed_text = True

    points = [
        {
            "label": run.t("Expected money in", "Erwartete Einnahmen"),
            "fig": f_inc,
            "booking_ids": [i for inc in base.income for i in _ids(inc["rows"])],
        }
    ]
    for ln in planned:
        points.append(
            {
                "label": ln["label"],
                "fig": led.add_figure(
                    run.t(f"Your amount: {ln['label']}", f"Ihr Betrag: {ln['label']}"),
                    ln["value"],
                    "CHF",
                ),
            }
        )
    if goal_line is not None and goal_line["value"] > 0:
        points.append(
            {
                "label": goal_line["label"],
                "fig": led.add_figure(
                    run.t(
                        f"{goal_line['label']} per month",
                        f"{goal_line['label']} pro Monat",
                    ),
                    goal_line["value"],
                    "CHF",
                    [] if goal_line.get("typed") else _ids(goal_line["rows"]),
                ),
            }
        )
    points.append(
        {
            "label": run.t("Other fixed costs", "Übrige fixe Kosten"),
            "fig": f_fixed,
            "booking_ids": fixed_ids,
        }
    )
    points.append(
        {
            "label": run.t("Usual other spending", "Übliche übrige Ausgaben"),
            "fig": f_usual,
            "booking_ids": usual_ids,
        }
    )
    kids = []
    if goal_line is None:
        left_fig = led.add_figure(
            run.t(
                "Left per month (after fixed costs and usual other spending)",
                "Übrig pro Monat (nach fixen Kosten und üblichen übrigen Ausgaben)",
            )
            if t["left"] >= 0
            else run.t(
                "Short per month (after fixed costs and usual other spending)",
                "Es fehlen pro Monat (nach fixen Kosten und üblichen übrigen Ausgaben)",
            ),
            abs(t["left"]),
            "CHF",
        )
        points.append(
            {
                "label": run.t("Left", "Übrig")
                if t["left"] >= 0
                else run.t("Short", "Es fehlen"),
                "fig": left_fig,
            }
        )
        kids.append(
            uispec.kpi(
                run.t(f"Left in {mname}", f"Übrig im {mname}")
                if t["left"] >= 0
                else run.t(f"Short in {mname}", f"Es fehlen im {mname}"),
                left_fig,
            )
        )
    kids.insert(0, uispec.chart("bar", title, points))
    kids.append(
        _planner_node(
            run,
            led,
            base,
            lines,
            title,
            inc_figs,
            goal_line["label"] if goal_line else None,
            spec_month,
        )
    )
    kids.append(
        uispec.callout(
            "info",
            run.t(
                "Income, fixed costs and usual spending are averages of your last three full months, not a forecast. Tap a number to see its bookings.",
                "Einnahmen, fixe Kosten und übliche Ausgaben sind Durchschnitte Ihrer letzten drei vollen Monate, keine Prognose. Tippen Sie auf eine Zahl, um die Buchungen zu sehen.",
            ),
        )
    )
    rows = [r for ln in lines for r in ln.get("rows", [])] + [
        r for inc in base.income for r in inc["rows"]
    ]
    stored = {
        "items": [
            {"label": i.get("label"), "key": i.get("key"), "amount": i["amount"]}
            for i in items
        ],
        "month": spec_month,
        **({"rest": "savings"} if rest else {}),
        **({"goal": goal} if goal else {}),
    }
    return run.finish("budget_plan", stored, summary, uispec.stack(*kids), rows)




def _goal_effect(
    run: Run, st, amount: float, free: float, label: str, rows: list[dict]
) -> str:
    from . import story

    goals = story._active_goals(run.ctx.customer_id, run.today)
    if not goals:
        return ""
    led = run.ledger
    what = run.t(f"the {label}", label) if label else run.t("it", "das")
    parts = []
    for g in goals[:2]:
        name = str(g.get("name") or "your goal")[:40]
        by = f"{payday.MONTH_NAMES[g['by_date'].month]} {g['by_date'].year}"
        f_t = led.add_figure(
            run.t(f"Your goal {name}, by {by}", f"Ihr Ziel {name}, bis {by}"),
            g["target"],
            "CHF",
            source_api="your goal",
        )
        f_m = led.add_figure(
            run.t(f"Your goal {name}: per month", f"Ihr Ziel {name}: pro Monat"),
            g["monthly"],
            "CHF",
            source_api="your goal",
        )
        rows.append(
            {
                "cells": [
                    run.t(
                        f"{name} (your goal), per month",
                        f"{name} (Ihr Ziel), pro Monat",
                    ),
                    {"fig": f_m},
                ],
                "booking_ids": [],
            }
        )
        parts.append((name, by, f_t, f_m, g["monthly"]))
    monthly = round(sum(p[4] for p in parts), 2)
    name, by, f_t, f_m, _ = parts[0]
    saving = run.t(
        f"You're also saving {ph(f_t)} for {name} by {by} ({ph(f_m)} a month)",
        f"Sie sparen auch {ph(f_t)} für {name} bis {by} ({ph(f_m)} pro Monat)",
    )
    if len(parts) > 1:
        saving += run.t(f" and for {parts[1][0]}", f" und für {parts[1][0]}")
    rem = round(free - amount, 2)
    if rem >= monthly:
        f_y = led.add_figure(
            run.t(
                "Left until payday after the purchase and the goal",
                "Bis zum Zahltag übrig nach Kauf und Ziel",
            ),
            round(rem - monthly, 2),
            "CHF",
            source_api="balance-preview",
        )
        return saving + run.t(
            f"; after {what} and this month's {ph(f_m)} for it, {ph(f_y)} would be left until payday.",
            f"; nach {what} und den {ph(f_m)} für dieses Ziel blieben bis zum Zahltag {ph(f_y)}.",
        )
    if rem > 0:
        f_y = led.add_figure(
            run.t(
                "Left for the goal until payday after the purchase",
                "Fürs Ziel bis zum Zahltag übrig nach dem Kauf",
            ),
            rem,
            "CHF",
            source_api="balance-preview",
        )
        return saving + run.t(
            f"; buying {what} would leave {ph(f_y)} for that goal before payday.",
            f"; nach {what} blieben vor dem Zahltag {ph(f_y)} für dieses Ziel.",
        )
    after = round(st.end + st.salary - amount - monthly, 2)
    if st.salary_rows and after > 0:
        f_y = led.add_figure(
            run.t(
                "Left after the salary, the purchase and this month's goal saving",
                "Übrig nach Lohn, Kauf und der Ziel-Rate dieses Monats",
            ),
            after,
            "CHF",
            [r["id"] for r in st.salary_rows],
            source_api="balance-preview",
        )
        return saving + run.t(
            f"; buying {what} would leave nothing for it before payday, and after your salary, {what} and {ph(f_m)} for the goal, {ph(f_y)} would remain.",
            f"; mit {what} bliebe vor dem Zahltag nichts dafür, und nach Lohn, {what} und {ph(f_m)} fürs Ziel blieben {ph(f_y)}.",
        )
    return saving + run.t(
        f"; buying {what} would leave nothing for it before payday.",
        f"; mit {what} bliebe vor dem Zahltag nichts dafür.",
    )


async def afford_amount(run: Run, params: dict) -> Ledger:
    q = str(params.get("question") or "")
    amount = params.get("amount")
    if not isinstance(amount, (int, float)):
        found = amounts.find_amounts(q)
        if not found:
            raise RecipeError("no amount")
        amount = found[0].value
    amount = round(float(amount), 2)
    label = str(params.get("label") or "").strip()[:40]
    st = await payday.state(run.bank, run.ctx, run.today)
    if not st:
        raise RecipeError("no account")
    led = run.ledger
    d_en, d_de = payday.day_label(st.until), payday.day_label(st.until, "de")
    name = st.main.get("name")
    free = max(round(min(st.low, st.end), 2), 0.0)
    f_free = led.add_figure(
        run.t(
            f"Free until payday ({st.until.isoformat()}): balance minus scheduled payments",
            f"Frei bis zum Zahltag ({st.until.isoformat()}): Guthaben minus geplante Zahlungen",
        ),
        free,
        "CHF",
        source_api="balance-preview",
    )
    f_amt = led.add_figure(
        run.t(
            f"Your amount{': ' + label if label else ''}",
            f"Ihr Betrag{': ' + label if label else ''}",
        ),
        amount,
        "CHF",
    )
    what = run.t(f"the {label}", label) if label else run.t("this", "das")
    ok = amount <= free
    kids = []
    if ok:
        f_rem = led.add_figure(
            run.t(
                "Left until payday after the purchase",
                "Bis zum Zahltag übrig nach dem Kauf",
            ),
            round(free - amount, 2),
            "CHF",
            source_api="balance-preview",
        )
        summary = run.t(
            f"Yes: after your scheduled payments {ph(f_free)} is free until payday on {d_en}, so after {ph(f_amt)} for {what} {ph(f_rem)} would remain.",
            f"Ja: nach Ihren geplanten Zahlungen sind bis zum Zahltag am {d_de} {ph(f_free)} frei, nach {ph(f_amt)} für {what} blieben also {ph(f_rem)}.",
        )
        last_label = run.t("Remaining until payday", "Übrig bis zum Zahltag")
        last = f_rem
    else:
        f_short = led.add_figure(
            run.t(
                "Short until payday after the purchase",
                "Bis zum Zahltag zu wenig nach dem Kauf",
            ),
            round(amount - free, 2),
            "CHF",
            source_api="balance-preview",
        )
        after = None
        if st.salary_rows:
            after = led.add_figure(
                run.t(
                    "Left after the purchase once the salary has arrived",
                    "Übrig nach dem Kauf, sobald der Lohn eingegangen ist",
                ),
                round(st.end + st.salary - amount, 2),
                "CHF",
                [r["id"] for r in st.salary_rows],
                source_api="balance-preview",
            )
        summary = run.t(
            f"Not before payday: only {ph(f_free)} is free until {d_en}, so {ph(f_amt)} for {what} would leave you {ph(f_short)} short."
            + (
                f" After your salary arrives, {ph(after)} would remain."
                if after
                else ""
            ),
            f"Nicht vor dem Zahltag: bis zum {d_de} sind nur {ph(f_free)} frei, {ph(f_amt)} für {what} liessen {ph(f_short)} fehlen."
            + (f" Nach dem Lohneingang blieben {ph(after)}." if after else ""),
        )
        last_label = run.t("Short until payday", "Bis zum Zahltag zu wenig")
        last = f_short
    led.fixed_text = True
    rows = [
        {
            "cells": [
                run.t(f"Free until payday ({d_en})", f"Frei bis zum Zahltag ({d_de})"),
                {"fig": f_free},
            ],
            "booking_ids": [],
        },
        {
            "cells": [run.t("Your amount", "Ihr Betrag"), {"fig": f_amt}],
            "booking_ids": [],
        },
        {"cells": [last_label, {"fig": last}], "booking_ids": []},
    ]
    if re.search(r"\b(should|shall|sollen|sollte|sollten)\b", q, re.I):
        summary = re.sub(
            r"^(Yes|Ja|Not before payday|Nicht vor dem Zahltag):\s*", "", summary
        )
        summary = summary[:1].upper() + summary[1:]
    goal_note = _goal_effect(run, st, amount, free, label, rows) or _goals_note(run).strip()
    if goal_note:
        summary += " " + goal_note
    kids = [
        uispec.kpi(last_label, last),
        uispec.table([run.t("Until payday", "Bis zum Zahltag"), "CHF"], rows),
        uispec.callout(
            "info",
            run.t(
                f"Only your {name} is counted, with the payments scheduled until payday.",
                f"Gezählt wird nur Ihr {name} mit den bis zum Zahltag geplanten Zahlungen.",
            ),
        ),
    ]
    return run.finish(
        "afford_amount",
        {"amount": amount, "label": label},
        summary,
        uispec.stack(*kids),
        [],
        count=0,
    )


def _goals_note(run: Run) -> str:
    led, parts = run.ledger, []
    for g in stored_goals(run.ctx.customer_id)[:2] if run.ctx.customer_id else []:
        try:
            target = round(float(g.get("target")), 2)
        except (TypeError, ValueError):
            continue
        name = str(g.get("name") or run.t("a goal", "ein Ziel"))[:40]
        f_t = led.add_figure(run.t(f"Goal {name}: target", f"Ziel {name}: Betrag"), target, "CHF")
        acc = next((a for a in run.ctx.accounts if g.get("account_id") and a.get("account_id") == g.get("account_id")), None)
        if acc:
            bal = float(acc.get("current_balance_chf", acc.get("current_balance", 0)) or 0)
            f_s = led.add_figure(run.t(f"Goal {name}: saved", f"Ziel {name}: gespart"), bal, "CHF", source_api="accounts")
            parts.append(run.t(f"{name} ({ph(f_s)} of {ph(f_t)})", f"{name} ({ph(f_s)} von {ph(f_t)})"))
        elif g.get("monthly"):
            f_m = led.add_figure(run.t(f"Goal {name}: per month", f"Ziel {name}: pro Monat"), round(float(g["monthly"]), 2), "CHF")
            parts.append(run.t(f"{name} ({ph(f_t)}, {ph(f_m)} a month)", f"{name} ({ph(f_t)}, {ph(f_m)} pro Monat)"))
        else:
            parts.append(f"{name} ({ph(f_t)})")
    if not parts:
        return ""
    return run.t(
        " You are also saving for " + " and ".join(parts) + ".",
        " Sie sparen ausserdem für " + " und ".join(parts) + ".",
    )


async def purchase_check(run: Run, params: dict) -> Ledger:
    label = str(params.get("label") or "").strip()[:40]
    st = await payday.state(run.bank, run.ctx, run.today)
    if not st:
        raise RecipeError("no account")
    led = run.ledger
    d_en, d_de = payday.day_label(st.until), payday.day_label(st.until, "de")
    free = max(round(min(st.low, st.end), 2), 0.0)
    f_free = led.add_figure(
        run.t(
            f"Free until payday ({st.until.isoformat()}): balance minus scheduled payments",
            f"Frei bis zum Zahltag ({st.until.isoformat()}): Guthaben minus geplante Zahlungen",
        ),
        free, "CHF", source_api="balance-preview",
    )
    f_bills = led.add_figure(
        run.t(f"Scheduled payments until payday ({st.until.isoformat()})", f"Geplante Zahlungen bis zum Zahltag ({st.until.isoformat()})"),
        st.paid, "CHF", source_api="balance-preview",
    )
    f_n = led.add_figure(run.t("Number of scheduled payments until payday", "Anzahl geplanter Zahlungen bis zum Zahltag"), float(len(st.points)), "count", source_api="balance-preview")
    what = label or run.t("it", "es")
    summary = run.t(
        f"Until payday on {d_en}, {ph(f_n)} scheduled payments take {ph(f_bills)} and {ph(f_free)} stays free.",
        f"Bis zum Zahltag am {d_de} gehen {ph(f_n)} geplante Zahlungen mit {ph(f_bills)} ab, frei bleiben {ph(f_free)}.",
    ) + _goals_note(run) + run.t(f" What would {'the ' + what if label else what} cost?", f" Was würde {what} kosten?")
    led.follow_up = {
        "id": f"price:{label or 'item'}"[:80],
        "text": run.t("About how much?", "Ungefähr wie viel?"),
        "chips": [
            {"label": f"CHF {a}", "ask": run.t(f"Can I afford {what} for CHF {a}?", f"Kann ich mir {what} für CHF {a} leisten?")}
            for a in (200, 500, 1000)
        ],
    }
    led.fixed_text = True
    rows = [
        {"cells": [run.t(f"Scheduled payments until {d_en}", f"Geplante Zahlungen bis {d_de}"), {"fig": f_bills}], "booking_ids": []},
        {"cells": [run.t(f"Free until payday ({d_en})", f"Frei bis zum Zahltag ({d_de})"), {"fig": f_free}], "booking_ids": []},
    ]
    return run.finish(
        "purchase_check",
        {"label": label},
        summary,
        uispec.stack(uispec.kpi(run.t("Free until payday", "Frei bis zum Zahltag"), f_free), uispec.table([run.t("Until payday", "Bis zum Zahltag"), "CHF"], rows)),
        [],
        count=0,
    )


async def goal_amount(run: Run, params: dict) -> Ledger:
    label = str(params.get("label") or "").strip()[:40]
    if not label:
        raise RecipeError("no goal name")
    name = label[:1].upper() + label[1:]
    run.ledger.follow_up = {
        "id": f"goalamount:{label}"[:80],
        "text": run.t("How much?", "Wie viel?"),
        "chips": [
            {"label": f"CHF {a}", "ask": run.t(f"Save CHF {a} for {label}", f"CHF {a} für {label} sparen"), "intent": "goal_date"}
            for a in (100, 200, 300)
        ]
        + [{"label": run.t("Other amount", "Anderer Betrag"), "prefill": run.t(f"Save CHF  for {label}", f"CHF  für {label} sparen")}],
    }
    run.ledger.fixed_text = True
    return run.finish(
        "goal_amount",
        {"label": label},
        run.t(f"{name}: how much would you like to save for it?", f"{name}: wie viel möchten Sie dafür sparen?"),
        uispec.stack(),
        [],
        count=0,
    )



EMERGENCY = re.compile(
    r"emergency|notgroschen|reserve|rainy|rücklage|unvorhergesehen", re.I
)


def matching_account(accounts: list[dict], label: str) -> dict | None:
    if not label or not EMERGENCY.search(label):
        return None
    for a in accounts:
        hay = f"{a.get('name', '')} {a.get('purpose', '')} {a.get('savings_goal', '')}"
        if (
            a.get("type") == "savings"
            and EMERGENCY.search(hay)
            and "nicht antasten" not in hay.lower()
        ):
            return a
    return None


async def savings_goal(run: Run, params: dict) -> Ledger:
    q = str(params.get("question") or "")
    target = params.get("target")
    monthly = params.get("monthly")
    by = params.get("by")
    if target is None and monthly is None:
        found = amounts.find_amounts(q)
        dl = amounts.parse_deadline(q, run.today)
        if found and dl:
            target, by = found[0].value, dl.isoformat()
        elif found:
            monthly = found[0].value
        else:
            raise RecipeError("no amount")
    label = str(params.get("label") or "").strip()[:40]
    base = await baseline(run)
    led = run.ledger
    ctx = f"{base.start[:7]} {run.t('to', 'bis')} {base.end[:7]}"
    f_in = led.add_figure(
        run.t(
            f"Expected money in per month ({ctx})",
            f"Erwartete Einnahmen pro Monat ({ctx})",
        ),
        base.income_total,
        "CHF",
        [i for inc in base.income for i in _ids(inc["rows"])],
    )
    out_rows = [r for c in base.cats.values() for r in c["rows"]]
    f_out = led.add_figure(
        run.t(f"Spending per month ({ctx})", f"Ausgaben pro Monat ({ctx})"),
        base.out_total,
        "CHF",
        _ids(out_rows),
    )
    left = round(base.income_total - base.out_total, 2)
    rows_all = out_rows + [r for inc in base.income for r in inc["rows"]]
    if left >= 0:
        f_left = led.add_figure(
            run.t(
                f"Usually left per month ({ctx})",
                f"Üblicherweise übrig pro Monat ({ctx})",
            ),
            left,
            "CHF",
            _ids(rows_all),
        )
    else:
        f_left = led.add_figure(
            run.t(
                f"Spending above money in per month ({ctx})",
                f"Ausgaben über den Einnahmen pro Monat ({ctx})",
            ),
            abs(left),
            "CHF",
            _ids(rows_all),
        )

    if monthly is not None:
        monthly = round(float(monthly), 2)
        f_m = led.add_figure(
            run.t("Your monthly saving amount", "Ihr monatlicher Sparbetrag"),
            monthly,
            "CHF",
        )
        if left >= monthly:
            fit = run.t(
                f"Yes: usually {ph(f_left)} is left each month, which covers it.",
                f"Ja: üblicherweise bleiben {ph(f_left)} pro Monat übrig, das reicht.",
            )
        elif left > 0:
            fit = run.t(
                f"Not fully: usually only {ph(f_left)} is left each month.",
                f"Nicht ganz: üblicherweise bleiben nur {ph(f_left)} pro Monat übrig.",
            )
        else:
            fit = run.t(
                f"Not yet: over the last three months you spent {ph(f_left)} a month more than came in.",
                f"Noch nicht: in den letzten drei Monaten haben Sie pro Monat {ph(f_left)} mehr ausgegeben als eingegangen ist.",
            )
        summary = run.t(
            f"Saving {ph(f_m)} a month: {fit}", f"{ph(f_m)} pro Monat sparen: {fit}"
        )
        led.fixed_text = True
        rows = [
            {
                "cells": [
                    run.t("Money in per month", "Einnahmen pro Monat"),
                    {"fig": f_in},
                ],
                "booking_ids": [],
            },
            {
                "cells": [
                    run.t("Spending per month", "Ausgaben pro Monat"),
                    {"fig": f_out},
                ],
                "booking_ids": [],
            },
            {
                "cells": [
                    run.t(
                        "Left per month" if left >= 0 else "Over per month",
                        "Übrig pro Monat" if left >= 0 else "Zu viel pro Monat",
                    ),
                    {"fig": f_left},
                ],
                "booking_ids": [],
            },
            {
                "cells": [run.t("Your saving amount", "Ihr Sparbetrag"), {"fig": f_m}],
                "booking_ids": [],
            },
        ]
        spec = uispec.stack(
            uispec.kpi(
                run.t("Left per month", "Übrig pro Monat")
                if left >= 0
                else run.t("Over per month", "Zu viel pro Monat"),
                f_left,
            ),
            uispec.table([run.t("Per month", "Pro Monat"), "CHF"], rows),
        )
        return run.finish(
            "savings_goal",
            {"monthly": monthly, "label": label},
            summary,
            spec,
            rows_all,
        )

    target = round(float(target), 2)
    name = (
        (label[:1].upper() + label[1:]) if label else run.t("Savings goal", "Sparziel")
    )
    acct = matching_account(run.ctx.accounts, label)
    bal = (
        float(acct.get("current_balance_chf", acct.get("current_balance", 0)) or 0)
        if acct
        else 0.0
    )
    f_t = led.add_figure(
        run.t(
            f"Your goal{': ' + label if label else ''}",
            f"Ihr Ziel{': ' + label if label else ''}",
        ),
        target,
        "CHF",
    )
    f_b = None
    if acct and bal > 0:
        f_b = led.add_figure(
            run.t(f"Already on {acct['name']}", f"Schon auf {acct['name']}"),
            bal,
            "CHF",
            source_api="accounts",
        )
    missing_date = not by
    if missing_date:
        d12 = amounts.add_months(run.today.replace(day=1), 12)
        d = amounts.end_of_month(d12.year, d12.month)
    else:
        d = date.fromisoformat(str(by))
    n = amounts.months_until(d, run.today)
    per = round(target / n, 2)
    by_en, by_de = (
        f"{payday.MONTH_NAMES[d.month]} {d.year}",
        f"{payday.MONTH_NAMES_DE[d.month]} {d.year}",
    )
    f_n = led.add_figure(
        run.t(f"Months until {by_en}", f"Monate bis {by_de}"), float(n), "count"
    )
    f_p = led.add_figure(
        run.t(
            f"Needed per month to reach {target:.0f} by {by_en}",
            f"Nötig pro Monat, um {target:.0f} bis {by_de} zu erreichen",
        ),
        per,
        "CHF",
    )
    f_p2 = None
    if f_b and bal < target:
        f_p2 = led.add_figure(
            run.t(
                "Needed per month with what is already saved",
                "Nötig pro Monat mit dem bereits Gesparten",
            ),
            round((target - bal) / n, 2),
            "CHF",
        )
    goal_payload: dict = {"name": name, "target": target, "by": d.isoformat()}
    if acct:
        goal_payload["account_id"] = acct["account_id"]
    cuts = []
    for cat in CUT_CATS:
        c = base.cats.get(cat)
        if not c or c["avg"] < 40:
            continue
        lbl = _cat_label(cat, run.lang)
        cuts.append(
            {
                "key": cat,
                "label": lbl,
                "usual": c["avg"],
                "fig": led.add_figure(
                    run.t(
                        f"Usual {lbl} per month ({ctx})",
                        f"Üblich {lbl} pro Monat ({ctx})",
                    ),
                    c["avg"],
                    "CHF",
                    _ids(c["rows"]),
                ),
            }
        )
    cuts.sort(key=lambda x: -x["usual"])
    node = {
        "type": "goal",
        "name": name,
        "target": target,
        "fig_target": f_t,
        "saved": bal if f_b else 0.0,
        "fig_value": f_b,
        "by": d.isoformat(),
        "date_missing": missing_date,
        "months": n,
        "fig": f_p2 or f_p,
        "left": left,
        "sources": [{"label": "left", "fig": f_left}, {"label": "months", "fig": f_n}, {"label": "per_month", "fig": f_p}],
        "items": cuts[:3],
        "max_cut": MAX_CUT,
        "account": (acct or {}).get("name") or "",
        "save": goal_payload,
    }
    if missing_date:
        summary = run.t(
            f"{name}: {ph(f_t)}. By when would you like to have it?",
            f"{name}: {ph(f_t)}. Bis wann möchten Sie es haben?",
        )
        led.follow_up = {
            "id": f"goaldate:{label or 'goal'}:{int(target)}"[:80],
            "text": run.t("By when?", "Bis wann?"),
            "chips": [
                {
                    "label": run.t(t_en, t_de),
                    "ask": run.t(
                        f"Save CHF {target:.0f} for {name} {a_en}",
                        f"CHF {target:.0f} für {name} sparen {a_de}",
                    ),
                    "intent": "goal_date",
                }
                for t_en, t_de, a_en, a_de in (
                    ("In 3 months", "In 3 Monaten", "in 3 months", "in 3 Monaten"),
                    ("In 6 months", "In 6 Monaten", "in 6 months", "in 6 Monaten"),
                    ("In a year", "In einem Jahr", "in 12 months", "in 12 Monaten"),
                )
            ],
        }
    else:
        summary = run.t(
            f"{name}: {ph(f_t)} by {by_en} means {ph(f_p2 or f_p)} a month.",
            f"{name}: {ph(f_t)} bis {by_de} heisst {ph(f_p2 or f_p)} pro Monat.",
        )
    led.fixed_text = True
    return run.finish(
        "savings_goal",
        {"target": target, "by": d.isoformat(), "label": label}
        if not missing_date
        else {"target": target, "label": label},
        summary,
        uispec.stack(node),
        rows_all,
    )


CUT_CATS = (
    "groceries",
    "restaurants_going_out",
    "online_shopping",
    "subscriptions_media",
    "travel",
)
MAX_CUT = 0.25


async def goal_tracker(run: Run, params: dict) -> Ledger:
    name = _clean_name(params.get("name")) or run.t("Savings goal", "Sparziel")
    target = _num(params.get("target"), 1) or 1.0
    led = run.ledger
    acct = next(
        (
            a
            for a in run.ctx.accounts
            if params.get("account_id")
            and a.get("account_id") == params.get("account_id")
        ),
        None,
    )
    saved = (
        float(acct.get("current_balance_chf", acct.get("current_balance", 0)) or 0)
        if acct
        else 0.0
    )
    saved = max(0.0, min(saved, target))
    f_s = led.add_figure(
        run.t(f"Saved for {name}", f"Gespart für {name}")
        + (f": {acct.get('name')}" if acct else ""),
        round(saved, 2),
        "CHF",
        source_api="accounts" if acct else None,
    )
    f_r = led.add_figure(
        run.t(f"Still to save for {name}", f"Noch zu sparen für {name}"),
        round(target - saved, 2),
        "CHF",
    )
    f_t = led.add_figure(run.t(f"Goal {name}", f"Ziel {name}"), round(target, 2), "CHF")
    by = str(params.get("by") or "")[:10]
    when = ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", by):
        d = date.fromisoformat(by)
        when = run.t(
            f" by {payday.MONTH_NAMES[d.month]} {d.year}",
            f" bis {payday.MONTH_NAMES_DE[d.month]} {d.year}",
        )
    summary = run.t(
        f"{name}: {ph(f_s)} of {ph(f_t)}{when}.",
        f"{name}: {ph(f_s)} von {ph(f_t)}{when}.",
    )
    led.fixed_text = True
    return run.finish(
        "goal_tracker",
        {
            k: params.get(k)
            for k in ("name", "target", "by", "account_id")
            if params.get(k) is not None
        },
        summary,
        uispec.stack(
            uispec.chart(
                "donut",
                run.t(f"Goal: {name}", f"Ziel: {name}"),
                [
                    {"label": run.t("Saved", "Gespart"), "fig": f_s},
                    {"label": run.t("Still to save", "Noch zu sparen"), "fig": f_r},
                ],
            )
        ),
        [],
    )


def goal_params(goal: dict) -> dict:
    out: dict = {
        "name": _clean_name(goal.get("name")) or "Savings goal",
        "target": _num(goal.get("target"), 1) or 1.0,
    }
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(goal.get("by") or "")[:10]):
        out["by"] = str(goal["by"])[:10]
    if goal.get("account_id"):
        out["account_id"] = _clean_name(goal["account_id"], 40)
    return out




def _num(v, lo=0.0, hi=10_000_000.0) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 2) if lo <= f <= hi else None


async def plan_steps(run: Run, plan: dict) -> Ledger:
    base = await baseline(run)
    led = run.ledger
    sent = [ln for ln in (plan.get("lines") or []) if isinstance(ln, dict)][:30]
    if not sent:
        raise RecipeError("no plan")
    usual = {k: c for k, c in base.cats.items()}
    table_rows: list[dict] = []
    rows: list[dict] = []
    spend = 0.0
    goal_line = None
    for ln in sent:
        v = _num(ln.get("amount"))
        key = str(ln.get("key") or "")[:40]
        label = re.sub(r"[^\w .&'/-]", "", str(ln.get("label") or key))[:40] or key
        if v is None:
            continue
        spend += v
        cats = amounts.topic_categories(key) if key in amounts.TOPICS else [key]
        if key == "goal":
            goal_line = (label, v)
            cats = amounts.topic_categories(amounts.topic_key(label) or "")
        typ_rows = [r for c in cats for r in usual.get(c, {}).get("rows", [])]
        typ = round(sum(usual[c]["avg"] for c in cats if c in usual), 2) if typ_rows else None
        if ln.get("kind") == "fixed" or typ is None or abs(v - typ) < 0.5:
            continue
        f_new = led.add_figure(run.t(f"Your plan: {label}", f"Ihr Plan: {label}"), v, "CHF")
        f_old = led.add_figure(run.t(f"Usual per month, {label} (average of the last three months)", f"Üblich pro Monat, {label} (Durchschnitt der letzten drei Monate)"), typ, "CHF", _ids(typ_rows))
        table_rows.append({"cells": [str(len(table_rows) + 1), label, {"fig": f_new}, {"fig": f_old}], "booking_ids": _ids(typ_rows)[:60]})
        rows.extend(typ_rows)
    income = base.income_total
    left = round(income - spend, 2)
    f_inc = led.add_figure(run.t("Expected money in per month", "Erwartete Einnahmen pro Monat"), income, "CHF", [i for inc in base.income for i in _ids(inc["rows"])])
    n = len(table_rows)
    if left >= 0:
        f_l = led.add_figure(run.t("Left per month with your plan", "Übrig pro Monat mit Ihrem Plan"), left, "CHF")
        last = run.t("Left per month", "Übrig pro Monat")
        summary = run.t(f"Your plan is in the panel; with it {ph(f_l)} of your {ph(f_inc)} is left each month.", f"Ihr Plan steht im Panel; damit bleiben pro Monat {ph(f_l)} von Ihren {ph(f_inc)} übrig.")
    else:
        f_l = led.add_figure(run.t("Short per month with your plan", "Es fehlen pro Monat mit Ihrem Plan"), abs(left), "CHF")
        last = run.t("Short per month", "Es fehlen pro Monat")
        summary = run.t(f"Your plan is in the panel; it is still {ph(f_l)} short each month against {ph(f_inc)} coming in.", f"Ihr Plan steht im Panel; es fehlen noch {ph(f_l)} pro Monat bei {ph(f_inc)} Einnahmen.")
    table_rows.append({"cells": [str(n + 1), last, {"fig": f_l}, ""], "booking_ids": []})
    if goal_line and goal_line[1] > 0:
        f_g = led.add_figure(run.t(f"Your {goal_line[0]} amount", f"Ihr Betrag für {goal_line[0]}"), goal_line[1], "CHF")
        table_rows.append({"cells": [str(n + 2), run.t(f"Keep for {goal_line[0]}", f"Zurückhalten für {goal_line[0]}"), {"fig": f_g}, ""], "booking_ids": []})
    led.fixed_text = True
    spec = uispec.stack(
        uispec.kpi(last, f_l),
        uispec.table([run.t("Step", "Schritt"), run.t("What", "Was"), run.t("Your plan", "Ihr Plan"), run.t("Usual", "Üblich")], table_rows),
    )
    return run.finish("plan_steps", {}, summary, spec, rows)



RECIPES = {
    "budget_plan": budget_plan,
    "afford_amount": afford_amount,
    "savings_goal": savings_goal,
    "goal_tracker": goal_tracker,
    "purchase_check": purchase_check,
    "goal_amount": goal_amount,
}
TITLES = {
    "budget_plan": "Plan with your amounts",
    "afford_amount": "Can I afford it",
    "savings_goal": "Savings goal",
    "goal_tracker": "Goal progress",
    "purchase_check": "Before a purchase",
    "goal_amount": "New goal",
    "plan_steps": "Action plan",
    "bank_products": "From your bank",
}
CATALOG = {
    "budget_plan": (
        "the customer gives their own amounts for a month (I want to spend 1000 on food and 500 on rent next month, what is left) or asks for a plan or budget to pay for something (a plan to pay childcare, where can I save): expected income minus her amounts and fixed costs, chart and interactive sliders",
        "",
    ),
    "afford_amount": (
        "can I afford a purchase with an amount (a washing machine for 800): free money until payday against that amount",
        "",
    ),
    "savings_goal": (
        "save an amount by a date (3000 for an emergency fund by summer, how much per month) or does a monthly saving amount fit: months, CHF per month, what is usually left",
        "",
    ),
}
RECIPE_PARAMS: dict[str, set] = {
    "budget_plan": set(),
    "afford_amount": set(),
    "savings_goal": set(),
    "goal_tracker": set(),
    "purchase_check": set(),
    "goal_amount": set(),
}




def _clean_name(text, limit: int = 40) -> str:
    return re.sub(r"[^\w .&'/-]", "", str(text or "")).strip()[:limit]


async def propose_goal(bank, customer_id: str, goal: dict, today: date) -> dict:
    from . import actions
    from .actions import ActionError

    try:
        target = round(float(goal.get("target")), 2)
        by = date.fromisoformat(str(goal.get("by"))[:10])
    except (TypeError, ValueError) as exc:
        raise ActionError(422, "I need an amount and a date for the goal") from exc
    if not (1 <= target <= 10_000_000) or by <= today:
        raise ActionError(422, "The goal needs an amount and a date in the future")
    name = _clean_name(goal.get("name")) or "Savings goal"
    n = amounts.months_until(by, today)
    chosen = _num(goal.get("monthly"), 1, target)
    monthly = round(chosen, 2) if chosen else round(target / n, 2)
    plan = re.sub(r"[^\w .,&'/+:()-]", "", str(goal.get("plan") or "")).strip()[:90]
    account = None
    if goal.get("account_id"):
        accts = (await bank.get("/accounts")).get("items", [])
        account = next((a for a in accts if a.get("account_id") == goal["account_id"] and a.get("type") == "savings"), None)
    payload = {"name": name, "target": target, "by": by.isoformat(), "monthly": monthly, "account_id": account["account_id"] if account else None, "plan": plan or None}
    fields = [
        {"label": "Goal", "value": name},
        {"label": "Amount", "value": f"CHF {target:,.2f}".replace(",", "'")},
        {"label": "By", "value": f"{payday.MONTH_NAMES[by.month]} {by.year}"},
        {"label": "Per month", "value": f"CHF {monthly:,.2f}".replace(",", "'") + f" for {n} months"},
    ]
    if plan:
        fields.append({"label": "Your plan", "value": plan})
    if account:
        fields.append({"label": "Progress is counted on", "value": account.get("name") or "your savings account"})
    return actions.create(
        "save_goal", customer_id, payload, f"Save goal: {name}", fields,
        before="No such goal", after=f"{name} appears in My goals" + (f" with the balance of {account.get('name')} as progress" if account else ""),
        reversible=True, note="Nothing moves between accounts. You can remove the goal in My goals.", data_used=["what you chose"],
    )


def stored_goals(customer_id: str) -> list[dict]:
    from . import profile

    return [g for g in profile.load_state(customer_id).get("goals", []) if isinstance(g, dict)]


def store_goal(customer_id: str, payload: dict) -> None:
    from . import profile

    goals = [g for g in stored_goals(customer_id) if g.get("name") != payload["name"] and not (payload.get("account_id") and g.get("account_id") == payload["account_id"])]
    goals.append({k: payload.get(k) for k in ("name", "target", "by", "monthly", "account_id", "plan")})
    profile.update_state(customer_id, goals=goals[-10:])


def remove_goal(customer_id: str, name: str) -> bool:
    from . import profile

    goals = stored_goals(customer_id)
    kept = [g for g in goals if g.get("name") != name]
    profile.update_state(customer_id, goals=kept)
    return len(kept) != len(goals)


def plan_params(plan: dict) -> dict:
    items, goal = [], None
    for ln in (plan.get("lines") or [])[:30]:
        v = _num(ln.get("amount"))
        key = _clean_name(ln.get("key"), 40)
        label = _clean_name(ln.get("label"), 40) or key
        if v is None or not key:
            continue
        if key == "goal":
            goal = {"label": label, "key": amounts.topic_key(label), "amount": v}
        else:
            items.append({"label": label, "key": key, "amount": v})
    params: dict = {"items": items, "month": str(plan.get("month") or "next")[:7] if re.fullmatch(r"\d{4}-\d{2}|next|this", str(plan.get("month") or "")) else "next"}
    if goal:
        params["goal"] = goal
    return params


async def propose_plan(bank, customer_id: str, plan: dict, today: date) -> dict:
    from . import actions, analysis, recipes
    from .actions import ActionError

    params = plan_params(plan)
    if not params["items"] and not params.get("goal"):
        raise ActionError(422, "There is no plan to save yet")
    run = Run(bank, await analysis.load_context(bank), today, "en")
    base = await baseline(run)
    spend = sum(i["amount"] for i in params["items"]) + (params.get("goal") or {}).get("amount", 0)
    left = round(base.income_total - spend, 2)
    mdate = amounts.month_start(params["month"], today)
    title = f"Plan for {payday.month_name(mdate)}" if params["month"] != "next" or plan.get("month_label") else "My plan"
    fmt = lambda v: f"CHF {v:,.2f}".replace(",", "'")  # noqa: E731
    fields = [{"label": "Money in per month", "value": fmt(base.income_total)}]
    fields += [{"label": i["label"], "value": fmt(i["amount"])} for i in params["items"][:12]]
    if params.get("goal"):
        fields.append({"label": params["goal"]["label"] + " (goal)", "value": fmt(params["goal"]["amount"])})
    fields.append({"label": "Left per month" if left >= 0 else "Short per month", "value": fmt(abs(left))})
    from . import goalplan

    goal_plan = goalplan.params(plan)
    if goal_plan:
        fields.append({"label": "How you want to save", "value": goalplan.how_text(goal_plan)})
    payload = {"params": params, "title": title, "left": left, "income": base.income_total, "recipe_id": recipes.make_id(customer_id, "budget_plan", params), "goal_plan": goal_plan}
    pa = actions.create(
        "save_plan", customer_id, payload, f"Save as my plan: {title}", fields,
        before="No saved plan", after=f"{title} is kept in My goals; you can pin it to your dashboard",
        reversible=True, note="A saved plan is your own note. Nothing is booked or moved.", data_used=["bookings", "what you chose"],
    )
    return {**pa, "recipe_id": payload["recipe_id"]}


def store_plan(customer_id: str, payload: dict) -> None:
    from . import profile

    profile.update_state(customer_id, plan={k: payload.get(k) for k in ("params", "title", "left", "income", "recipe_id")})
    if payload.get("goal_plan"):
        from . import goalplan

        goalplan.store(customer_id, payload["goal_plan"])


def stored_plan(customer_id: str) -> dict | None:
    from . import profile

    p = profile.load_state(customer_id).get("plan")
    return p if isinstance(p, dict) and p.get("params") else None
