"""Compare the input's fingerprint with exemplar fingerprints and turn the gap into measurable aims."""

from __future__ import annotations

import statistics

# key, label, decimals, max relative move from the input's own value (keeps the result modern, not archaic)
ROWS = [
    ("sent_len_mean", "Average sentence length (words)", 1, 0.30),
    ("sent_len_cv", "Sentence length variation (SD divided by mean)", 2, 0.80),
    ("short_rate", "Share of very short sentences (5 words or fewer)", 2, 2.0),
    ("long_rate", "Share of long sentences (30 words or more)", 2, 2.0),
    ("para_len_cv", "Paragraph length variation", 2, 0.80),
    ("comma_per_sent", "Commas per sentence", 2, 0.40),
    ("semicolon_per_1k", "Semicolons per 1000 words", 1, 1.0),
    ("ly_per_1k", "-ly adverbs per 1000 words", 1, 0.60),
    ("simile_per_1k", "Similes and 'as if' per 1000 words", 1, 0.80),
    ("filter_per_1k", "Filter words (felt, saw, noticed) per 1000 words", 1, 0.60),
    ("contraction_per_1k", "Contractions per 1000 words", 1, 1.0),
    ("tag_adverb_per_1k", "Adverbs on dialogue tags per 1000 words", 1, 1.0),
    ("said_share", "Share of 'said' among dialogue tag verbs", 2, 0.80),
    ("opener_unique_ratio", "Variety of sentence openers (1 is all different)", 2, 0.30),
    ("opener_pronoun_rate", "Sentences that open with a pronoun", 2, 0.80),
    ("avg_word_len", "Average word length (letters)", 2, 0.10),
    ("passive_per_1k", "Passive-like constructions per 1000 words", 1, 0.80),
]

DIALOGUE_KEYS = {"contraction_per_1k", "tag_adverb_per_1k", "said_share"}

# Where the instructions already pick a side, the aim may only move that way, however old the exemplars are.
DIRECTION = {
    "said_share": "up",
    "contraction_per_1k": "up",
    "simile_per_1k": "down",
    "ly_per_1k": "down",
    "filter_per_1k": "down",
    "tag_adverb_per_1k": "down",
    "avg_word_len": "down",
}

BLEND = {"light": 0.35, "medium": 0.6, "heavy": 0.85}


def aggregate(fps: list[dict[str, float]]) -> dict[str, float]:
    if not fps:
        return {}
    keys = fps[0].keys()
    return {k: statistics.fmean(fp[k] for fp in fps) for k in keys}


def _advice(key: str, ai: float, ref: float) -> str | None:
    if key == "sent_len_cv" and ai < ref * 0.85:
        return "Sentence lengths are too even. Mix very short sentences with long ones that chain several actions."
    if key == "short_rate" and ai < ref * 0.6 and ref >= 0.05:
        return "Add a few very short sentences or fragments where the moment calls for them."
    if key == "long_rate" and ai < ref * 0.5 and ref >= 0.05:
        return "Let one or two sentences run long, carrying a sequence of actions."
    if key == "para_len_cv" and ai < ref * 0.75:
        return "Vary paragraph size. Allow a one-line paragraph and a long one."
    if key == "ly_per_1k" and ai > ref * 1.5 and ai - ref > 3:
        return "Too many -ly adverbs. Use stronger verbs."
    if key == "simile_per_1k" and ai > ref * 1.5 and ai - ref > 2:
        return "Too many similes and 'as if' comparisons. Keep at most one that earns its place."
    if key == "filter_per_1k" and ai > ref * 1.4 and ai - ref > 3:
        return "Too many filter words (felt, saw, noticed). State the thing directly."
    if key == "contraction_per_1k" and ai < ref * 0.5 and ref >= 3:
        return "Use contractions, especially in speech."
    if key == "tag_adverb_per_1k" and ai > ref + 1.5:
        return "Remove adverbs from dialogue tags."
    if key == "said_share" and ai < ref - 0.2:
        return "Use 'said' (or no tag) instead of fancy dialogue verbs."
    if key == "opener_unique_ratio" and ai < ref - 0.08:
        return "Vary how sentences open."
    if key == "opener_pronoun_rate" and ai > ref + 0.15:
        return "Too many sentences start with a pronoun. Start some with the object, place, time or verb."
    if key == "avg_word_len" and ai > ref + 0.35:
        return "Words are long and abstract. Prefer short, common, concrete words."
    return None


def compare(ai_fp: dict[str, float], ref_fps: list[dict[str, float]], strength: str = "medium") -> dict:
    ref = aggregate(ref_fps)
    if not ref:
        return {"rows": [], "advice": [], "blend": BLEND.get(strength, 0.6), "reference_passages": 0}
    blend = BLEND.get(strength, 0.6)
    has_dialogue = ai_fp.get("dialogue_share", 0) > 0.04
    rows, advice = [], []
    for key, label, dp, max_move in ROWS:
        if key in DIALOGUE_KEYS and not has_dialogue:
            continue
        a, r = ai_fp.get(key, 0.0), ref.get(key, 0.0)
        aim = a + blend * (r - a)
        if a > 0:
            lo, hi = a * (1 - max_move), a * (1 + max_move)
            aim = min(max(aim, lo), hi)
        if DIRECTION.get(key) == "up":
            aim = max(aim, a)
        elif DIRECTION.get(key) == "down":
            aim = min(aim, a)
        rows.append(
            {
                "key": key,
                "label": label,
                "input": round(a, dp),
                "exemplars": round(r, dp),
                "aim": round(aim, dp),
            }
        )
        tip = _advice(key, a, r)
        if tip:
            advice.append(tip)
    return {"rows": rows, "advice": advice, "blend": blend, "reference_passages": len(ref_fps)}


def as_table(comparison: dict) -> str:
    if not comparison["rows"]:
        return "(no exemplar measurements available)"
    lines = ["measure | input | exemplars | aim", "--- | --- | --- | ---"]
    for r in comparison["rows"]:
        lines.append(f"{r['label']} | {r['input']} | {r['exemplars']} | {r['aim']}")
    if comparison["advice"]:
        lines.append("")
        lines.append("Where the input differs most:")
        lines.extend(f"- {a}" for a in comparison["advice"])
    return "\n".join(lines)
