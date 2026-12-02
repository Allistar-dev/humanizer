"""The lexical bank: a SQLite database of human-written passages with full text search.

Retrieval is lexical. The input's content words become an FTS5 query with Porter stemming, passages are
ranked with BM25, then re-ranked by how close their mode (dialogue share, sentence length) is to the input.
A per-genre word-count table (the lexicon) supports genre detection with a smoothed naive Bayes score.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from .textstats import (
    STOPWORDS,
    content_words,
    light_features,
    split_paragraphs,
    split_sentences,
    top_terms,
    words,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs(
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    genre TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'prose',
    source TEXT,
    license TEXT,
    url TEXT,
    sha1 TEXT,
    n_words INTEGER NOT NULL DEFAULT 0,
    n_passages INTEGER NOT NULL DEFAULT 0,
    added_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(title, author)
);
CREATE TABLE IF NOT EXISTS passages(
    id INTEGER PRIMARY KEY,
    doc_id INTEGER NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    text TEXT NOT NULL,
    n_words INTEGER NOT NULL,
    dialogue REAL NOT NULL DEFAULT 0,
    sent_len REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS passages_doc ON passages(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(
    text, content='passages', content_rowid='id', tokenize='porter unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS doc_lexicon(
    doc_id INTEGER NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
    word TEXT NOT NULL,
    n INTEGER NOT NULL,
    PRIMARY KEY(doc_id, word)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS lexicon(
    genre TEXT NOT NULL,
    word TEXT NOT NULL,
    n INTEGER NOT NULL,
    PRIMARY KEY(genre, word)
) WITHOUT ROWID;
"""

TARGET_WORDS = 180
MIN_WORDS = 80
MAX_WORDS = 320


@dataclass
class Hit:
    passage_id: int
    doc_id: int
    title: str
    author: str
    genre: str
    kind: str
    source: str
    license: str
    text: str
    n_words: int
    bm25: float
    matched: list[str] = field(default_factory=list)
    overlap: float = 0.0
    mode_fit: float = 0.0
    score: float = 0.0

    def public(self, preview_chars: int = 360) -> dict:
        return {
            "passage_id": self.passage_id,
            "title": self.title,
            "author": self.author,
            "genre": self.genre,
            "kind": self.kind,
            "license": self.license,
            "words": self.n_words,
            "matched_terms": self.matched,
            "lexical_overlap": round(self.overlap, 3),
            "mode_fit": round(self.mode_fit, 3),
            "score": round(self.score, 3),
            "preview": self.text[:preview_chars] + ("..." if len(self.text) > preview_chars else ""),
        }


# ---------------------------------------------------------------------------
# chunking
# ---------------------------------------------------------------------------


def _looks_like_heading(par: str) -> bool:
    n = len(words(par))
    if n == 0:
        return True
    if n <= 8 and not re.search(r"[.!?,;:\"'\u201d]\s*$", par):
        return True
    return bool(re.fullmatch(r"[\W\d_]+", par))


def chunk_text(text: str, target: int = TARGET_WORDS, min_words: int = MIN_WORDS, max_words: int = MAX_WORDS) -> list[str]:
    """Group paragraphs into passages of roughly `target` words, never splitting mid-paragraph unless huge."""
    pieces: list[str] = []
    for para in split_paragraphs(text):
        if _looks_like_heading(para):
            continue
        if len(words(para)) > max_words:
            sents, buf, count = split_sentences(para), [], 0
            for s in sents:
                buf.append(s)
                count += len(words(s))
                if count >= target:
                    pieces.append(" ".join(buf))
                    buf, count = [], 0
            if buf:
                pieces.append(" ".join(buf))
        else:
            pieces.append(para)

    chunks: list[str] = []
    cur: list[str] = []
    count = 0
    for piece in pieces:
        n = len(words(piece))
        if cur and count + n > max_words:
            chunks.append("\n\n".join(cur))
            cur, count = [], 0
        cur.append(piece)
        count += n
        if count >= target:
            chunks.append("\n\n".join(cur))
            cur, count = [], 0
    if cur:
        chunks.append("\n\n".join(cur))

    good = []
    for c in chunks:
        n = len(words(c))
        letters = sum(ch.isalpha() for ch in c)
        if n < min_words or letters / max(1, len(c)) < 0.72:
            continue
        good.append(c)
    return good


# ---------------------------------------------------------------------------
# bank
# ---------------------------------------------------------------------------


class Bank:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---- ingest -----------------------------------------------------------
    def add_document(
        self,
        title: str,
        author: str,
        genre: str,
        text: str,
        kind: str = "prose",
        source: str = "",
        license: str = "",
        url: str = "",
    ) -> dict:
        sha1 = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
        chunks = chunk_text(text)
        with self.conn() as c:
            row = c.execute("SELECT id, sha1, genre FROM docs WHERE title=? AND author=?", (title, author)).fetchone()
            if row and row["sha1"] == sha1 and row["genre"] == genre:
                return {"title": title, "status": "unchanged", "passages": 0}
            old_genre = None
            if row:
                old_genre = row["genre"]
                self._delete_doc(c, row["id"])
            cur = c.execute(
                "INSERT INTO docs(title, author, genre, kind, source, license, url, sha1, n_words, n_passages)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (title, author, genre, kind, source, license, url, sha1, 0, 0),
            )
            doc_id = cur.lastrowid
            lex: Counter[str] = Counter()
            total_words = 0
            for i, chunk in enumerate(chunks):
                n = len(words(chunk))
                total_words += n
                dlg, sl = light_features(chunk)
                pc = c.execute(
                    "INSERT INTO passages(doc_id, idx, text, n_words, dialogue, sent_len) VALUES (?,?,?,?,?,?)",
                    (doc_id, i, chunk, n, dlg, sl),
                )
                c.execute("INSERT INTO passages_fts(rowid, text) VALUES (?, ?)", (pc.lastrowid, chunk))
                lex.update(content_words(chunk))
            c.executemany(
                "INSERT INTO doc_lexicon(doc_id, word, n) VALUES (?,?,?)",
                [(doc_id, w, n) for w, n in lex.items() if n >= 2 and re.fullmatch(r"[a-z']+", w)],
            )
            c.execute("UPDATE docs SET n_words=?, n_passages=? WHERE id=?", (total_words, len(chunks), doc_id))
            for g in {genre, old_genre} - {None}:
                self._rebuild_lexicon(c, g)
        return {"title": title, "status": "added" if not row else "replaced", "passages": len(chunks), "words": total_words}

    def _delete_doc(self, c: sqlite3.Connection, doc_id: int) -> None:
        for r in c.execute("SELECT id, text FROM passages WHERE doc_id=?", (doc_id,)).fetchall():
            c.execute("INSERT INTO passages_fts(passages_fts, rowid, text) VALUES('delete', ?, ?)", (r["id"], r["text"]))
        c.execute("DELETE FROM passages WHERE doc_id=?", (doc_id,))
        c.execute("DELETE FROM doc_lexicon WHERE doc_id=?", (doc_id,))
        c.execute("DELETE FROM docs WHERE id=?", (doc_id,))

    def _rebuild_lexicon(self, c: sqlite3.Connection, genre: str) -> None:
        c.execute("DELETE FROM lexicon WHERE genre=?", (genre,))
        c.execute(
            "INSERT INTO lexicon(genre, word, n) SELECT d.genre, l.word, SUM(l.n) FROM doc_lexicon l"
            " JOIN docs d ON d.id=l.doc_id WHERE d.genre=? GROUP BY l.word",
            (genre,),
        )

    # ---- stats ------------------------------------------------------------
    def stats(self) -> dict:
        with self.conn() as c:
            docs = c.execute(
                "SELECT genre, COUNT(*) AS docs, SUM(n_words) AS words, SUM(n_passages) AS passages FROM docs GROUP BY genre"
            ).fetchall()
            titles = c.execute("SELECT title, author, genre, n_words FROM docs ORDER BY genre, title").fetchall()
        return {
            "documents": sum(r["docs"] for r in docs),
            "passages": sum(r["passages"] or 0 for r in docs),
            "words": sum(r["words"] or 0 for r in docs),
            "genres": {r["genre"]: {"documents": r["docs"], "words": r["words"] or 0, "passages": r["passages"] or 0} for r in docs},
            "titles": [dict(t) for t in titles],
        }

    def genres(self) -> list[str]:
        with self.conn() as c:
            return [r["genre"] for r in c.execute("SELECT DISTINCT genre FROM docs ORDER BY genre")]

    def is_empty(self) -> bool:
        with self.conn() as c:
            return c.execute("SELECT COUNT(*) FROM passages").fetchone()[0] == 0

    # ---- genre detection --------------------------------------------------
    def genre_scores(self, text: str) -> dict[str, float]:
        """Lexical genre match: smoothed naive Bayes over the bank's per-genre word counts."""
        toks = Counter(w for w in content_words(text) if re.fullmatch(r"[a-z']+", w))
        if not toks:
            return {}
        top = [w for w, _ in toks.most_common(400)]
        with self.conn() as c:
            totals = {r["genre"]: r["t"] for r in c.execute("SELECT genre, SUM(n) AS t FROM lexicon GROUP BY genre")}
            if not totals:
                return {}
            vocab = c.execute("SELECT COUNT(DISTINCT word) FROM lexicon").fetchone()[0] or 1
            marks = ",".join("?" for _ in top)
            counts: dict[tuple[str, str], int] = {}
            for r in c.execute(f"SELECT genre, word, n FROM lexicon WHERE word IN ({marks})", top):
                counts[(r["genre"], r["word"])] = r["n"]
        alpha = 0.5
        logs = {}
        for g, tot in totals.items():
            s = 0.0
            for w in top:
                s += toks[w] * math.log((counts.get((g, w), 0) + alpha) / (tot + alpha * vocab))
            logs[g] = s / sum(toks[w] for w in top)
        mx = max(logs.values())
        # temperature chosen so that a clear lexical lead gives a clear probability
        exps = {g: math.exp((v - mx) * 25) for g, v in logs.items()}
        z = sum(exps.values())
        return {g: round(v / z, 4) for g, v in sorted(exps.items(), key=lambda kv: -kv[1])}

    # ---- retrieval --------------------------------------------------------
    def query_terms(self, text: str, n_terms: int = 60, common_cut: float = 0.0006) -> list[str]:
        """Content words of the input, minus words so common in the bank that they carry no signal."""
        cands = [w for w, _ in top_terms(text, n_terms * 2)]
        if not cands:
            return []
        marks = ",".join("?" for _ in cands)
        with self.conn() as c:
            total = c.execute("SELECT SUM(n) FROM lexicon").fetchone()[0] or 0
            counts = {
                r["word"]: r["n"]
                for r in c.execute(f"SELECT word, SUM(n) AS n FROM lexicon WHERE word IN ({marks}) GROUP BY word", cands)
            }
        if total < 100_000:  # too small a bank to judge which words are common
            return cands[:n_terms]
        keep = [w for w in cands if counts.get(w, 0) / total <= common_cut]
        return keep[:n_terms]

    def search(
        self,
        text: str,
        genres: list[str] | None = None,
        k: int = 5,
        pool: int = 80,
        per_doc: int = 2,
        n_terms: int = 60,
        kinds: list[str] | None = None,
    ) -> list[Hit]:
        terms = self.query_terms(text, n_terms)
        if not terms:
            return []
        query = " OR ".join(f'"{t}"' for t in terms)
        want_dlg, want_sl = light_features(text)
        clauses, params = ["passages_fts MATCH ?"], [query]
        if genres:
            clauses.append(f"d.genre IN ({','.join('?' for _ in genres)})")
            params += genres
        if kinds:
            clauses.append(f"d.kind IN ({','.join('?' for _ in kinds)})")
            params += kinds
        sql = (
            "SELECT p.id AS pid, p.doc_id, p.text, p.n_words, p.dialogue, p.sent_len, d.title, d.author, d.genre, d.kind,"
            " d.source, d.license, bm25(passages_fts) AS rank FROM passages_fts"
            " JOIN passages p ON p.id = passages_fts.rowid JOIN docs d ON d.id = p.doc_id"
            f" WHERE {' AND '.join(clauses)} ORDER BY rank LIMIT ?"
        )
        with self.conn() as c:
            try:
                rows = c.execute(sql, params + [pool]).fetchall()
            except sqlite3.OperationalError:
                rows = []
        if not rows:
            return []

        stems = set(terms)
        ranks = [r["rank"] for r in rows]
        lo, hi = min(ranks), max(ranks)
        hits: list[Hit] = []
        for r in rows:
            passage_words = set(w.lower() for w in words(r["text"]))
            matched = sorted(t for t in stems if t in passage_words)
            bm_norm = 1.0 if hi == lo else (hi - r["rank"]) / (hi - lo)
            d_dist = abs(r["dialogue"] - want_dlg)
            s_dist = abs(math.log1p(r["sent_len"]) - math.log1p(want_sl)) if want_sl else 0.0
            fit = math.exp(-(2.5 * d_dist + 1.2 * s_dist))
            hits.append(
                Hit(
                    passage_id=r["pid"], doc_id=r["doc_id"], title=r["title"], author=r["author"], genre=r["genre"],
                    kind=r["kind"], source=r["source"] or "", license=r["license"] or "", text=r["text"],
                    n_words=r["n_words"], bm25=r["rank"], matched=matched,
                    overlap=len(matched) / len(stems), mode_fit=fit,
                    score=0.6 * bm_norm + 0.4 * fit,
                )
            )
        hits.sort(key=lambda h: -h.score)
        chosen: list[Hit] = []
        per: Counter[int] = Counter()
        for h in hits:
            if per[h.doc_id] >= per_doc:
                continue
            chosen.append(h)
            per[h.doc_id] += 1
            if len(chosen) >= k:
                break
        return chosen

    def sample(self, genres: list[str] | None, k: int) -> list[Hit]:
        """Fallback when nothing matches lexically: random passages from the wanted genres."""
        clause, params = "", []
        if genres:
            clause = f"WHERE d.genre IN ({','.join('?' for _ in genres)})"
            params = list(genres)
        sql = (
            "SELECT p.id AS pid, p.doc_id, p.text, p.n_words, d.title, d.author, d.genre, d.kind, d.source, d.license"
            f" FROM passages p JOIN docs d ON d.id=p.doc_id {clause} ORDER BY RANDOM() LIMIT ?"
        )
        with self.conn() as c:
            rows = c.execute(sql, params + [k]).fetchall()
        return [
            Hit(r["pid"], r["doc_id"], r["title"], r["author"], r["genre"], r["kind"], r["source"] or "",
                r["license"] or "", r["text"], r["n_words"], 0.0)
            for r in rows
        ]


def ingest_directory(bank: Bank, raw_dir: Path, clean) -> list[dict]:
    """Ingest every .txt/.md/.fountain file under raw_dir. Folder name is the genre unless a sidecar JSON says otherwise."""
    results = []
    for path in sorted(raw_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".txt", ".md", ".fountain"}:
            continue
        if "_cache" in path.parts:
            continue
        rel = path.relative_to(raw_dir)
        meta_path = path.with_suffix(".json")
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        genre = meta.get("genre") or (rel.parts[0] if len(rel.parts) > 1 else "literary")
        kind = meta.get("kind") or ("script" if genre == "script" else "play" if genre == "dialogue_drama" else "prose")
        title = meta.get("title") or path.stem.replace("_", " ").replace("-", " ").title()
        author = meta.get("author") or "Unknown"
        raw = path.read_text(encoding="utf-8", errors="replace")
        text = clean(raw, kind=kind)
        res = bank.add_document(
            title=title, author=author, genre=genre, text=text, kind=kind,
            source=meta.get("source", "local"), license=meta.get("license", "unspecified"), url=meta.get("url", ""),
        )
        res["file"] = str(rel)
        results.append(res)
    return results
