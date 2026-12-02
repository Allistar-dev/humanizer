"""Download free texts for the bank and clean them.

Two sources:
  starter    a zip of eighteen public domain Project Gutenberg texts hosted on GitHub by the NLTK project.
             One request, no crawling. Good for a first working bank.
  gutenberg  the book list in corpus/sources.json, fetched one at a time with a delay.

Project Gutenberg asks that automated tools be gentle and recommends mirrors for bulk use. Set
GUTENBERG_MIRROR to a mirror you trust, keep the delay, or download books in a browser and drop the .txt
files into data/raw/<genre>/ then run 'humanize ingest'.
"""

from __future__ import annotations

import io
import json
import re
import time
import zipfile
from pathlib import Path

import requests

from .config import Settings

START_RE = re.compile(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", re.I | re.S)
END_RE = re.compile(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK", re.I)

URL_TEMPLATES = (
    "{mirror}/cache/epub/{id}/pg{id}.txt",
    "{mirror}/ebooks/{id}.txt.utf-8",
    "{mirror}/files/{id}/{id}-0.txt",
)


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:80] or "untitled"


def clean_text(raw: str, kind: str = "prose") -> str:
    """Strip Gutenberg boilerplate, unwrap hard-wrapped lines, drop verse blocks and editorial brackets."""
    text = raw.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    m = START_RE.search(text)
    if m:
        text = text[m.end():]
    e = END_RE.search(text)
    if e:
        text = text[: e.start()]
    text = re.sub(r"^\s*\[[^\]\n]{0,160}\]\s*\n", "", text, count=1)  # leading bracketed title line
    text = re.sub(r"\[Illustration[^\]]*\]", " ", text, flags=re.I)
    text = re.sub(r"\[\s*Footnote[^\]]*\]", " ", text, flags=re.I)
    text = re.sub(r"(?<=\w)_(?=\w)", "_", text)
    text = re.sub(r"(?<![A-Za-z0-9])_([^_\n]{1,80})_(?![A-Za-z0-9])", r"\1", text)  # _italics_
    # keep the bank free of the dash tell: a dash after punctuation becomes a space, otherwise a comma
    text = re.sub(r"(?<=[.!?,;:])[ \t]*(?:\u2014|\u2013|--)[ \t]*", " ", text)
    text = re.sub(r"[ \t]*(?:\u2014|\u2013|--)[ \t]*", ", ", text)
    paragraphs = re.split(r"\n\s*\n", text)
    out: list[str] = []
    for p in paragraphs:
        lines = [ln.strip() for ln in p.split("\n") if ln.strip()]
        if not lines:
            continue
        if kind == "prose" and len(lines) >= 3:
            short = sum(1 for ln in lines if len(ln) < 48)
            if short / len(lines) > 0.8:  # verse or a list, not prose
                continue
        joined = re.sub(r"\s+", " ", " ".join(lines))
        out.append(joined)
    return "\n\n".join(out)


def _session(settings: Settings) -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = f"humanizer-bank/0.1 (personal study; {settings.contact})"
    return s


def _write(raw_dir: Path, genre: str, slug: str, text: str, meta: dict) -> Path:
    folder = raw_dir / genre
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slug}.txt"
    path.write_text(text, encoding="utf-8")
    path.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def fetch_starter(settings: Settings, session: requests.Session | None = None) -> list[Path]:
    manifest = json.loads(settings.manifest_path.read_text(encoding="utf-8"))["starter"]
    session = session or _session(settings)
    cache = settings.raw_dir / "_cache"
    cache.mkdir(parents=True, exist_ok=True)
    zpath = cache / "gutenberg-starter.zip"
    if not zpath.exists():
        resp = session.get(manifest["url"], timeout=120)
        resp.raise_for_status()
        zpath.write_bytes(resp.content)
    written: list[Path] = []
    with zipfile.ZipFile(zpath) as zf:
        names = set(zf.namelist())
        for member, meta in manifest["files"].items():
            if member not in names:  # read only exact, expected members; never extract the archive
                continue
            raw = zf.read(member).decode("utf-8", "replace")
            text = clean_text(raw, kind=meta["kind"])
            info = {**meta, "source": "NLTK Gutenberg sample", "license": manifest["license"], "url": manifest["url"]}
            written.append(_write(settings.raw_dir, meta["genre"], slugify(meta["title"]), text, info))
    return written


def _header_title(raw: str) -> str:
    m = re.search(r"^\s*Title:\s*(.+?)\s*$", raw, re.M)
    return m.group(1) if m else ""


def fetch_gutenberg(
    settings: Settings,
    ids: list[int] | None = None,
    delay: float = 5.0,
    limit: int | None = None,
    log=print,
    session: requests.Session | None = None,
) -> list[Path]:
    manifest = json.loads(settings.manifest_path.read_text(encoding="utf-8"))["gutenberg"]
    books = [b for b in manifest["books"] if not ids or b["id"] in ids]
    if limit:
        books = books[:limit]
    session = session or _session(settings)
    written: list[Path] = []
    for i, book in enumerate(books):
        target = settings.raw_dir / book["genre"] / f"{slugify(book['title'])}.txt"
        if target.exists():
            log(f"have   {book['title']}")
            continue
        raw = None
        for tpl in URL_TEMPLATES:
            url = tpl.format(mirror=settings.gutenberg_mirror, id=book["id"])
            try:
                resp = session.get(url, timeout=60)
            except requests.RequestException as exc:
                log(f"error  {book['title']}: {exc}")
                break
            if resp.status_code == 200 and len(resp.content) > 2000:
                raw = resp.content.decode("utf-8", "replace")
                break
            if resp.status_code in (403, 429):
                log(f"blocked ({resp.status_code}) at {url}. Stop here and use a mirror or manual download.")
                return written
            if 500 <= resp.status_code < 600:
                log(
                    f"Project Gutenberg returned {resp.status_code} (server unavailable). "
                    "Nothing was changed. Try again later."
                )
                return written
        if raw is None:
            log(f"miss   {book['title']} (id {book['id']})")
            if i < len(books) - 1:
                time.sleep(delay)
            continue
        header = _header_title(raw)
        if book.get("expect") and book["expect"].lower() not in header.lower():
            log(f"skip   id {book['id']}: header says {header!r}, expected {book['expect']!r}")
            continue
        text = clean_text(raw, kind=book["kind"])
        meta = {
            "title": book["title"], "author": book["author"], "genre": book["genre"], "kind": book["kind"],
            "source": "Project Gutenberg", "license": manifest["license"], "url": url,
            "gutenberg_id": book["id"],
        }
        written.append(_write(settings.raw_dir, book["genre"], slugify(book["title"]), text, meta))
        log(f"saved  {book['title']}")
        if i < len(books) - 1:
            time.sleep(delay)
    return written


def zip_bytes_for_tests(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()
