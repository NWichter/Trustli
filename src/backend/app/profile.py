"""Onboarding profile: goals, life situation, time horizon, attitude to risk and answer style.

The customer answers with chips; the summary step is the confirmation. Answers are stored twice on purpose:
as structured data (used by deterministic rules such as goal progress and bank-product cards) and as customer
memory entries with source "profile" (shown to Apertus as untrusted data, editable in Settings).
The attitude to risk is context only, never a basis for product or investment advice.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from datetime import date

from . import actions, memory, visitor

STEPS: list[dict] = [
    {
        "id": "goals",
        "title": "What would you like to achieve?",
        "hint": "Pick what matters to you. You can add your own goal.",
        "multi": True,
        "custom": "goal",
        "options": [
            {"id": "buffer", "label": "Build a safety buffer"},
            {"id": "trip", "label": "Save for a trip"},
            {"id": "instalments", "label": "Pay off instalments"},
            {"id": "retirement", "label": "Plan for retirement"},
            {"id": "home", "label": "Buy a home"},
        ],
    },
    {
        "id": "situation",
        "title": "What describes your situation?",
        "hint": "Only to understand your context.",
        "multi": True,
        "options": [
            {"id": "single", "label": "Single"},
            {"id": "partner", "label": "Living with a partner"},
            {"id": "kids", "label": "Children"},
            {"id": "tenant", "label": "Tenant"},
            {"id": "homeowner", "label": "Homeowner"},
        ],
    },
    {
        "id": "horizon",
        "title": "How far ahead are you planning?",
        "multi": False,
        "options": [
            {"id": "lt1", "label": "Under 1 year"},
            {"id": "1to3", "label": "1 to 3 years"},
            {"id": "3to10", "label": "3 to 10 years"},
            {"id": "gt10", "label": "More than 10 years"},
        ],
    },
    {
        "id": "risk",
        "title": "How do you feel about ups and downs in your savings?",
        "hint": "Context only. TrustRoom never gives investment advice.",
        "multi": False,
        "options": [
            {"id": "cautious", "label": "I prefer things stable"},
            {"id": "balanced", "label": "Some ups and downs are fine"},
            {"id": "open", "label": "I can live with large swings"},
            {"id": "none", "label": "Prefer not to say"},
        ],
    },
    {
        "id": "spending",
        "title": "How would you describe your spending?",
        "hint": "Neutral, there is no right answer. It only tunes how readily you are told about unusual payments.",
        "multi": False,
        "options": [
            {"id": "planned", "label": "Mostly planned"},
            {"id": "spontaneous", "label": "Often spontaneous"},
            {"id": "varies", "label": "It varies"},
        ],
    },
    {
        "id": "focus",
        "title": "What do you care about most?",
        "multi": False,
        "options": [
            {"id": "saving", "label": "Saving"},
            {"id": "bills", "label": "Bills"},
            {"id": "goals", "label": "Goals"},
        ],
    },
    {
        "id": "tone",
        "title": "How should answers sound?",
        "multi": True,
        "options": [
            {"id": "short", "label": "Short"},
            {"id": "detailed", "label": "Detailed"},
            {"id": "visuals", "label": "Show charts"},
            {"id": "en", "label": "English"},
            {"id": "de", "label": "Deutsch"},
        ],
    },
]
OPTION_LABEL = {s["id"]: {o["id"]: o["label"] for o in s["options"]} for s in STEPS}
EXCLUSIVE = {"tone": [{"short", "detailed"}, {"en", "de"}]}
SINGLE = {s["id"] for s in STEPS if not s["multi"]}

_lock = threading.Lock()


def _file(customer_id: str):
    key = hashlib.sha256(visitor.scope(customer_id).encode()).hexdigest()[:24]
    return actions.DATA_DIR / "profile" / f"{key}.json"


CONVERSATION_MAX_MESSAGES = 60
CONVERSATION_MAX_BYTES = 1_500_000


def _conversation_file(customer_id: str):
    key = hashlib.sha256(visitor.scope(customer_id).encode()).hexdigest()[:24]
    return actions.DATA_DIR / "conversation" / f"{key}.json"


def load_conversation(customer_id: str) -> list:
    try:
        data = json.loads(_conversation_file(customer_id).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_conversation(customer_id: str, messages: list) -> int:
    kept = [m for m in messages if isinstance(m, dict) and m.get("role") in ("user", "assistant")][-CONVERSATION_MAX_MESSAGES:]
    raw = json.dumps(kept, ensure_ascii=False)
    while kept and len(raw.encode()) > CONVERSATION_MAX_BYTES:
        kept = kept[2:]
        raw = json.dumps(kept, ensure_ascii=False)
    path = _conversation_file(customer_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw, encoding="utf-8")
    return len(kept)


def clear_conversation(customer_id: str) -> None:
    _conversation_file(customer_id).unlink(missing_ok=True)


CHAT_ID = re.compile(r"C-[0-9a-f]{8}")
CHATS_MAX = 30


def _chats_dir(customer_id: str):
    key = hashlib.sha256(visitor.scope(customer_id).encode()).hexdigest()[:24]
    return actions.DATA_DIR / "chats" / key


def _chat_file(customer_id: str, chat_id: str):
    if not CHAT_ID.fullmatch(chat_id or ""):
        raise ValueError("unknown chat")
    return _chats_dir(customer_id) / f"{chat_id}.json"


def _read_chat(path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("messages"), list) else None
    except (OSError, ValueError):
        return None


def list_chats(customer_id: str) -> list[dict]:
    legacy = _conversation_file(customer_id)
    if legacy.exists():
        old = load_conversation(customer_id)
        if old:
            save_chat(customer_id, "C-00000000", old)
        legacy.unlink(missing_ok=True)
    out = []
    folder = _chats_dir(customer_id)
    for path in folder.glob("C-*.json") if folder.exists() else []:
        data = _read_chat(path)
        if data and data["messages"]:
            out.append({"id": path.stem, "title": data.get("title") or "Chat", "updated": data.get("updated", 0), "count": len(data["messages"])})
    out.sort(key=lambda c: -c["updated"])
    for extra in out[CHATS_MAX:]:
        delete_chat(customer_id, extra["id"])
    return out[:CHATS_MAX]


def load_chat(customer_id: str, chat_id: str) -> list:
    data = _read_chat(_chat_file(customer_id, chat_id))
    return data["messages"] if data else []


def save_chat(customer_id: str, chat_id: str, messages: list) -> int:
    path = _chat_file(customer_id, chat_id)
    kept = [m for m in messages if isinstance(m, dict) and m.get("role") in ("user", "assistant")][-CONVERSATION_MAX_MESSAGES:]
    raw = json.dumps(kept, ensure_ascii=False)
    while kept and len(raw.encode()) > CONVERSATION_MAX_BYTES:
        kept = kept[2:]
        raw = json.dumps(kept, ensure_ascii=False)
    first = next((str(m.get("content") or "") for m in kept if m.get("role") == "user"), "")
    title = re.sub(r"\s+", " ", first).strip()
    title = (title[:57] + "...") if len(title) > 60 else (title or "Chat")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"id": chat_id, "title": title, "updated": time.time(), "messages": kept}, ensure_ascii=False), encoding="utf-8")
    return len(kept)


def delete_chat(customer_id: str, chat_id: str) -> None:
    _chat_file(customer_id, chat_id).unlink(missing_ok=True)


def load_state(customer_id: str) -> dict:
    try:
        data = json.loads(_file(customer_id).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(customer_id: str, state: dict) -> None:
    path = _file(customer_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def update_state(customer_id: str, **changes) -> dict:
    with _lock:
        state = load_state(customer_id)
        state.update(changes)
        save_state(customer_id, state)
        return state


def empty_answers() -> dict:
    return {s["id"]: [] for s in STEPS}


def clean_answers(raw: dict | None) -> dict:
    raw = raw or {}
    out = empty_answers()
    for step in STEPS:
        sid = step["id"]
        known = OPTION_LABEL[sid]
        picked = [o for o in (raw.get(sid) or []) if isinstance(o, str) and o in known]
        picked = list(dict.fromkeys(picked))
        if sid in SINGLE:
            picked = picked[:1]
        for group in EXCLUSIVE.get(sid, []):
            hit = [o for o in picked if o in group]
            for extra in hit[1:]:
                picked.remove(extra)
        out[sid] = picked
    goal = raw.get("custom_goal")
    if isinstance(goal, dict):
        text = memory.clean(goal.get("text") or "")[:60]
        if text and not memory.INSTRUCTION.search(text):
            clean_goal: dict = {"text": text}
            try:
                amount = float(goal.get("amount"))
                if 0 < amount < 100_000_000:
                    clean_goal["amount"] = round(amount, 2)
            except (TypeError, ValueError):
                pass
            d = str(goal.get("date") or "")[:10]
            if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", d):
                try:
                    date.fromisoformat(d if len(d) == 10 else d + "-01")
                    clean_goal["date"] = d
                except ValueError:
                    pass
            out["custom_goal"] = clean_goal
    return out


def _chf(amount: float) -> str:
    return "CHF " + f"{amount:,.0f}".replace(",", "'")


def _month_year(d: str) -> str:
    dt = date.fromisoformat(d if len(d) == 10 else d + "-01")
    return dt.strftime("%B %Y")


def memory_entries(answers: dict) -> dict[str, tuple[str, str]]:
    labels = lambda sid: [OPTION_LABEL[sid][o] for o in answers.get(sid, [])]  # noqa: E731
    out: dict[str, tuple[str, str]] = {}
    if answers.get("goals"):
        out["goals"] = (
            "Goals: " + "; ".join(x.lower() for x in labels("goals")),
            "goal",
        )
    cg = answers.get("custom_goal")
    if cg:
        t = "Own goal: " + cg["text"]
        if cg.get("amount"):
            t += ", " + _chf(cg["amount"])
        if cg.get("date"):
            t += ", by " + _month_year(cg["date"])
        out["custom_goal"] = (t, "goal")
    if answers.get("situation"):
        out["situation"] = (
            "Life situation: " + ", ".join(x.lower() for x in labels("situation")),
            "circumstance",
        )
    if answers.get("horizon"):
        out["horizon"] = (
            "Planning horizon: " + labels("horizon")[0].lower(),
            "circumstance",
        )
    if answers.get("risk") and answers["risk"] != ["none"]:
        out["risk"] = (
            "Attitude to risk: " + labels("risk")[0].lower() + " (context only)",
            "circumstance",
        )
    if answers.get("spending"):
        out["spending"] = ("Spending style: " + labels("spending")[0].lower(), "circumstance")
    if answers.get("focus"):
        out["focus"] = ("Cares most about " + labels("focus")[0].lower(), "preference")
    tone = answers.get("tone") or []
    if tone:
        lang = "German" if "de" in tone else "English" if "en" in tone else ""
        style = "short" if "short" in tone else "detailed" if "detailed" in tone else ""
        bits = [b for b in (f"in {lang}" if lang else "", style, "with charts" if "visuals" in tone else "") if b]
        out["tone"] = ("Answers " + ", ".join(bits), "preference")
    return out


COLORS = ("petrol", "blue", "teal", "green", "sand", "terracotta", "rose", "plum", "slate")
SEEN = ("intro", "trust_hint", "onboarded")


def state_view(customer_id: str) -> dict:
    state = load_state(customer_id)
    answers = clean_answers(state.get("answers"))
    return {
        "status": state.get("status") or "new",
        "steps": STEPS,
        "answers": answers,
        "entries": memory.profile_entries(customer_id),
        "color": state.get("color") if state.get("color") in COLORS else None,
        "overview": bool(state.get("overview")),
        "tips": bool(state.get("tips")),
        "tips_declined": bool(state.get("offer_declined")) and not state.get("tips"),
        "seen": [s for s in SEEN if s in (state.get("seen") or [])],
    }


def set_color(customer_id: str, color: str) -> dict:
    if color not in COLORS:
        raise ValueError("unknown colour")
    update_state(customer_id, color=color)
    return state_view(customer_id)


def set_overview(customer_id: str, on: bool) -> dict:
    update_state(customer_id, overview=bool(on))
    return state_view(customer_id)


def set_tips(customer_id: str, on: bool, declined: bool | None = None) -> dict:
    update_state(customer_id, tips=bool(on), offer_declined=(not on) if declined is None else bool(declined))
    return state_view(customer_id)


def mark_seen(customer_id: str, key: str) -> dict:
    if key not in SEEN:
        raise ValueError("unknown key")
    with _lock:
        state = load_state(customer_id)
        seen = list(dict.fromkeys([*(state.get("seen") or []), key]))
        state["seen"] = seen
        save_state(customer_id, state)
    return state_view(customer_id)


OVERVIEW_REQUEST = re.compile(
    r"(overview|summary|update|briefing|übersicht|ueberblick|überblick).{0,40}(every|each|whenever|jedes|immer).{0,25}(time|visit|login|come|open|enter|mal|komm|öffne)"
    r"|(every|each|whenever|jedes|immer).{0,25}(time|visit|login|come|open|enter|mal|komm|öffne).{0,60}(overview|summary|update|briefing|übersicht|überblick)"
    r"|(start|open|greet|begin).{0,30}(with|by).{0,15}(a |an |the )?(short |quick |brief )?(overview|summary)",
    re.I,
)


def is_overview_request(text: str) -> bool:
    return bool(OVERVIEW_REQUEST.search(text or ""))


FOLLOW_UPS: list[dict] = [
    {
        "id": "payday_alert",
        "ask": re.compile(r"\b(check my month|how did my month|until (my )?(payday|salary)|my month)\b", re.I),
        "known": re.compile(r"^\b$"),
        "text": "Would you like me to tell you if it gets tight before payday?",
        "kind": "payday",
    },
    {
        "id": "goal_saving",
        "ask": re.compile(r"\b(sav(e|ing|ings)|sparen|put aside|set aside|trip|holiday|vacation|travel\w*|reise\w*|urlaub|ferien|buy(ing)? a (home|house|flat|apartment)|mortgage|hypothek\w*)\b", re.I),
        "known": re.compile(r"emergency|buffer|trip|holiday|vacation|travel|reise|urlaub|saving for|home|house", re.I),
        "text": "Is this something you're saving for? By when?",
        "chips": [
            {"label": "Emergency fund", "remember": "Goal: build an emergency fund"},
            {"label": "A trip", "remember": "Goal: saving for a trip"},
            {"label": "Something else", "prefill": "Remember that I'm saving for "},
        ],
    },
    {
        "id": "situation_kids",
        "ask": re.compile(r"\b(child|children|kids?|kita|daycare|child support|alimony|alimente|kinder\w*)\b", re.I),
        "known": re.compile(r"child|kids?|kinder", re.I),
        "text": "Do you have children living with you?",
        "chips": [{"label": "Yes", "remember": "Life situation: children"}],
    },
]


PURPOSES = (
    (re.compile(r"\b(childcare|child care|kita|daycare|kinderbetreuung)\b", re.I), "childcare"),
    (re.compile(r"\b(rent|miete)\b", re.I), "the rent"),
    (re.compile(r"\b(dentist|zahnarzt)\b", re.I), "the dentist"),
    (re.compile(r"\b(taxes|tax bill|steuern)\b", re.I), "taxes"),
    (re.compile(r"\b(insurance|premiums?|krankenkasse)\b", re.I), "insurance"),
)


def named_purpose(question: str) -> str:
    for rx, label in PURPOSES:
        if rx.search(question or ""):
            return label
    return ""


def follow_up(customer_id: str, question: str, reply: dict, typical: float = 0.0) -> dict | None:
    if reply.get("pending_action") or reply.get("advisor_suggested") or not reply.get("configured", True):
        return None
    refused = {"off_topic_refused", "no_investment_advice", "injection_detected", "no_credit_promotion"}
    if memory.explicit_text(question) or any(g.get("triggered") and g.get("id") in refused for g in reply.get("guardrails") or []):
        return None
    state = load_state(customer_id)
    asked = list(state.get("asked") or [])
    known = " ".join(e["text"] for e in memory.listing(customer_id))
    for fu in FOLLOW_UPS:
        if fu["id"] in asked or not fu["ask"].search(question or "") or fu["known"].search(known):
            continue
        if fu["id"] == "goal_saving" and any(
            n.get("type") == "goal" for n in (((reply.get("widget") or {}).get("spec") or {}).get("children") or [])
        ):
            continue
        if fu.get("kind") == "payday":
            if typical <= 0 or any(w.get("rule", {}).get("type") == "balance_below" for w in actions.confirmed_payloads(customer_id, "create_watch")):
                continue
            amount = max(100, int(round(typical * 0.1 / 50.0)) * 50)
            chips = [{"label": "Yes, remind me", "watch": {"type": "balance_below", "amount": amount, "label": "Low balance"}}]
        elif fu["id"] == "goal_saving" and (purpose := named_purpose(question)):
            update_state(customer_id, asked=[*asked, fu["id"]])
            return {
                "id": fu["id"],
                "text": f"I'll remember: you want to cover {purpose}.",
                "chips": [{"label": "Save", "remember": f"Goal: cover {purpose}"}, {"label": "Don't save", "dismiss": True}],
            }
        else:
            chips = fu["chips"]
        update_state(customer_id, asked=[*asked, fu["id"]])
        return {"id": fu["id"], "text": fu["text"], "chips": chips}
    return None


def facts(customer_id: str) -> list[str]:
    return [e["text"] for e in memory.listing(customer_id)]


def save(customer_id: str, raw_answers: dict) -> dict:
    answers = clean_answers(raw_answers)
    memory.set_profile(customer_id, memory_entries(answers))
    update_state(customer_id, status="done", answers=answers, updated_at=memory.now())
    return state_view(customer_id)


def skip(customer_id: str) -> dict:
    if load_state(customer_id).get("status") != "done":
        update_state(customer_id, status="skipped")
    return state_view(customer_id)


def reset(customer_id: str) -> dict:
    memory.set_profile(customer_id, {})
    state = load_state(customer_id)
    update_state(customer_id, status="new", answers=empty_answers(), offer_declined=False,
                 seen=[k for k in (state.get("seen") or []) if k != "trust_hint"])
    return state_view(customer_id)


def answers_of(customer_id: str) -> dict:
    return clean_answers(load_state(customer_id).get("answers"))
