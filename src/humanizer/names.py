"""Find the proper names in a text and check that a rewrite kept every one of them.

A name is a capitalised word that is not a common word, such as Kael, Valdris or Luminary. A
multi-word name is a run of them, such as "Luminary Order" or "Hall of Mirrors". A rewrite must keep
each name as often as the input used it. A name that is used many times may lose a few uses where
two sentences were merged.
"""

from __future__ import annotations

import math
import re
from typing import Iterable

from .textstats import STOPWORDS, _ABBREVIATIONS, split_sentences

_TOKEN = re.compile(r"[A-Za-z][A-Za-z'’-]*")
_CAP = r"[A-Z][A-Za-z'’-]*"
_JOINERS = "of|the|de|du|des|von|van|der|al|el|bin|ibn|la|le|di|da"
_PHRASE = re.compile(rf"{_CAP}(?:(?: (?:{_JOINERS}))* {_CAP})+")
_SKIP_BACK = " \t\"“‘'([*_"
_OPENING_QUOTES = "\"“‘"

# Up to this many uses of a name, every use must survive. Above it, 85 percent must.
EXACT_UP_TO = 6
FREQUENT_SHARE = 0.85


def _norm(tok: str) -> str:
    tok = tok.strip("'-’")
    for suffix in ("'s", "’s"):
        if tok.endswith(suffix):
            tok = tok[: -len(suffix)]
    return tok.strip("'-’")


def _is_initial(text: str, i: int) -> bool:
    """True when the word at index i starts a sentence, a line or a quotation."""
    if i > 0 and text[i - 1] in _OPENING_QUOTES:
        return True
    j = i - 1
    while j >= 0 and text[j] in _SKIP_BACK:
        j -= 1
    if j < 0 or text[j] == "\n":
        return True
    c = text[j]
    if c in "!?…":
        return True
    if c == ".":
        k = j - 1
        while k >= 0 and text[k].isalpha():
            k -= 1
        return text[k + 1 : j].lower() not in _ABBREVIATIONS
    return False


def _could_be_name(tok: str) -> bool:
    return len(tok) >= 3 and tok[0].isupper() and not tok.isupper() and tok.lower() not in STOPWORDS


def _tokens(text: str) -> list[tuple[str, int, bool]]:
    return [(_norm(m.group()), m.start(), _is_initial(text, m.start())) for m in _TOKEN.finditer(text)]


def _single_names(text: str, toks: list[tuple[str, int, bool]], extra: set[str]) -> set[str]:
    lower_seen = {t for t, _, _ in toks if t and t[0].islower()}
    mid = {t for t, _, initial in toks if not initial and _could_be_name(t)}
    names = {t for t in mid if t.lower() not in lower_seen}
    present = {t for t, _, _ in toks}
    return names | {n for n in extra if n in present and _could_be_name(n)}


def _phrases(text: str, singles: set[str]) -> set[str]:
    found: set[str] = set()
    for m in _PHRASE.finditer(text):
        words_ = [_norm(w) if w not in _JOINERS.split("|") else w for w in m.group().split(" ")]
        start = m.start()
        # Trim words from the front that are only capitalised because they start a sentence, and any
        # common word at either end.
        lead_initial = _is_initial(text, start)
        while words_ and (
            words_[0].lower() in STOPWORDS
            or (lead_initial and words_[0] not in singles)
            or words_[0] in _JOINERS.split("|")
        ):
            lead_initial = False
            words_ = words_[1:]
        while words_ and (words_[-1].lower() in STOPWORDS or words_[-1] in _JOINERS.split("|")):
            words_ = words_[:-1]
        if len(words_) >= 2 and all(w[:1].isupper() or w in _JOINERS.split("|") for w in words_):
            found.add(" ".join(words_))
    return found


def _word_pattern(name: str) -> re.Pattern[str]:
    body = r"\s+".join(re.escape(part) for part in name.split(" "))
    return re.compile(rf"(?<![A-Za-z'’-]){body}(?![A-Za-z-])")


def find_names(text: str, known: Iterable[str] = ()) -> dict[str, int]:
    """Map each name in the text to the number of times the text uses it.

    known: names to protect wherever they appear, even at the start of a sentence, such as the names
    found in the whole book or the common AI default names.
    """
    toks = _tokens(text)
    singles = _single_names(text, toks, {k for k in known if " " not in k})
    phrases = _phrases(text, singles)
    for k in known:
        if " " in k and _word_pattern(k).search(text):
            phrases.add(k)
    counts: dict[str, int] = {}
    for s in singles:
        counts[s] = sum(1 for t, _, _ in toks if t == s)
    for p in phrases:
        counts[p] = len(_word_pattern(p).findall(text))
    return {n: c for n, c in counts.items() if c > 0}


def book_names(text: str) -> list[str]:
    """The single names used across a whole book, so each part can protect them at sentence starts."""
    toks = _tokens(text)
    return sorted(_single_names(text, toks, set()))


def required_count(n: int) -> int:
    return n if n <= EXACT_UP_TO else math.ceil(n * FREQUENT_SHARE)


def count_in(text: str, name: str) -> int:
    if " " in name:
        return len(_word_pattern(name).findall(text))
    return sum(1 for t in (_norm(m.group()) for m in _TOKEN.finditer(text)) if t == name)


def protected_names(
    text: str, known: Iterable[str] = (), skip: Iterable[str] = ()
) -> dict[str, int]:
    """The names a rewrite of text must keep. skip lists names that may be changed, such as stock names."""
    skip_set = set(skip)
    out: dict[str, int] = {}
    for name, n in find_names(text, known).items():
        if name in skip_set or any(part in skip_set for part in name.split(" ")):
            continue
        out[name] = n
    return out


def check_names(
    original: str, output: str, known: Iterable[str] = (), skip: Iterable[str] = ()
) -> list[dict]:
    """Names the output lost. Each item: name, wanted, found, example (the input sentence)."""
    lost: list[dict] = []
    sentences: list[str] | None = None
    for name, n in sorted(protected_names(original, known, skip).items()):
        found = count_in(output, name)
        wanted = required_count(n)
        if found >= wanted:
            continue
        if sentences is None:
            sentences = split_sentences(original)
        pattern = _word_pattern(name)
        example = next((s for s in sentences if pattern.search(s)), "")
        lost.append({"name": name, "in_input": n, "wanted": wanted, "found": found, "example": example})
    # A single name that sits inside a lost multi-word name only needs reporting once.
    phrase_parts = {p for item in lost if " " in item["name"] for p in item["name"].split(" ")}
    lost = [item for item in lost if " " in item["name"] or item["name"] not in phrase_parts]
    lost.sort(key=lambda item: (-len(item["name"].split(" ")), item["name"]))
    return lost


def describe_lost(lost: list[dict], limit: int = 8) -> str:
    lines = []
    for item in lost[:limit]:
        ex = item["example"]
        if len(ex) > 220:
            ex = ex[:217].rstrip() + "..."
        times = "once" if item["in_input"] == 1 else f"{item['in_input']} times"
        line = f'"{item["name"]}" is used {times} in the input and {item["found"]} in your draft.'
        if ex:
            line += f' The input has: "{ex}"'
        lines.append(line)
    more = f" ({len(lost) - limit} more names are also short.)" if len(lost) > limit else ""
    return (
        "Names must stay exactly as written, every time the input uses them. Do not cut a name to shorten "
        "a sentence, and do not swap it for a pronoun or a description such as the academy or the order. "
        + " ".join(lines)
        + more
        + " Put each name back where the input has it."
    )


def names_for_prompt(names: dict[str, int], limit: int = 60) -> list[str]:
    """Names to list in the prompt: multi-word names first, then single names not already inside one."""
    multi = sorted((n for n in names if " " in n), key=lambda n: (-len(n.split(" ")), n))
    inside = {p for n in multi for p in n.split(" ")}
    single = sorted(n for n in names if " " not in n and n not in inside)
    return (multi + single)[:limit]
