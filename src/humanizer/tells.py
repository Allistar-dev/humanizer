"""Scanner for machine-writing tells.

The lexicon lives in lexicon/ai_tells.json so it can be edited without touching code. The score is a
style review heuristic. It is not an AI detector and says nothing about what any detector will report.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from .textstats import (
    EM_DASH,
    EN_DASH,
    fingerprint,
    punchline_close_rate,
    strip_dialogue,
    words,
)

WEIGHTS = {
    "dash": 2.0,
    "strong_word": 2.0,
    "mild_word": 0.6,
    "phrase": 2.5,
    "body_cliche": 2.5,
    "emotion_frame": 1.5,
    "announcer": 3.0,
    "negation_contrast": 3.0,
    "participial_tail": 2.0,
    "hedge": 2.0,
    "stock_name": 0.0,
    "markup": 2.0,
    "narration_question": 1.2,
    "triad": 0.7,
}

HINTS = {
    "dash": "Never use em or en dashes. Use a comma, a period, a colon or recast the sentence.",
    "strong_word": "Stock AI word. Replace with a plain, concrete word or cut it.",
    "mild_word": "Often decorative. Keep only if it is the exact word.",
    "phrase": "Stock phrase. Say what actually happens in plain terms.",
    "body_cliche": "Body-language cliche. Use an action specific to this character, or cut.",
    "emotion_frame": "Emotion label frame ('a wave of', 'a sense of'). Show one choice or action instead.",
    "announcer": "Announces stakes or foreshadows. Cut it and let events do the work.",
    "negation_contrast": "'Not X but Y' frame. State what it was directly.",
    "participial_tail": "Explaining tail ('..., creating a sense of'). Cut it or make it a plain fact.",
    "hedge": "Essay filler or transition. Cut or use a plain connection.",
    "stock_name": "Common AI default name. Informational only; kept unless rename_stock_names is on.",
    "markup": "Markdown or emoji inside prose. Remove unless the input format needs it.",
    "narration_question": "Rhetorical question in narration. Make it a statement unless it is a real thought.",
    "triad": "Possible group of three. Vary the count and make the items uneven.",
}

_MARKUP = re.compile(
    r"\*\*[^*\n]+\*\*|^\s{0,3}#{1,6}\s|^\s*[-*\u2022]\s+\S|[\U0001F300-\U0001FAFF\u2600-\u27bf]", re.M
)
_TRIAD = re.compile(
    r"\b[A-Za-z'-]+(?: [A-Za-z'-]+){0,2}, [A-Za-z'-]+(?: [A-Za-z'-]+){0,2},? (?:and|or) [A-Za-z'-]+(?: [A-Za-z'-]+){0,2}\b"
)


_NOT_LIST_START = frozenset("if but so that which when while as because then than though although unless".split())


def _is_triad(text: str) -> bool:
    """A real three-item list: short parallel items, none opening a subordinate clause."""
    flat = re.sub(r",?\s+(?:and|or)\s+", ", ", text)
    parts = [p.strip() for p in flat.split(",") if p.strip()]
    if len(parts) != 3:
        return False
    if any(not (1 <= len(p.split()) <= 3) for p in parts):
        return False
    return all(p.split()[0].lower() not in _NOT_LIST_START for p in parts)


@dataclass
class Finding:
    category: str
    text: str
    start: int
    end: int
    weight: float
    hint: str


def _alt(items: list[str]) -> str:
    return "|".join(re.escape(i) for i in sorted(items, key=len, reverse=True))


@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


class TellScanner:
    def __init__(self, lexicon_path: str | Path):
        lex = _load(str(lexicon_path))
        self.lex = lex
        self.rx: dict[str, re.Pattern] = {
            "strong_word": re.compile(rf"\b(?:{_alt(lex['strong_words'])})\b", re.I),
            "mild_word": re.compile(rf"\b(?:{_alt(lex['mild_words'])})\b", re.I),
            "phrase": re.compile(rf"(?<!\w)(?:{_alt(lex['phrases'])})(?!\w)", re.I),
            "stock_name": re.compile(rf"\b(?:{_alt(lex['stock_names'])})\b"),
        }
        for cat, key in (
            ("body_cliche", "body_cliches"),
            ("emotion_frame", "emotion_frames"),
            ("announcer", "announcers"),
            ("negation_contrast", "negation_contrast"),
            ("participial_tail", "participial_tails"),
            ("hedge", "hedges"),
        ):
            self.rx[cat] = re.compile("|".join(f"(?:{p})" for p in lex[key]), re.I)

    # ------------------------------------------------------------------
    def _collect(self, text: str) -> list[Finding]:
        found: list[Finding] = []

        def add(cat: str, m: re.Match, weight: float | None = None) -> None:
            found.append(
                Finding(cat, m.group(0), m.start(), m.end(), WEIGHTS[cat] if weight is None else weight, HINTS[cat])
            )

        for ch in (EM_DASH, EN_DASH):
            for m in re.finditer(re.escape(ch), text):
                add("dash", m)
        for m in re.finditer(r"(?<=\w)--(?=\w)|\s--\s", text):
            add("dash", m)
        for cat, rx in self.rx.items():
            for m in rx.finditer(text):
                add(cat, m)
        for m in _MARKUP.finditer(text):
            add("markup", m)
        for m in _TRIAD.finditer(text):
            if _is_triad(m.group(0)):
                add("triad", m)

        # rhetorical questions in narration (outside quoted speech)
        narration = strip_dialogue(text)
        if "?" in narration:
            for m in re.finditer(r"[^.!?\n]*\?", text):
                chunk = m.group(0)
                if '"' in chunk or "\u201c" in chunk or "\u201d" in chunk:
                    continue
                if chunk.strip() and chunk.strip() in narration:
                    add("narration_question", m)

        # resolve overlaps: keep the heavier finding, then the longer one
        found.sort(key=lambda f: (f.start, -f.weight, -(f.end - f.start)))
        kept: list[Finding] = []
        for f in found:
            if kept and f.start < kept[-1].end:
                prev = kept[-1]
                if (f.weight, f.end - f.start) > (prev.weight, prev.end - prev.start):
                    kept[-1] = f
                continue
            kept.append(f)
        return kept

    # ------------------------------------------------------------------
    def scan(self, text: str, max_findings: int = 250) -> dict:
        findings = self._collect(text)
        n_words = max(1, len(words(text)))
        fp = fingerprint(text)
        counts: dict[str, int] = {}
        weighted = 0.0
        examples: dict[str, list[str]] = {}
        for f in findings:
            counts[f.category] = counts.get(f.category, 0) + 1
            weighted += f.weight
            bucket = examples.setdefault(f.category, [])
            if len(bucket) < 4 and f.text.strip().lower() not in {b.lower() for b in bucket}:
                bucket.append(f.text.strip())

        density = weighted / max(n_words, 150) * 1000
        lexical = 100 * (1 - math.exp(-density / 30))

        structural = 0.0
        notes: list[str] = []
        punch = punchline_close_rate(text)
        if fp["n_sentences"] >= 8:
            gap = max(0.0, 0.60 - fp["sent_len_cv"]) / 0.60
            structural += gap * 18
            if gap > 0.25:
                notes.append("Sentence lengths are very even.")
        structural += min(8.0, punch * 12)
        if punch >= 0.35:
            notes.append("Many paragraphs end on a short punchy line.")
        run = fp["opener_run_max"]
        structural += min(6.0, max(0.0, run - 2) * 2)
        if run >= 3:
            notes.append(f"{int(run)} sentences in a row start with the same word.")
        structural += min(6.0, max(0.0, fp["simile_per_1k"] - 6) * 0.7)
        if fp["simile_per_1k"] > 8:
            notes.append("Dense similes and 'as if' comparisons.")
        if fp["n_paragraphs"] >= 5 and fp["para_len_cv"] < 0.25:
            structural += 3
            notes.append("Paragraphs are nearly the same length.")

        score = round(min(100.0, lexical * 0.8 + structural), 1)

        advice = []
        order = [
            "dash", "negation_contrast", "announcer", "phrase", "body_cliche", "participial_tail",
            "strong_word", "emotion_frame", "hedge", "narration_question", "markup", "triad",
            "mild_word", "stock_name",
        ]
        for cat in order:
            if counts.get(cat):
                advice.append(
                    {"category": cat, "count": counts[cat], "examples": examples.get(cat, []), "hint": HINTS[cat]}
                )

        return {
            "score": score,
            "density": round(density, 2),
            "words": len(words(text)),
            "counts": counts,
            "advice": advice,
            "structural_notes": notes,
            "structural": {
                "sent_len_cv": fp["sent_len_cv"],
                "punchline_close_rate": punch,
                "opener_run_max": fp["opener_run_max"],
                "simile_per_1k": fp["simile_per_1k"],
                "para_len_cv": fp["para_len_cv"],
            },
            "findings": [asdict(f) for f in findings[:max_findings]],
        }

    # ------------------------------------------------------------------
    def stock_names_in(self, text: str) -> list[str]:
        return sorted({m.group(0) for m in self.rx["stock_name"].finditer(text)})

    def fantasy_hits(self, text: str) -> int:
        fw = set(self.lex["fantasy_words"])
        count = 0
        for w in words(text.lower()):
            w = re.split(r"['\u2019]", w)[0]
            if w in fw or (w.endswith("s") and w[:-1] in fw):
                count += 1
        return count

    def tag_verbs(self) -> list[str]:
        return list(self.lex["tag_verbs"])


def has_dash(text: str) -> bool:
    return EM_DASH in text or EN_DASH in text


