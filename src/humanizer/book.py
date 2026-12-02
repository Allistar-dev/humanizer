"""Long texts: split at chapters, scene breaks and paragraphs, rewrite piece by piece, join again."""

from __future__ import annotations

import hashlib
import json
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


def _paragraphs(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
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


def split_book(text: str, target: int = 2200, hard_max: int = 3200) -> list[Chunk]:
    """Cut a long text into chunks of about `target` words.

    Chapter headings always start a new chunk and are kept out of the text sent to the model, so they come back
    untouched. Scene break lines (* * *, ---) start a new chunk when the current one is at least 60% full.
    Paragraphs are never cut, except one that alone is longer than `hard_max`.
    """
    chunks: list[Chunk] = []
    cur: list[str] = []
    count = 0
    heading = ""

    def flush() -> None:
        nonlocal cur, count, heading
        if cur or heading:
            chunks.append(Chunk(len(chunks) + 1, heading, "\n\n".join(cur), count))
        cur, count, heading = [], 0, ""

    for para in _paragraphs(text):
        one_line = "\n" not in para and len(para) <= 90
        if one_line and _HEADING.match(para.strip()):
            if cur or not heading:
                flush()
                heading = para.strip()
            else:
                heading += "\n\n" + para.strip()
            continue
        if one_line and _BREAK.match(para.strip()):
            if count >= target * 0.6:
                flush()
                heading = para.strip()
            else:
                cur.append(para)
            continue
        if cur and _SLUG.match(para.strip()) and count >= target * 0.6:
            flush()
        pieces = _split_long(para, hard_max) if len(words(para)) > hard_max else [para]
        for piece in pieces:
            w = len(words(piece))
            if cur and (count + w > hard_max or count >= target):
                flush()
            cur.append(piece)
            count += w
    flush()
    return chunks


def join_chunks(chunks: list[Chunk], texts: list[str]) -> str:
    """Put headings and rewritten pieces back together, one blank line between them."""
    if len(chunks) != len(texts):
        raise ValueError("chunks and texts differ in length")
    parts: list[str] = []
    for chunk, text in zip(chunks, texts):
        if chunk.heading:
            parts.append(chunk.heading)
        if text.strip():
            parts.append(text.strip())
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
