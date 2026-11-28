
from __future__ import annotations

import difflib
import re

PERIOD_WORDS = {
    "week": "week",
    "weeks": "weeks",
    "month": "month",
    "months": "months",
    "day": "day",
    "days": "days",
    "year": "year",
    "years": "years",
    "woche": "woche",
    "wochen": "wochen",
    "monat": "monat",
    "monate": "monate",
    "monaten": "monaten",
    "jahr": "jahr",
    "jahre": "jahre",
    "jahren": "jahren",
    "wuche": "wuche",
    "wuchä": "wuche",
    "wuchen": "wochen",
    "mönet": "mönet",
    "monet": "monet",
    "mönät": "mönet",
    "monät": "mönet",
}
EXACT_ONLY = {"day", "days", "jahr", "year", "tag", "tage"}
NEVER = {
    "mouth",
    "mouths",
    "weed",
    "weeds",
    "wake",
    "mont",
    "dates",
    "ways",
    "mother",
    "jahn",
    "worth",
}

LEAD = re.compile(
    r"^(?:\d+|last|past|previous|recent|this|next|coming|current|per|every|each|a|one|two|three|four|five|six|seven|"
    r"eight|nine|ten|eleven|twelve|few|couple|letzt\w*|letscht\w*|vergangen\w*|vorig\w*|dies\w*|nächst\w*|kommend\w*|"
    r"pro|jede\w*|ein\w*|zwei|zwöi|drei|drü|drüü|vier|fünf|füf|sechs|sächs|sieben|acht|neun|zehn|elf|zwölf)$",
    re.I,
)

DIALECT_MONTHS = {
    "jänner": "Januar",
    "januar": "Januar",
    "fäbruar": "Februar",
    "feberuar": "Februar",
    "hornig": "Februar",
    "merz": "März",
    "märze": "März",
    "aprill": "April",
    "abrell": "April",
    "meie": "Mai",
    "juuni": "Juni",
    "juuli": "Juli",
    "auguscht": "August",
    "ougschte": "August",
    "septämber": "September",
    "septämer": "September",
    "oktobr": "Oktober",
    "oktöber": "Oktober",
    "novämber": "November",
    "novämer": "November",
    "dezämber": "Dezember",
    "dezämer": "Dezember",
}
LONG_MONTHS = {
    "january": "January",
    "february": "February",
    "september": "September",
    "october": "October",
    "november": "November",
    "december": "December",
    "januar": "Januar",
    "februar": "Februar",
    "oktober": "Oktober",
    "dezember": "Dezember",
}
# Also surnames or words ('Merz AG'): only a month after a word that announces a date ('im Merz', 'bis Merz').
NAME_LIKE = {"merz", "meie", "hornig", "juuni", "juuli", "märze"}
MONTH_LEAD = re.compile(
    r"^(?:\d+|im|in|i|em|am|seit|sit|bis|ab|vom|von|since|for|of|und|and|oder|or|zwischen|zwüsche|ende|anfang|mitte|"
    r"the|dä|de|der|letschte\w*|letzte\w*|nächste\w*|jänner|januar|februar|april|mai|juni|juli)$",
    re.I,
)
WORD = re.compile(r"[A-Za-zÄÖÜäöüß]+")
LEAD_WORDS = [
    "diesen",
    "dieser",
    "diesem",
    "dieses",
    "letzten",
    "letzte",
    "letzter",
    "letztes",
    "vergangenen",
    "vorigen",
    "nächsten",
    "this",
    "last",
    "past",
    "previous",
    "next",
]
PERIOD_TARGETS = set(PERIOD_WORDS.values())


def _close(word: str, vocab, cutoff: float) -> str | None:
    """A typo of one vocabulary word: same first letter, at most one letter longer or shorter ('weekly' is no typo)."""
    hit = difflib.get_close_matches(word, list(vocab), n=1, cutoff=cutoff)
    if not hit or hit[0][0] != word[0] or abs(len(hit[0]) - len(word)) > 1:
        return None
    return hit[0]


def _swapped(word: str, target: str) -> bool:
    """Two neighbouring letters swapped ('yaer' for 'year', 'jhar' for 'jahr'): the one typo short words allow."""
    if len(word) != len(target) or word == target or word[0] != target[0]:
        return False
    diff = [i for i, (a, b) in enumerate(zip(word, target)) if a != b]
    return len(diff) == 2 and diff[1] == diff[0] + 1 and word[diff[0]] == target[diff[1]] and word[diff[1]] == target[diff[0]]


def _case(orig: str, new: str) -> str:
    return new[:1].upper() + new[1:] if orig[:1].isupper() else new


def normalize(text: str) -> tuple[str, list[tuple[str, str]]]:
    if not text:
        return text, []
    out: list[str] = []
    changes: list[tuple[str, str]] = []
    last = 0
    prev = ""
    for m in WORD.finditer(text):
        w = m.group(0)
        low = w.lower()
        new = None
        if low in DIALECT_MONTHS:
            new = DIALECT_MONTHS[low]
            if new.lower() == low or (low in NAME_LIKE and not MONTH_LEAD.match(prev)):
                new = None
        elif len(low) >= 6 and low not in LONG_MONTHS and low not in NEVER:
            hit = _close(low, LONG_MONTHS, 0.85)
            if hit:
                new = LONG_MONTHS[hit]
        if new is None and LEAD.match(prev) and low not in NEVER:
            if low in PERIOD_WORDS:
                canon = PERIOD_WORDS[low]
                new = canon if canon != low else None
            elif len(low) >= 3:
                hit = _close(low, [k for k in PERIOD_WORDS if k not in EXACT_ONLY], 0.8)
                if hit:
                    new = PERIOD_WORDS[hit]
                elif swap := next((k for k in EXACT_ONLY if _swapped(low, k)), None):
                    new = PERIOD_WORDS.get(swap, swap)
        if new:
            new = _case(w, new) if new.islower() else new
            out.append(text[last : m.start()] + new)
            last = m.end()
            changes.append((w, new))
        prev = low
    out.append(text[last:])
    return _fix_leads("".join(out), changes)


def _fix_leads(text: str, changes: list[tuple[str, str]]) -> tuple[str, list[tuple[str, str]]]:
    words = list(WORD.finditer(text))
    out: list[str] = []
    last = 0
    for w, nxt in zip(words, words[1:]):
        low = w.group(0).lower()
        if (
            nxt.group(0).lower() not in PERIOD_TARGETS
            or low in LEAD_WORDS
            or len(low) < 4
            or text[w.end() : nxt.start()].strip()
        ):
            continue
        hit = _close(low, LEAD_WORDS, 0.8)
        if not hit:
            continue
        new = _case(w.group(0), hit)
        out.append(text[last : w.start()] + new)
        last = w.end()
        changes.append((w.group(0), new))
    out.append(text[last:])
    return "".join(out), changes


def note(changes: list[tuple[str, str]], lang: str) -> str:
    if not changes:
        return ""
    pairs = ", ".join(f"'{a}' → '{b}'" for a, b in changes)
    return f"Gelesen als: {pairs}." if lang == "de" else f"Read as: {pairs}."
