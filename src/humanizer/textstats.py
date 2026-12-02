"""Tokenizing and style fingerprints. Pure Python, no third party dependencies."""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter

EM_DASH = "\u2014"
EN_DASH = "\u2013"

WORD_RE = re.compile(r"[A-Za-z]+(?:['\u2019][A-Za-z]+)*")

STOPWORDS = frozenset(
    """a about above after again against all am an and any are aren't as at be because been before being
    below between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down
    during each few for from further had hadn't has hasn't have haven't having he he'd he'll he's her here
    here's hers herself him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself
    let's me more most mustn't my myself no nor not of off on once only or other ought our ours ourselves out
    over own same shan't she she'd she'll she's should shouldn't so some such than that that's the their
    theirs them themselves then there there's these they they'd they'll they're they've this those through
    to too under until up very was wasn't we we'd we'll we're we've were weren't what what's when when's
    where where's which while who who's whom why why's with won't would wouldn't you you'd you'll you're
    you've your yours yourself yourselves said say says went came come got get one two upon unto
    thou thee thy thine hath doth shall will may might must also just now still even ever yet like""".split()
)

_ABBREVIATIONS = frozenset(
    "mr mrs ms dr st sr jr prof sir lord lady capt col gen lt sgt vs etc no mt fig vol ch cf viz".split()
)

_TAG_VERBS = (
    "said|asked|replied|whispered|murmured|muttered|exclaimed|declared|cried|shouted|snapped|growled|"
    "sighed|breathed|hissed|called|answered|added|continued|remarked|retorted|stated|announced|mumbled|"
    "yelled|quipped|uttered|proclaimed|intoned|demanded|inquired|responded|stammered|gasped|says|asks|"
    "replies|whispers|cries"
)
_TAG_AFTER_QUOTE = re.compile(
    rf"^(?:[A-Z][a-z]+|he|she|they|I|we|it|the [a-z]+)\s+(?:{_TAG_VERBS})\b|^(?:{_TAG_VERBS})\s+[A-Z]"
)

_BOUNDARY = re.compile(r"[.!?\u2026]+[\"'\u201d\u2019)\]]*\s+")
_DQUOTE = re.compile(r"[\"\u201c][^\"\u201d\n]+[\"\u201d]")
_SQUOTE = re.compile(r"(?<![A-Za-z])['\u2018][^'\u2019\n]{3,}?[,.!?]['\u2019](?![A-Za-z])")

_CONTRACTION = re.compile(
    r"\b(?:\w+n['\u2019]t|\w+['\u2019](?:ll|re|ve|d|m)|(?:it|that|he|she|there|what|let|who|here)['\u2019]s)\b",
    re.I,
)
_SIMILE = re.compile(r"\blike (?:a|an|the|some|two|three)\b|\bas if\b|\bas though\b|\bas \w+ as\b", re.I)
_FILTER = re.compile(
    r"\b(?:felt|saw|noticed|realized|realised|watched|heard|wondered|could see|could hear|seemed|appeared|knew)\b",
    re.I,
)
_PASSIVE = re.compile(r"\b(?:was|were|been|being|is|are|be)\s+(?:\w+ly\s+)?\w+(?:ed|en)\b", re.I)
_TAG_ADVERB = re.compile(rf"\b(?:{_TAG_VERBS})\s+\w{{3,}}ly\b", re.I)
_TAG_ANY = re.compile(rf"\b(?:{_TAG_VERBS})\b", re.I)
_LY_STOP = frozenset(
    "only family early lonely likely lovely holy ugly belly silly bully rely reply apply supply fly july ally "
    "jelly assembly italy daily friendly lively deadly elderly orderly monthly weekly yearly hourly "
    "butterfly anomaly".split()
)


def normalize_quotes(text: str) -> str:
    return (
        text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    )


def split_paragraphs(text: str) -> list[str]:
    parts = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    return [p.strip() for p in parts if p.strip()]


def split_sentences(text: str) -> list[str]:
    """Rule based sentence splitter that copes with dialogue and common abbreviations."""
    out: list[str] = []
    for para in split_paragraphs(text):
        para = re.sub(r"\s+", " ", para)
        start = 0
        for m in _BOUNDARY.finditer(para):
            end = m.end()
            head = para[start : m.start()]
            tail = para[end:]
            if not tail:
                continue
            terminal = m.group(0).strip()
            # next sentence must start like a sentence
            nxt = tail.lstrip("\"'\u201c\u2018([")
            if not nxt or not (nxt[0].isupper() or nxt[0].isdigit()):
                continue
            # abbreviations and initials
            if terminal.startswith(".") and not terminal.startswith(".."):
                last = re.findall(r"([A-Za-z]+)$", head)
                if last:
                    token = last[0]
                    if token.lower() in _ABBREVIATIONS or (len(token) == 1 and token.isupper()):
                        continue
            # a closing quote followed by a speech tag stays in the same sentence
            if re.search(r"[!?]+[\"'\u201d\u2019]", terminal) or re.search(r"\.[\"\u201d]", terminal):
                if _TAG_AFTER_QUOTE.match(tail):
                    continue
            out.append(para[start:end].strip())
            start = end
        rest = para[start:].strip()
        if rest:
            out.append(rest)
    return out


def words(text: str) -> list[str]:
    return WORD_RE.findall(text)


def content_words(text: str) -> list[str]:
    out = []
    for w in words(text.lower()):
        w = w.replace("\u2019", "'")
        if len(w) >= 3 and w not in STOPWORDS and not w.endswith("'s"):
            out.append(w)
    return out


def top_terms(text: str, n: int = 24) -> list[tuple[str, int]]:
    """Most frequent alphabetic content words with their counts. Ties: longer word first, then alphabetical."""
    counts = Counter(w for w in content_words(text) if re.fullmatch(r"[a-z]+", w))
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    return ranked[:n]


def keywords(text: str, n: int = 24) -> list[str]:
    return [w for w, _ in top_terms(text, n)]


def strip_dialogue(text: str) -> str:
    """Remove quoted speech so narration can be measured on its own."""
    t = _DQUOTE.sub(" ", text)
    return _SQUOTE.sub(" ", t)


def dialogue_share(text: str) -> float:
    total = len(text)
    if total == 0:
        return 0.0
    spans = list(_DQUOTE.finditer(text))
    if not spans:
        spans = list(_SQUOTE.finditer(text))
    return round(sum(m.end() - m.start() for m in spans) / total, 3)


def _mattr(tokens: list[str], window: int = 100) -> float:
    if not tokens:
        return 0.0
    if len(tokens) <= window:
        return len(set(tokens)) / len(tokens)
    step = max(1, window // 4)
    ratios = [len(set(tokens[i : i + window])) / window for i in range(0, len(tokens) - window + 1, step)]
    return sum(ratios) / len(ratios)


def _opener(sentence: str) -> str:
    m = re.match(r"[\"'\u201c\u2018(\[\s]*([A-Za-z']+)", sentence)
    return m.group(1).lower() if m else ""


_PRONOUNS = frozenset("he she they i we it you".split())
_ARTICLES = frozenset("the a an".split())
_CONJ = frozenset("and but or so yet for nor".split())


def _rate(count: int, n_words: int, per: int = 1000) -> float:
    return round(count / n_words * per, 3) if n_words else 0.0


def fingerprint(text: str) -> dict[str, float]:
    """Numeric style fingerprint of a passage. All values are plain floats."""
    paras = split_paragraphs(text)
    sents = split_sentences(text)
    toks = words(text)
    low = [t.lower().replace("\u2019", "'") for t in toks]
    n_words = len(toks)
    lens = [len(words(s)) for s in sents] or [0]
    lens_nz = [n for n in lens if n > 0] or [0]
    mean_len = statistics.fmean(lens_nz)
    sd_len = statistics.pstdev(lens_nz) if len(lens_nz) > 1 else 0.0
    para_lens = [len(words(p)) for p in paras] or [0]
    para_mean = statistics.fmean(para_lens)
    para_sd = statistics.pstdev(para_lens) if len(para_lens) > 1 else 0.0

    openers = [_opener(s) for s in sents]
    openers = [o for o in openers if o]
    n_open = len(openers) or 1
    top_open = Counter(openers).most_common(1)[0][1] if openers else 0
    run = best = 1 if openers else 0
    for a, b in zip(openers, openers[1:]):
        run = run + 1 if a == b else 1
        best = max(best, run)

    ly = sum(1 for w in low if w.endswith("ly") and len(w) > 4 and w not in _LY_STOP)
    commas = text.count(",")
    nsent = max(1, len(sents))

    fp = {
        "n_words": float(n_words),
        "n_sentences": float(len(sents)),
        "n_paragraphs": float(len(paras)),
        "sent_len_mean": round(mean_len, 2),
        "sent_len_sd": round(sd_len, 2),
        "sent_len_cv": round(sd_len / mean_len, 3) if mean_len else 0.0,
        "short_rate": round(sum(1 for n in lens_nz if n <= 5) / len(lens_nz), 3),
        "long_rate": round(sum(1 for n in lens_nz if n >= 30) / len(lens_nz), 3),
        "para_len_mean": round(para_mean, 1),
        "para_len_cv": round(para_sd / para_mean, 3) if para_mean else 0.0,
        "mattr": round(_mattr(low), 3),
        "avg_word_len": round(sum(len(t) for t in toks) / n_words, 3) if n_words else 0.0,
        "comma_per_sent": round(commas / nsent, 3),
        "semicolon_per_1k": _rate(text.count(";"), n_words),
        "colon_per_1k": _rate(text.count(":"), n_words),
        "excl_per_1k": _rate(text.count("!"), n_words),
        "question_per_1k": _rate(text.count("?"), n_words),
        "dash_per_1k": _rate(text.count(EM_DASH) + text.count(EN_DASH) + text.count("--"), n_words),
        "paren_per_1k": _rate(text.count("("), n_words),
        "dialogue_share": dialogue_share(text),
        "ly_per_1k": _rate(ly, n_words),
        "contraction_per_1k": _rate(len(_CONTRACTION.findall(text)), n_words),
        "simile_per_1k": _rate(len(_SIMILE.findall(text)), n_words),
        "filter_per_1k": _rate(len(_FILTER.findall(text)), n_words),
        "passive_per_1k": _rate(len(_PASSIVE.findall(text)), n_words),
        "tag_adverb_per_1k": _rate(len(_TAG_ADVERB.findall(text)), n_words),
        "said_share": round(
            len(re.findall(r"\bsaid\b", text, re.I)) / max(1, len(_TAG_ANY.findall(text))), 3
        ),
        "opener_unique_ratio": round(len(set(openers)) / n_open, 3),
        "opener_top_share": round(top_open / n_open, 3),
        "opener_pronoun_rate": round(sum(1 for o in openers if o in _PRONOUNS) / n_open, 3),
        "opener_article_rate": round(sum(1 for o in openers if o in _ARTICLES) / n_open, 3),
        "opener_conj_rate": round(sum(1 for o in openers if o in _CONJ) / n_open, 3),
        "opener_run_max": float(best),
    }
    return fp


def punchline_close_rate(text: str) -> float:
    """Share of multi-sentence paragraphs whose last sentence is much shorter than the rest."""
    hits = total = 0
    for para in split_paragraphs(text):
        sents = split_sentences(para)
        if len(sents) < 3:
            continue
        lens = [len(words(s)) for s in sents]
        body = statistics.fmean(lens[:-1])
        total += 1
        if lens[-1] <= 8 and lens[-1] <= 0.45 * body:
            hits += 1
    return round(hits / total, 3) if total else 0.0


def light_features(text: str) -> tuple[float, float]:
    """Cheap per-passage features stored in the bank: (dialogue_share, mean sentence length)."""
    sents = split_sentences(text)
    lens = [len(words(s)) for s in sents] or [0]
    return dialogue_share(text), round(statistics.fmean(lens), 2)


def ngrams(tokens: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)} if len(tokens) >= n else set()


def longest_shared_run(a: str, b: str, start_n: int = 5, cap: int = 12) -> int:
    """Length of the longest run of identical consecutive words in a and b, up to cap (0 if under start_n)."""
    ta = [t.lower() for t in words(a)]
    tb = [t.lower() for t in words(b)]
    if len(ta) < start_n or len(tb) < start_n:
        return 0
    base = ngrams(tb, start_n)
    best = 0
    for i in range(len(ta) - start_n + 1):
        if tuple(ta[i : i + start_n]) in base:
            n = start_n
            # extend greedily
            while n < cap and i + n < len(ta) and _contains(tb, ta[i : i + n + 1]):
                n += 1
            best = max(best, n)
            if best >= cap:
                break
    return best


def _contains(hay: list[str], needle: list[str]) -> bool:
    m = len(needle)
    first = needle[0]
    for i, w in enumerate(hay):
        if w == first and hay[i : i + m] == needle:
            return True
    return False


def log_scale(x: float) -> float:
    return math.log1p(max(0.0, x))
