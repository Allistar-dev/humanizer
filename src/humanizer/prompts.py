"""Assemble the instruction set and the per-request message."""

from __future__ import annotations

from pathlib import Path

from .bank import Hit
from .config import Settings
from .style import as_table
from .textstats import words

MODES = ("heroic_fantasy", "storytelling", "screenplay", "general")
PROFILES = ("default", "plain", "lyrical")
STRENGTHS = ("light", "medium", "heavy")

MODULE_FILES = {
    "heroic_fantasy": ["storytelling.md", "heroic_fantasy.md"],
    "storytelling": ["storytelling.md"],
    "screenplay": ["screenplay.md"],
    "general": ["general.md"],
}

PROJECT_HEADER = """# Humanizer for Claude Projects

Paste this whole file into the custom instructions of a Claude Project. Then paste AI-written text into the chat.

How to use it in chat:
- Say the kind of text if you know it: heroic fantasy, storytelling, screenplay or general. If you do not say, infer it.
- Say the strength if you want one: light, medium or heavy. The default is medium.
- Say the profile if you want one: plain or lyrical. The default is none.
- If you paste exemplar passages, treat them as the exemplars described in section 4. If you do not, there are no style measurements or exemplars in this chat, so rely on sections 3 and 5.
- Always reply with the rewritten text only.

"""


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def load_instructions(settings: Settings, mode: str, profile: str = "default") -> str:
    base = settings.instructions_dir
    parts = [_read(base / "core.md")]
    for name in MODULE_FILES.get(mode, MODULE_FILES["storytelling"]):
        parts.append(_read(base / "modules" / name))
    if profile and profile != "default":
        p = base / "profiles" / f"{profile}.md"
        if p.exists():
            parts.append(_read(p))
    return "\n\n---\n\n".join(parts)


def assemble_claude_project(settings: Settings) -> str:
    base = settings.instructions_dir
    parts = [PROJECT_HEADER.rstrip(), _read(base / "core.md")]
    for name in ("storytelling.md", "heroic_fantasy.md", "screenplay.md", "general.md"):
        parts.append(_read(base / "modules" / name))
    for p in sorted((base / "profiles").glob("*.md")):
        parts.append(_read(p))
    return "\n\n---\n\n".join(parts) + "\n"


def _clip(text: str, max_words: int) -> str:
    toks = text.split()
    if len(toks) <= max_words:
        return text
    return " ".join(toks[:max_words]) + " ..."


def format_exemplars(hits: list[Hit], max_words_each: int = 230, max_total: int = 1100) -> str:
    if not hits:
        return "<exemplars>\n(none available)\n</exemplars>"
    blocks, used = [], 0
    for i, h in enumerate(hits, 1):
        remaining = max_total - used
        if remaining < 60:
            break
        snippet = _clip(h.text, min(max_words_each, remaining))
        used += len(words(snippet))
        blocks.append(
            f'<exemplar n="{i}" source="{h.title}, {h.author}" genre="{h.genre}" '
            f'matched_terms="{", ".join(h.matched[:8])}">\n{snippet}\n</exemplar>'
        )
    return "<exemplars>\n" + "\n".join(blocks) + "\n</exemplars>"


def format_tell_report(report: dict) -> str:
    if not report["advice"] and not report["structural_notes"]:
        return "No strong tells found by the scanner. Check rhythm and specificity by eye."
    lines = [f"Scanner style score: {report['score']} out of 100 (higher means more machine-like)."]
    for a in report["advice"]:
        ex = "; ".join(f'"{e}"' for e in a["examples"][:3])
        lines.append(f"- {a['category']} x{a['count']} ({ex}). {a['hint']}")
    for n in report["structural_notes"]:
        lines.append(f"- structure: {n}")
    return "\n".join(lines)


def build_user_message(
    text: str,
    mode: str,
    profile: str,
    strength: str,
    report: dict,
    comparison: dict,
    hits: list[Hit],
    rename_stock_names: bool = False,
    stock_names: list[str] | None = None,
    names: list[str] | None = None,
    context: str = "",
) -> str:
    notes = [
        f"mode: {mode}",
        f"profile: {profile}",
        f"strength: {strength}",
        f"rename_stock_names: {'on' if rename_stock_names else 'off'}",
    ]
    if stock_names and not rename_stock_names and not names:
        notes.append("names to keep as written: " + ", ".join(stock_names))
    task = (
        "<task>\n"
        + "\n".join(notes)
        + "\nRewrite the text in <input_text> following your instructions. "
        "Use the exemplars for rhythm and habits only. Return only the rewritten text.\n"
        + (
            "This text continues straight on from <previous_passage>, which is already rewritten. "
            "Do not repeat or rewrite it. Keep the voice, tense, point of view and every name consistent with it.\n"
            if context
            else ""
        )
        + "</task>"
    )
    keep = (
        [
            "<names_to_keep>\n"
            + ", ".join(names)
            + "\nEach of these stays exactly as written, in every place the input uses it. Do not cut one, "
            "shorten it, turn it into a pronoun, or replace it with a description such as the academy or the order.\n"
            "</names_to_keep>"
        ]
        if names
        else []
    )
    previous = [f"<previous_passage>\n{context.strip()}\n</previous_passage>"] if context else []
    return "\n\n".join(
        [
            format_exemplars(hits),
            *previous,
            *keep,
            f"<input_text>\n{text.strip()}\n</input_text>",
            task,
            f"<tell_report>\n{format_tell_report(report)}\n</tell_report>",
            f"<style_measurements>\n{as_table(comparison)}\n</style_measurements>",
        ]
    )


def build_fix_message(problems: list[str]) -> str:
    bullet = "\n".join(f"- {p}" for p in problems)
    return (
        "Your draft failed these checks:\n"
        f"{bullet}\n\n"
        "Revise your draft to fix them. Keep everything else that was right. "
        "Return only the full revised text, with nothing before or after it."
    )
