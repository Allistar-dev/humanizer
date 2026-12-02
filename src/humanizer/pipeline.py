"""The humanize pipeline: analyze, retrieve exemplars, measure, prompt Claude, check, retry."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import style
from .bank import Bank, Hit
from .config import Settings
from .llm import LLM
from .prompts import (
    MODES,
    PROFILES,
    STRENGTHS,
    build_fix_message,
    build_user_message,
    load_instructions,
)
from .tells import TellScanner, has_dash
from .textstats import (
    EM_DASH,
    EN_DASH,
    STOPWORDS,
    fingerprint,
    keywords,
    longest_shared_run,
    split_sentences,
    words,
)

BANK_GROUPS = {
    "heroic_fantasy": ["heroic_fantasy", "epic_myth", "adventure", "fairy_tale"],
    "storytelling": ["adventure", "fairy_tale", "heroic_fantasy", "literary"],
    "screenplay": ["script", "dialogue_drama"],
    "general": ["literary", "adventure"],
}

_SLUG = re.compile(r"^\s*(?:INT\.|EXT\.|INT/EXT\.|I/E\.|EST\.)", re.I)
_TRANSITION = re.compile(r"^\s*(?:FADE IN:|FADE OUT\.|CUT TO:|DISSOLVE TO:|SMASH CUT TO:)", re.I)
_CUE = re.compile(r"^\s*[A-Z][A-Z0-9 .'\-]{1,28}(?:\s*\((?:V\.O\.|O\.S\.|O\.C\.|CONT'D)\))?\s*$")
_PREAMBLE = re.compile(
    r"^\s*(?:here(?:'s| is| are)|sure[,!.]|certainly[,!.]|of course[,!.]|below is|i've rewritten|rewritten text)", re.I
)
_POSTAMBLE = re.compile(r"(?:let me know|hope this helps|i (?:kept|removed|changed|cut|replaced))", re.I)


@dataclass
class Options:
    mode: str = "auto"
    profile: str = "default"
    strength: str = "medium"
    k: int = 5
    attempts: int = 2
    dry_run: bool = False
    rename_stock_names: bool = False
    include_prompt: bool = False
    context: str = ""

    def validate(self) -> None:
        if self.mode != "auto" and self.mode not in MODES:
            raise ValueError(f"mode must be auto or one of {MODES}")
        if self.profile not in PROFILES:
            raise ValueError(f"profile must be one of {PROFILES}")
        if self.strength not in STRENGTHS:
            raise ValueError(f"strength must be one of {STRENGTHS}")
        self.k = max(0, min(int(self.k), 10))
        self.attempts = max(1, min(int(self.attempts), 4))


def strip_dashes(text: str) -> str:
    """Last-resort guarantee for the no-dash rule."""
    text = re.sub(r"\s*[\u2014\u2013]\s*", ", ", text)
    text = re.sub(r",\s*,", ",", text)
    text = re.sub(r",\s*([.!?\"'\u201d])", r"\1", text)
    return text


def _clean_output(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^```[a-zA-Z]*\n", "", t)
    t = re.sub(r"\n```\s*$", "", t)
    lines = t.split("\n")
    if lines and _PREAMBLE.match(lines[0]) and lines[0].rstrip().endswith(":"):
        t = "\n".join(lines[1:]).lstrip()
    return t.strip()


def _proper_nouns(text: str) -> set[str]:
    names: set[str] = set()
    for s in split_sentences(text):
        toks = re.findall(r"[A-Za-z][A-Za-z'\u2019-]*", s)
        for t in toks[1:]:
            t = t.strip("'-\u2019")
            if len(t) >= 3 and t[0].isupper() and t.lower() not in STOPWORDS:
                names.add(t)
    return names


class Engine:
    def __init__(self, settings: Settings, bank: Bank | None = None, llm: LLM | None = None):
        self.settings = settings
        self.bank = bank or Bank(settings.db_path)
        self.scanner = TellScanner(settings.lexicon_path)
        self.llm = llm

    # ---- analysis ---------------------------------------------------------
    def detect_mode(self, text: str) -> str:
        lines = text.splitlines()
        slugs = sum(1 for ln in lines if _SLUG.match(ln))
        trans = sum(1 for ln in lines if _TRANSITION.match(ln))
        cues = sum(1 for ln in lines if _CUE.match(ln) and len(ln.strip()) > 2 and not _SLUG.match(ln))
        if slugs >= 1 or trans >= 1 or cues >= 3:
            return "screenplay"
        n = max(1, len(words(text)))
        fantasy = self.scanner.fantasy_hits(text)
        if (fantasy >= 4 and fantasy / n * 300 >= 3) or (fantasy >= 3 and n < 150):
            return "heroic_fantasy"
        narr = len(re.findall(r"\b(?:he|she|they|i|we|his|her|their|him|them)\b", text, re.I)) / n
        has_quotes = '"' in text or "\u201c" in text
        if narr < 0.02 and not has_quotes:
            return "general"
        return "storytelling"

    def analyze(self, text: str) -> dict:
        report = self.scanner.scan(text)
        fp = fingerprint(text)
        return {
            "mode": self.detect_mode(text),
            "fingerprint": fp,
            "tells": report,
            "keywords": keywords(text, 24),
            "stock_names": self.scanner.stock_names_in(text),
            "genre_scores": self.bank.genre_scores(text) if not self.bank.is_empty() else {},
        }

    # ---- retrieval --------------------------------------------------------
    def find_exemplars(self, text: str, mode: str, k: int) -> list[Hit]:
        if k <= 0 or self.bank.is_empty():
            return []
        available = set(self.bank.genres())
        wanted = [g for g in BANK_GROUPS.get(mode, []) if g in available]
        hits = self.bank.search(text, genres=wanted or None, k=k)
        if len(hits) < k and wanted:
            seen = {h.passage_id for h in hits}
            extra = self.bank.search(text, genres=None, k=k + len(hits))
            hits += [h for h in extra if h.passage_id not in seen][: k - len(hits)]
        if len(hits) < max(1, k // 2):
            seen = {h.passage_id for h in hits}
            hits += [h for h in self.bank.sample(wanted or None, k) if h.passage_id not in seen][: k - len(hits)]
        return hits

    # ---- checks -----------------------------------------------------------
    def run_checks(self, original: str, output: str, hits: list[Hit], before: dict, opts: Options) -> list[dict]:
        checks: list[dict] = []

        def add(name: str, ok: bool, detail: str, severity: str = "fail") -> None:
            checks.append({"name": name, "ok": ok, "severity": severity, "detail": detail})

        add("no_dashes", not has_dash(output), "Remove every em dash and en dash. Use commas, periods or colons.")

        wi, wo = len(words(original)), len(words(output))
        lo, hi = (0.50, 1.20) if opts.profile == "plain" else (0.70, 1.30)
        if opts.strength == "light":
            lo, hi = max(lo, 0.80), min(hi, 1.20)
        ratio = wo / wi if wi else 1.0
        add("length", lo <= ratio <= hi, f"Length changed to {ratio:.0%} of the input. Keep it between {lo:.0%} and {hi:.0%}.")

        need = _proper_nouns(original)
        stock = set(self.scanner.stock_names_in(original))
        need = (need - stock) if opts.rename_stock_names else (need | stock)
        out_tokens = set(re.findall(r"[A-Za-z][A-Za-z'\u2019-]*", output))
        missing = sorted(n for n in need if n not in out_tokens)
        miss_ratio = len(missing) / len(need) if need else 0.0
        add(
            "names_kept",
            miss_ratio <= 0.15,
            f"These names or capitalised terms from the input are missing: {', '.join(missing[:12])}. Restore them.",
        )

        in_markup = bool(re.search(r"\*\*|^#{1,6}\s|^\s*[-*]\s", original, re.M))
        out_markup = bool(re.search(r"\*\*|^#{1,6}\s|^\s*[-*]\s", output, re.M))
        add("no_new_markup", in_markup or not out_markup, "Remove markdown that the input did not have.")

        first = output.strip().split("\n", 1)[0]
        last = output.strip().rsplit("\n", 1)[-1]
        add(
            "bare_output",
            not (_PREAMBLE.match(first) or (_POSTAMBLE.search(last) and len(last.split()) < 30)),
            "Output only the rewritten text, with no introduction or closing remark.",
        )

        worst, who = 0, ""
        for h in hits:
            run = longest_shared_run(output, h.text, start_n=7)
            if run > worst:
                worst, who = run, h.title
        add("no_copying", worst < 7, f"A run of {worst} words matches an exemplar from {who}. Rephrase it.")

        after = self.scanner.scan(output)
        b = before["score"]
        if b >= 15:
            add(
                "tells_reduced",
                after["score"] < b,
                f"The tell score did not drop (before {b}, after {after['score']}). Remove more of the flagged patterns.",
            )
        fp_a = fingerprint(output)
        if fp_a["n_sentences"] >= 8:
            add(
                "rhythm",
                fp_a["sent_len_cv"] >= 0.45,
                "Sentence lengths are still too even. Mix very short and long sentences.",
                severity="warn",
            )
        return checks

    # ---- main entry -------------------------------------------------------
    def humanize(self, text: str, opts: Options | None = None) -> dict:
        opts = opts or Options()
        opts.validate()
        text = text.strip()
        if not text:
            raise ValueError("text is empty")
        if len(text) > self.settings.max_input_chars:
            raise ValueError(f"text is longer than {self.settings.max_input_chars} characters")

        mode = self.detect_mode(text) if opts.mode == "auto" else opts.mode
        fp_before = fingerprint(text)
        before = self.scanner.scan(text)
        hits = self.find_exemplars(text, mode, opts.k)
        comparison = style.compare(fp_before, [fingerprint(h.text) for h in hits], opts.strength)
        stock = self.scanner.stock_names_in(text)
        system = load_instructions(self.settings, mode, opts.profile)
        user = build_user_message(
            text, mode, opts.profile, opts.strength, before, comparison, hits,
            rename_stock_names=opts.rename_stock_names, stock_names=stock, context=opts.context,
        )

        result: dict = {
            "mode": mode,
            "profile": opts.profile,
            "strength": opts.strength,
            "genre_scores": self.bank.genre_scores(text) if not self.bank.is_empty() else {},
            "before": {"score": before["score"], "counts": before["counts"], "fingerprint": fp_before},
            "comparison": comparison,
            "exemplars": [h.public() for h in hits],
            "output": None,
            "after": None,
            "checks": [],
            "attempts": 0,
        }
        if opts.dry_run or self.llm is None:
            result["status"] = "prompt_only"
            result["prompt"] = {"system": system, "user": user}
            return result

        words_in = len(words(text))
        max_tokens = min(self.settings.max_output_tokens, max(1500, int(words_in * 1.9) + 600))
        messages = [{"role": "user", "content": user}]
        best: tuple[int, float, str, list[dict]] | None = None
        attempts = 0
        for attempts in range(1, opts.attempts + 1):
            draft = _clean_output(self.llm.complete(system, messages, max_tokens, self.settings.temperature))
            checks = self.run_checks(text, draft, hits, before, opts)
            fails = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
            score = self.scanner.scan(draft)["score"]
            if best is None or (len(fails), score) < (best[0], best[1]):
                best = (len(fails), score, draft, checks)
            if not fails:
                break
            messages = messages + [
                {"role": "assistant", "content": draft},
                {"role": "user", "content": build_fix_message([c["detail"] for c in fails])},
            ]

        assert best is not None
        _, _, final, checks = best
        if has_dash(final):
            final = strip_dashes(final)
            checks = [c for c in checks if c["name"] != "no_dashes"] + [
                {"name": "no_dashes", "ok": True, "severity": "fail", "detail": "Dashes were removed automatically."}
            ]
        after = self.scanner.scan(final)
        fp_after = fingerprint(final)
        result.update(
            {
                "status": "rewritten",
                "output": final,
                "attempts": attempts,
                "checks": checks,
                "after": {"score": after["score"], "counts": after["counts"], "fingerprint": fp_after},
            }
        )
        if opts.include_prompt:
            result["prompt"] = {"system": system, "user": user}
        return result


__all__ = ["Engine", "Options", "strip_dashes", "EM_DASH", "EN_DASH"]
