"""Long texts: split at chapters, scene breaks and paragraphs, rewrite piece by piece, join again."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .textstats import split_sentences, words

_NUMWORDS = (
    "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    "seventeen|eighteen|nineteen|twenty"
)
_HEADING = re.compile(
    rf"^(?:#{{1,3}}\s+\S.*"
    rf"|(?:chapter|part|book|episode|act|scene)\s+(?:\d+|[ivxlc]+|{_NUMWORDS})\b.{{0,70}}"
    rf"|(?:prologue|epilogue|interlude|intermission)\b.{{0,70}})$",
    re.I,
)
_BREAK = re.compile(r"^(?:(?:\*|-|_|=|~|#)\s*){3,}$")
_SLUG = re.compile(r"^(?:INT|EXT|INT\.?/EXT|I/E)[. ]")


@dataclass
class Chunk:
    index: int
    heading: str
    text: str
    words: int

    def label(self) -> str:
        first = self.heading.splitlines()[0] if self.heading else ""
        return first[:40] or f"part {self.index}"


def _newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def detect_line_paragraphs(text: str) -> bool:
    """True when a file puts one paragraph on each line, with no blank lines between them.

    That is what Word's "Save as plain text" produces. It is told apart from text that is wrapped at about 70
    characters (Project Gutenberg style), where a paragraph spans many short lines and blank lines separate them.
    """
    text = _newlines(text)
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if len(lines) < 20:
        return False
    blocks = [b for b in re.split(r"\n\s*\n", text) if b.strip()]
    lengths = sorted(len(ln) for ln in lines)
    p90 = lengths[int(len(lengths) * 0.9)]
    return len(blocks) <= 0.25 * len(lines) and p90 >= 110


def _paragraphs(text: str, line_paragraphs: bool = False) -> list[str]:
    text = _newlines(text)
    if line_paragraphs:
        text = re.sub(r"\n+", "\n\n", text)
    return [p.strip("\n") for p in re.split(r"\n\s*\n", text) if p.strip()]


def _split_long(paragraph: str, limit: int) -> list[str]:
    """A single paragraph longer than the limit is cut at sentence ends."""
    pieces: list[str] = []
    cur: list[str] = []
    count = 0
    for sentence in split_sentences(paragraph):
        n = len(words(sentence))
        if cur and count + n > limit:
            pieces.append(" ".join(cur))
            cur, count = [], 0
        cur.append(sentence)
        count += n
    if cur:
        pieces.append(" ".join(cur))
    return pieces or [paragraph]


def _pack(paras: list[str], target: int, hard_max: int) -> list[tuple[str, list[str]]]:
    """Cut the paragraphs of one chapter into parts. Returns (opening line, paragraphs) for each part.

    A chapter of up to `hard_max` words stays in one part. A longer one is cut into evenly sized parts, at scene
    breaks when the current part is at least 60% full, otherwise at paragraph ends.
    """
    items: list[tuple[str, int, str]] = []
    for para in paras:
        one_line = "\n" not in para and len(para) <= 90
        if one_line and _BREAK.match(para.strip()):
            items.append((para, 0, "break"))
            continue
        n = len(words(para))
        pieces = _split_long(para, target) if n > hard_max else [para]
        for piece in pieces:
            kind = "slug" if _SLUG.match(piece.strip()) else "text"
            items.append((piece, len(words(piece)), kind))
    total = sum(w for _, w, _ in items)
    if total <= hard_max:
        return [("", [text for text, _, _ in items])] if items else []

    size = total / math.ceil(total / target)
    groups: list[tuple[str, list[str]]] = []
    lead, cur, count = "", [], 0

    def flush(next_lead: str = "") -> None:
        nonlocal lead, cur, count
        if cur:
            groups.append((lead, cur))
        lead, cur, count = next_lead, [], 0

    for text, w, kind in items:
        if kind == "break":
            if count >= size * 0.6:
                flush(text)
            else:
                cur.append(text)
            continue
        if cur and kind == "slug" and count >= size * 0.6:
            flush()
        if cur and (count + w > hard_max or count >= size):
            flush()
        cur.append(text)
        count += w
    flush()
    return groups


def split_book(text: str, target: int = 2200, hard_max: int = 3200, line_paragraphs: bool = False) -> list[Chunk]:
    """Cut a long text into parts of about `target` words.

    Chapter headings always start a new part and are kept out of the text sent to the model, so they come back
    untouched. A chapter that fits in `hard_max` words is one part. A longer chapter is cut into even parts, at a
    scene break line (* * *, ---) when the part is at least 60% full, otherwise between paragraphs. A paragraph is
    never cut unless it alone is longer than `hard_max`. With `line_paragraphs`, every line of the text is a paragraph.
    """
    sections: list[tuple[str, list[str]]] = []
    heading, cur = "", []
    for para in _paragraphs(text, line_paragraphs):
        one_line = "\n" not in para and len(para) <= 90
        if one_line and _HEADING.match(para.strip()):
            if cur or not heading:
                if cur or heading:
                    sections.append((heading, cur))
                heading, cur = para.strip(), []
            else:
                heading += "\n\n" + para.strip()
            continue
        cur.append(para)
    if cur or heading:
        sections.append((heading, cur))

    chunks: list[Chunk] = []
    for heading, paras in sections:
        groups = _pack(paras, target, hard_max)
        if not groups:
            chunks.append(Chunk(len(chunks) + 1, heading, "", 0))
            continue
        for i, (lead, texts) in enumerate(groups):
            body = "\n\n".join(texts)
            chunks.append(Chunk(len(chunks) + 1, heading if i == 0 else lead, body, len(words(body))))
    return chunks


def join_chunks(chunks: list[Chunk], texts: list[str], compact: bool = False) -> str:
    """Put headings and rewritten pieces back together, one blank line between them.

    With `compact` there are no blank lines: each paragraph sits on its own line, as in the original file.
    """
    if len(chunks) != len(texts):
        raise ValueError("chunks and texts differ in length")
    parts: list[str] = []
    for chunk, text in zip(chunks, texts):
        if chunk.heading:
            parts.append(chunk.heading)
        if text.strip():
            parts.append(text.strip())
    if compact:
        return "\n".join(re.sub(r"\n\s*\n+", "\n", p) for p in parts) + "\n"
    return "\n\n".join(parts) + "\n"


def tail_words(text: str, n: int = 110) -> str:
    """The last n words of a text, starting at a sentence boundary when one is near."""
    sentences = split_sentences(text.strip())
    out: list[str] = []
    count = 0
    for sentence in reversed(sentences):
        w = len(words(sentence))
        if out and count + w > n:
            break
        out.append(sentence)
        count += w
    return " ".join(reversed(out))


def estimate_tokens(chunks: list[Chunk], system_chars: int, per_chunk_extra: int = 3000) -> dict:
    """Very rough token counts: about 1.35 tokens per word and 4 characters per token."""
    total_words = sum(c.words for c in chunks)
    system_tokens = system_chars // 4
    n = sum(1 for c in chunks if c.text.strip())
    text_tokens = int(total_words * 1.35)
    return {
        "chunks": len(chunks),
        "words": total_words,
        "input_tokens": n * (system_tokens + per_chunk_extra) + text_tokens,
        "output_tokens": text_tokens,
    }


def fingerprint_job(chunks: list[Chunk], profile: str, strength: str, mode: str, model: str) -> str:
    h = hashlib.sha256()
    h.update(f"{profile}|{strength}|{mode}|{model}".encode())
    for c in chunks:
        h.update(c.heading.encode())
        h.update(c.text.encode())
    return h.hexdigest()[:16]


@dataclass
class JobDir:
    """Where a book job keeps its pieces so a stopped run can resume."""

    root: Path
    manifest: dict = field(default_factory=dict)

    @property
    def chunks_dir(self) -> Path:
        return self.root / "chunks"

    @property
    def out_dir(self) -> Path:
        return self.root / "out"

    def write_chunks(self, chunks: list[Chunk], extra: dict | None = None) -> None:
        self.chunks_dir.mkdir(parents=True, exist_ok=True)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for c in chunks:
            (self.chunks_dir / f"{c.index:03d}.txt").write_text(c.text, encoding="utf-8")
        self.manifest = {
            "chunks": [{"index": c.index, "heading": c.heading, "words": c.words} for c in chunks],
            **(extra or {}),
        }
        (self.root / "manifest.json").write_text(json.dumps(self.manifest, indent=2), encoding="utf-8")

    def read_manifest(self) -> dict:
        path = self.root / "manifest.json"
        if not path.is_file():
            raise FileNotFoundError(f"{path} not found. Run humanize split first.")
        self.manifest = json.loads(path.read_text(encoding="utf-8"))
        return self.manifest

    def done_path(self, index: int) -> Path:
        return self.out_dir / f"{index:03d}.txt"

    def load_chunks(self) -> list[Chunk]:
        manifest = self.read_manifest()
        chunks = []
        for entry in manifest["chunks"]:
            text_path = self.chunks_dir / f"{entry['index']:03d}.txt"
            text = text_path.read_text(encoding="utf-8") if text_path.is_file() else ""
            chunks.append(Chunk(entry["index"], entry["heading"], text, entry["words"]))
        return chunks
