"""Every number in an answer must carry an explicit figure reference that matches its value."""

import re

MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Jänner|Januar|Februar|März|Mai|Juni|Juli|Okt|Dez)[a-zä]*\.?"
DATE = re.compile(
    r"\b\d{4}-\d{2}(?:-\d{2})?\b"
    r"|\b\d{1,2}\.\d{1,2}\.(?:\d{4}|\d{2})\b"
    rf"|\b\d{{1,2}}\.?\s?{MONTHS}(?:\s\d{{4}})?"
    rf"|\b{MONTHS}\s\d{{4}}\b",
    re.I,
)
MARKER = re.compile(r"\[F\d+\]")
LIST_ITEM = re.compile(r"(?m)^(\s*)(\d{1,2})([.)])(?=\s)")
NUM = re.compile(
    r"(?<![\w.])(?P<sign>[-−])?(?P<cur>CHF|Fr\.|EUR)?\s?"
    r"(?P<num>\d{1,3}(?:['’,   ]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?P<k>\s?[kK])?(?![\w])"
)
AFTER_MARKER = re.compile(r"^[\s)\]*_%:,;]*(?:CHF\s*)?\[F(\d+)\]")
YEAR_CONTEXT = re.compile(
    r"(?:\b(?:in|since|during|year|jahr|im|seit|ab|bis|von|of|for|and|or)\s)$", re.I
)


def parse_number(raw: str) -> float:
    return float(re.sub(r"['’, ](?=\d{3}\b)", "", raw))


def numbers_in(text: str):
    """Yield (value, raw, start, end, has_currency) for amounts in plain text (no exemptions)."""
    for m in NUM.finditer(text):
        try:
            val = parse_number(m.group("num"))
        except ValueError:
            continue
        if m.group("k"):
            val *= 1000
        yield val, m.group(0).strip(), m.start(), m.end(), bool(m.group("cur"))


def _mask(text: str) -> str:
    masked = DATE.sub(lambda m: " " * len(m.group(0)), text)
    masked = MARKER.sub(lambda m: " " * len(m.group(0)), masked)
    return LIST_ITEM.sub(
        lambda m: m.group(1) + " " * len(m.group(2)) + m.group(3), masked
    )


NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "eins": 1,
    "zwei": 2,
    "zwo": 2,
    "zwöi": 2,
    "drei": 3,
    "drü": 3,
    "drüü": 3,
    "vier": 4,
    "fünf": 5,
    "füf": 5,
    "sechs": 6,
    "sächs": 6,
    "sieben": 7,
    "sibe": 7,
    "acht": 8,
    "neun": 9,
    "nün": 9,
    "zehn": 10,
    "zäh": 10,
    "elf": 11,
    "zwölf": 12,
}
NUMBER_WORD_RX = re.compile(
    r"\b(" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")\b", re.I
)


def _echo_values(texts: list[str]) -> set[float]:
    vals = {round(v, 2) for t in texts for v, *_ in numbers_in(t)}
    vals |= {
        float(NUMBER_WORDS[m.group(1).lower()])
        for t in texts
        for m in NUMBER_WORD_RX.finditer(t or "")
    }
    return vals


MARKERS_AFTER = re.compile(r"^[\s)\]*_%:,;]*(?:CHF\s*)?((?:\s*\[F\d+\])+)")


def fmt_value(fig: dict) -> str:
    v = abs(fig["value"])
    if fig.get("unit") == "count":
        return f"{int(round(v))}"
    if fig.get("unit") == "%":
        return f"{v:.2f}".rstrip("0").rstrip(".")
    return f"{v:,.2f}".replace(",", "'")


def _unit_ok(fig: dict, has_cur: bool, pct: bool, explicit: bool) -> bool:
    unit = fig.get("unit") or "CHF"
    if pct:
        return unit == "%"
    if has_cur:
        return unit == "CHF"
    if explicit:
        return True
    return unit == "count"


def _source_key(fig: dict) -> tuple:
    return (
        fig.get("source_document"),
        tuple(sorted(fig.get("source_booking_ids") or [])),
        fig.get("source_api"),
    )


def _candidates(
    figures: list[dict], val: float, neg: bool, has_cur: bool, pct: bool
) -> list[dict]:
    return [
        f
        for f in figures
        if abs(abs(f["value"]) - val) < 0.005
        and not (neg and f["value"] > 0)
        and _unit_ok(f, has_cur, pct, False)
    ]


def validate(
    text: str, figures: list[dict], user_texts: list[str] | None = None
) -> dict:
    """Every number must carry a reference to a figure with the same value, sign and unit.

    A number without a reference is attached to a figure only when exactly one figure fits;
    when several fit, the source is ambiguous and the number is flagged.
    """
    by_id = {f["id"]: f for f in figures}
    echo = _echo_values(user_texts or [])
    masked = _mask(text)
    out: list[str] = []
    unverified: list[str] = []
    used: list[str] = []
    last = 0
    for m in NUM.finditer(masked):
        try:
            val = parse_number(m.group("num"))
        except ValueError:
            continue
        if m.group("k"):
            val *= 1000
        raw = m.group(0).strip()
        has_cur = bool(m.group("cur"))
        start, end = m.start(), m.end()
        if start < last:
            continue
        if (
            "." not in raw
            and not has_cur
            and 1900 <= val <= 2100
            and (
                YEAR_CONTEXT.search(masked[max(0, start - 8) : start])
                or (
                    2000 <= val <= 2099
                    and not MARKERS_AFTER.match(text[end:])
                    and not re.match(r"\s?(?:%|chf(?!\s?\d)|fr\.|franken|francs)", text[end : end + 14], re.I)
                )
            )
        ):
            continue
        if round(val, 2) in echo and not has_cur:
            continue
        mk0 = MARKERS_AFTER.match(text[end:])
        if round(val, 2) in echo and has_cur and not mk0:
            if not text[end:].startswith(" (from your question)"):
                out.append(text[last:end] + " (from your question)")
                last = end
            continue
        mk = MARKERS_AFTER.match(text[end:])
        ids = re.findall(r"F\d+", mk.group(1)) if mk else []
        pct = bool(re.match(r"\s?%", text[end : end + 3]))
        neg = raw.startswith(("-", "−"))
        fig = next(
            (
                by_id[i]
                for i in ids
                if i in by_id
                and abs(abs(by_id[i]["value"]) - val) < 0.005
                and not (neg and by_id[i]["value"] > 0)
                and _unit_ok(by_id[i], has_cur, pct, True)
            ),
            None,
        )
        if fig is None and not mk:
            fits = _candidates(figures, val, neg, has_cur, pct)
            if fits and len({_source_key(f) for f in fits}) == 1:
                fig = fits[0]
        if fig:
            used.append(fig["id"])
            if m.group("k") is None:
                out.append(text[last : m.start("num")] + fmt_value(fig))
            else:
                out.append(text[last:end])
            if mk:
                out.append(text[end : end + mk.start(1)].rstrip() + f" [{fig['id']}]")
                last = end + mk.end()
            else:
                out.append(f" [{fig['id']}]")
                last = end
            continue
        out.append(text[last:end] + " (unverified)")
        last = end
        unverified.append(raw)
    out.append(text[last:])
    return {
        "text": "".join(out),
        "unverified": unverified,
        "used": sorted(
            set(used) | (set(re.findall(r"\[(F\d+)\]", "".join(out))) & set(by_id))
        ),
    }


PLACEHOLDER = re.compile(r"\{\{\s*(?:fig:)?(F\d+)\s*\}\}")


def expand_placeholders(text: str, figures: list[dict]) -> str:
    """Replace {{F1}} / {{fig:F1}} by the figure's display value and its marker; unknown ids stay visible as (unverified).

    When the model also typed the same value next to the placeholder, the typed duplicate is removed.
    """
    by_id = {f["id"]: f for f in figures}
    text = re.sub(r"(\{\{\s*(?:fig:)?F\d+\s*\}\})\s*[(\[]\s*\1\s*[)\]]", r"\1", text)
    text = _drop_invented(text, set(by_id))
    out: list[str] = []
    pos = 0
    for m in PLACEHOLDER.finditer(text):
        fig = by_id.get(m.group(1))
        before = text[pos : m.start()]
        after_start = m.end()
        if fig:
            num = re.escape(fmt_value(fig))
            before = re.sub(
                rf"(?<![\w.'])(?:CHF\s*)?{num}(?![\d'])\s*[(\[]?\s*$", "", before
            )
            tail = re.match(
                rf"\s*[(\[]?\s*(?:CHF\s*)?{num}(?![\d'])[)\]]?", text[after_start:]
            )
            if tail:
                after_start += tail.end()
        if fig and (fig.get("unit") or "CHF") == "CHF":
            before = re.sub(r"(?:CHF|Fr\.)\s*$", "", before)
            tail = re.match(r"\s*(?:CHF|Fr\.)(?![A-Za-z])", text[after_start:])
            if tail:
                after_start += tail.end()
        elif fig and fig.get("unit") == "%":
            tail = re.match(r"\s*%", text[after_start:])
            if tail:
                after_start += tail.end()
        out.append(before)
        out.append(
            f"{fig.get('display') or fmt_value(fig)} [{fig['id']}]"
            if fig
            else "(unverified)"
        )
        pos = after_start
    out.append(text[pos:])
    return "".join(out)


ANY_PLACEHOLDER = re.compile(r"\{\{[^{}]{0,60}\}\}")
INVENTED_WITH_VALUE = re.compile(r"\{\{[^{}]{0,60}\}\}\s*\(([^()]{0,40}\d[^()]{0,40})\)")
INVENTED_IN_PARENS = re.compile(r"\s*\(\s*\{\{[^{}]{0,60}\}\}\s*\)")


def _drop_invented(text: str, known: set[str]) -> str:
    """An invented placeholder the model followed by the value itself ('{{F9}} (15.12.2026)') becomes that value, one
    alone in parentheses ('Hypothek ({{F9}})') is dropped: neither shows a number, so neither needs '(unverified)'.
    Typed numbers stay checked as usual."""

    def known_id(m: re.Match) -> bool:
        ids = re.findall(r"F\d+", m.group(0))
        return bool(ids) and all(i in known for i in ids)

    text = INVENTED_WITH_VALUE.sub(lambda m: m.group(0) if known_id(m) else m.group(1).strip(), text)
    return INVENTED_IN_PARENS.sub(lambda m: m.group(0) if known_id(m) else "", text)


def strip_unknown_placeholders(text: str) -> tuple[str, int]:
    return ANY_PLACEHOLDER.subn("(unverified)", _drop_invented(text, set()))
