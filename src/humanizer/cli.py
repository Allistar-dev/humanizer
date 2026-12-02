"""Command line interface: humanize <command>"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .bank import Bank, ingest_directory
from .book import (
    JobDir,
    detect_line_paragraphs,
    estimate_tokens,
    fingerprint_job,
    join_chunks,
    split_book,
    tail_words,
)
from .config import load_settings
from .fetch import clean_text, fetch_gutenberg, fetch_starter
from .llm import ClaudeClient
from .names import book_names
from .pipeline import Engine, Options
from .prompts import MODES, PROFILES, STRENGTHS, assemble_claude_project, load_instructions
from .skill import install_skill, render_skill


def _read_text(arg: str) -> str:
    """Read a text file. Handles a UTF-8 byte order mark, and falls back to Windows-1252 for files saved by Word."""
    if arg == "-":
        return sys.stdin.read()
    raw = Path(arg).read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        print(f"note: {arg} is not UTF-8, reading it as Windows-1252", file=sys.stderr)
        return raw.decode("cp1252", errors="replace")


def _engine(with_llm: bool = True) -> Engine:
    s = load_settings()
    llm = ClaudeClient(s) if (with_llm and s.llm_ready) else None
    return Engine(s, Bank(s.db_path), llm)


def cmd_fetch(args: argparse.Namespace) -> int:
    s = load_settings()
    if args.source == "starter":
        paths = fetch_starter(s)
        print(f"Saved {len(paths)} texts under {s.raw_dir}")
    else:
        ids = [int(x) for x in args.ids] if args.ids else None
        print(f"Fetching from {s.gutenberg_mirror} with a {args.delay}s delay. Be gentle with the host.")
        paths = fetch_gutenberg(s, ids=ids, delay=args.delay, limit=args.limit)
        print(f"Saved {len(paths)} new texts under {s.raw_dir}")
    if args.ingest:
        return cmd_ingest(args)
    return 0


def cmd_ingest(_: argparse.Namespace) -> int:
    s = load_settings()
    bank = Bank(s.db_path)
    results = ingest_directory(bank, s.raw_dir, clean_text)
    for r in results:
        print(f"{r['status']:9} {r['title']} ({r.get('passages', 0)} passages)  [{r['file']}]")
    st = bank.stats()
    print(f"Bank: {st['documents']} documents, {st['passages']} passages, {st['words']:,} words")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    s = load_settings()
    bank = Bank(s.db_path)
    raw = _read_text(args.path)
    kind = args.kind or ("script" if args.genre == "script" else "play" if args.genre == "dialogue_drama" else "prose")
    res = bank.add_document(
        title=args.title, author=args.author, genre=args.genre, text=clean_text(raw, kind=kind), kind=kind,
        source="local file", license=args.license,
    )
    print(json.dumps(res))
    return 0


def cmd_stats(_: argparse.Namespace) -> int:
    st = Bank(load_settings().db_path).stats()
    print(f"{st['documents']} documents, {st['passages']} passages, {st['words']:,} words")
    for g, v in st["genres"].items():
        print(f"  {g:16} {v['documents']:3} docs  {v['words']:>10,} words")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    eng = _engine(with_llm=False)
    out = eng.analyze(_read_text(args.file))
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    t = out["tells"]
    print(f"Mode guess: {out['mode']}   Scanner style score: {t['score']} (higher is more machine-like)")
    for a in t["advice"]:
        print(f"  {a['category']:18} x{a['count']:<3} {a['examples'][:3]}")
    for n in t["structural_notes"]:
        print(f"  structure: {n}")
    if out["genre_scores"]:
        top = list(out["genre_scores"].items())[:3]
        print("Lexical genre match: " + ", ".join(f"{g} {p:.0%}" for g, p in top))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    eng = _engine(with_llm=False)
    text = _read_text(args.file)
    mode = eng.detect_mode(text) if args.mode == "auto" else args.mode
    hits = eng.find_exemplars(text, mode, args.k)
    print(f"Mode: {mode}. {len(hits)} exemplar passages.\n")
    for i, h in enumerate(hits, 1):
        print(f"[{i}] {h.title} by {h.author} ({h.genre}) overlap {h.overlap:.0%}, matched: {', '.join(h.matched[:8])}")
        print(h.text[:400].replace("\n", " ") + ("..." if len(h.text) > 400 else ""))
        print()
    return 0


def cmd_rewrite(args: argparse.Namespace) -> int:
    if args.prompt_dir:
        args.dry_run = True
    eng = _engine(with_llm=not args.dry_run)
    text = _read_text(args.file)
    opts = Options(
        mode=args.mode, profile=args.profile, strength=args.strength, k=args.k, attempts=args.attempts,
        dry_run=args.dry_run, rename_stock_names=args.rename_stock_names, include_prompt=args.dry_run,
    )
    if not args.dry_run and eng.llm is None:
        print("ANTHROPIC_API_KEY is not set, so this will print the prompt only. Paste it into Claude.", file=sys.stderr)
        opts.dry_run = True
    res = eng.humanize(text, opts)
    if args.json:
        print(json.dumps(res, indent=2))
        return 0
    if res["status"] == "prompt_only" and args.prompt_dir:
        out_dir = Path(args.prompt_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "system.md").write_text(res["prompt"]["system"], encoding="utf-8")
        (out_dir / "message.md").write_text(res["prompt"]["user"], encoding="utf-8")
        print(
            f"Mode {res['mode']}, profile {res['profile']}, strength {res['strength']}. "
            f"Tell score {res['before']['score']}. {len(res['exemplars'])} exemplar passages."
        )
        print(f"Wrote {out_dir / 'system.md'} and {out_dir / 'message.md'}")
        return 0
    if res["status"] == "prompt_only":
        p = res["prompt"]
        print("===== SYSTEM (paste into a Claude Project's instructions, or as the system prompt) =====\n")
        print(p["system"])
        print("\n===== MESSAGE (paste into the chat) =====\n")
        print(p["user"])
        return 0
    if args.out:
        Path(args.out).write_text(res["output"], encoding="utf-8")
    else:
        print(res["output"])
    b, a = res["before"]["score"], res["after"]["score"]
    bad = [c["name"] for c in res["checks"] if not c["ok"]]
    print(
        f"\n[mode {res['mode']}, profile {res['profile']}, strength {res['strength']}] "
        f"tell score {b} -> {a}; attempts {res['attempts']}; failed checks: {', '.join(bad) or 'none'}",
        file=sys.stderr,
    )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Run the same checks the backend runs on its own drafts, on a rewrite made elsewhere."""
    eng = _engine(with_llm=False)
    original = _read_text(args.original).strip()
    draft = _read_text(args.draft).strip()
    if not original or not draft:
        raise ValueError("both the original and the draft must contain text")
    mode = eng.detect_mode(original) if args.mode == "auto" else args.mode
    opts = Options(
        mode=mode, profile=args.profile, strength=args.strength, k=args.k, rename_stock_names=args.rename_stock_names,
    )
    opts.validate()
    hits = eng.find_exemplars(original, mode, args.k)
    before = eng.scanner.scan(original)
    after = eng.scanner.scan(draft)
    checks = eng.run_checks(original, draft, hits, before, opts)
    failures = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
    if args.json:
        print(json.dumps({"mode": mode, "before": before["score"], "after": after["score"], "checks": checks}, indent=2))
        return 1 if failures else 0
    print(f"Mode {mode}, profile {args.profile}, strength {args.strength}. Tell score {before['score']} -> {after['score']}.")
    for c in checks:
        if c["ok"]:
            print(f"PASS  {c['name']}")
        else:
            label = "FAIL" if c["severity"] == "fail" else "WARN"
            print(f"{label}  {c['name']}: {c['detail']}")
    left = [a for a in after["advice"] if a["category"] != "stock_name" or args.rename_stock_names][:5]
    if left:
        print("Still flagged in the draft:")
        for a in left:
            print(f"  {a['category']} x{a['count']}: {', '.join(str(x) for x in a['examples'][:3])}")
    print(f"Result: {len(failures)} failure(s), {sum(1 for c in checks if not c['ok'] and c['severity'] != 'fail')} warning(s).")
    return 1 if failures else 0


def cmd_install_skill(args: argparse.Namespace) -> int:
    s = load_settings()
    if args.print:
        print(render_skill(s, personal=not args.project))
        return 0
    target = install_skill(s, personal=not args.project, dest=Path(args.dest) if args.dest else None)
    print(f"Wrote {target}")
    if not args.project:
        print("Open Claude Code in any folder and type /myhumanizer.")
    return 0


MIN_REWRITE_WORDS = 40  # shorter parts (a title page, a dedication) are copied as they are


def _line_paragraphs(text: str, choice: str) -> bool:
    if choice == "auto":
        return detect_line_paragraphs(text)
    return choice == "lines"


def _book_mode(eng: Engine, chunks: list, requested: str) -> str:
    if requested != "auto":
        return requested
    sample = "\n\n".join(c.text for c in chunks[:3])[:20000]
    return eng.detect_mode(sample)


def cmd_split(args: argparse.Namespace) -> int:
    """Cut a long text into pieces on disk. Used when Claude Code does the rewriting piece by piece."""
    eng = _engine(with_llm=False)
    raw = _read_text(args.file)
    lines = _line_paragraphs(raw, args.paragraphs)
    chunks = split_book(raw, target=args.chunk_words, hard_max=int(args.chunk_words * 1.45), line_paragraphs=lines)
    if not chunks:
        raise ValueError("the file is empty")
    mode = _book_mode(eng, chunks, args.mode)
    job = JobDir(Path(args.dir))
    job.write_chunks(chunks, {"source": str(args.file), "mode": mode, "chunk_words": args.chunk_words, "compact": lines})
    style = " Each line of the file is a paragraph." if lines else ""
    print(f"{len(chunks)} parts, {sum(c.words for c in chunks):,} words, mode {mode}.{style} Wrote {job.chunks_dir}")
    return 0


def cmd_join(args: argparse.Namespace) -> int:
    job = JobDir(Path(args.dir))
    chunks = job.load_chunks()
    texts, missing = [], []
    for c in chunks:
        if not c.text.strip():
            texts.append("")
            continue
        path = job.done_path(c.index)
        if path.is_file():
            texts.append(path.read_text(encoding="utf-8"))
        elif c.words < MIN_REWRITE_WORDS:
            texts.append(c.text)
        else:
            texts.append("")
            missing.append(c.index)
    if missing and not args.partial:
        raise ValueError(f"parts not rewritten yet: {', '.join(str(i) for i in missing)}. Use --partial to join what exists.")
    Path(args.out).write_text(join_chunks(chunks, texts, compact=bool(job.manifest.get("compact"))), encoding="utf-8")
    print(f"Wrote {args.out} from {len(chunks) - len(missing)} of {len(chunks)} parts.")
    return 0


def cmd_book(args: argparse.Namespace) -> int:
    """Humanize a long text: split, rewrite each piece with the previous piece as context, join."""
    eng = _engine(with_llm=not args.dry_run)
    src = Path(args.input)
    raw = _read_text(str(src))
    lines = _line_paragraphs(raw, args.paragraphs)
    chunks = split_book(raw, target=args.chunk_words, hard_max=int(args.chunk_words * 1.45), line_paragraphs=lines)
    if not chunks:
        raise ValueError("the file is empty")
    mode = _book_mode(eng, chunks, args.mode)
    system_chars = len(load_instructions(eng.settings, mode, args.profile))
    est = estimate_tokens(chunks, system_chars)
    print(
        f"{est['chunks']} parts, {est['words']:,} words, mode {mode}, profile {args.profile}, strength {args.strength}."
        f"{' Each line of the file is a paragraph.' if lines else ''} "
        f"Rough size: {est['input_tokens']:,} input tokens and {est['output_tokens']:,} output tokens "
        f"(more if parts are retried)."
    )
    if args.dry_run:
        return 0
    if eng.llm is None:
        print(
            "ANTHROPIC_API_KEY is not set, so the book cannot be rewritten from here. Put the key in .env, or run "
            "/myhumanizer inside Claude Code, which can do a book without a key.",
            file=sys.stderr,
        )
        return 2

    job = JobDir(Path(args.work_dir) if args.work_dir else eng.settings.root / "work" / f"{src.stem}-book")
    fp = fingerprint_job(chunks, args.profile, args.strength, mode, eng.settings.model)
    existing = job.root / "manifest.json"
    if existing.is_file() and job.read_manifest().get("fingerprint") != fp and not args.fresh:
        raise ValueError(
            f"{job.root} holds a different job (other text or other options). Use --fresh to start over, "
            "or --work-dir to use another folder."
        )
    job.write_chunks(chunks, {"fingerprint": fp, "source": str(src), "mode": mode, "compact": lines})
    if args.fresh:
        for old in job.out_dir.glob("*.txt"):
            old.unlink()

    todo = chunks[: args.first] if args.first else chunks
    names = book_names("\n\n".join(c.text for c in chunks))
    texts: list[str] = []
    flagged: list[dict] = []
    prev = ""
    for c in todo:
        tag = f"[{c.index}/{len(chunks)}] {c.label()} ({c.words} words)"
        if not c.text.strip():
            texts.append("")
            continue
        if c.words < MIN_REWRITE_WORDS:
            texts.append(c.text)
            continue
        done = job.done_path(c.index)
        if done.is_file():
            out = done.read_text(encoding="utf-8")
            texts.append(out)
            prev = tail_words(out)
            print(f"{tag} already done", flush=True)
            continue
        opts = Options(
            mode=mode, profile=args.profile, strength=args.strength, k=args.k, attempts=args.attempts,
            rename_stock_names=args.rename_stock_names, context=prev, known_names=names,
        )
        try:
            res = eng.humanize(c.text, opts)
        except Exception as exc:  # network, key, rate limit: keep what is done and let the user rerun
            print(f"\nStopped at part {c.index}: {exc}\nEverything before it is saved. Run the same command again to resume.", file=sys.stderr)
            return 1
        out = res["output"]
        done.write_text(out, encoding="utf-8")
        texts.append(out)
        prev = tail_words(out)
        fails = [k["name"] for k in res["checks"] if not k["ok"] and k["severity"] == "fail"]
        lost = [item["name"] for k in res["checks"] if k["name"] == "names_kept" for item in k.get("lost", [])]
        if fails:
            flagged.append({"index": c.index, "label": c.label(), "failed": fails, "names_missing": lost})
        note = f", REVIEW: {', '.join(fails)}" if fails else ""
        if lost:
            note += f" (missing names: {', '.join(lost[:6])})"
        print(f"{tag} tell {res['before']['score']} -> {res['after']['score']}{note}", flush=True)

    result = join_chunks(todo, texts, compact=lines)
    Path(args.out).write_text(result, encoding="utf-8")
    original = "\n\n".join(c.text for c in todo)
    summary = {
        "parts": len(todo),
        "tell_before": eng.scanner.scan(original)["score"],
        "tell_after": eng.scanner.scan(result)["score"],
        "flagged": flagged,
    }
    (job.root / "report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    suffix = f" (first {len(todo)} of {len(chunks)} parts only)" if args.first and args.first < len(chunks) else ""
    print(f"\nWrote {args.out}{suffix}. Tell score {summary['tell_before']} -> {summary['tell_after']}.")
    if flagged:
        print("Read these parts yourself, a check still failed after the retries:")
        for f in flagged:
            more = f" Missing names: {', '.join(f['names_missing'])}." if f["names_missing"] else ""
            print(f"  part {f['index']} ({f['label']}): {', '.join(f['failed'])}.{more}")
    return 0


def cmd_instructions(args: argparse.Namespace) -> int:
    s = load_settings()
    if args.write_project:
        target = s.claude_project_dir / "INSTRUCTIONS.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(assemble_claude_project(s), encoding="utf-8")
        print(f"Wrote {target}")
        return 0
    print(load_instructions(s, args.mode, args.profile))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(), host=args.host, port=args.port)
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    s = load_settings()
    paths = fetch_starter(s)
    print(f"Starter texts: {len(paths)}")
    return cmd_ingest(args)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="humanize", description="Make AI-written stories read as human written.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("setup", help="Download the starter texts from GitHub and build the bank")
    s.set_defaults(fn=cmd_setup)

    s = sub.add_parser("fetch", help="Download free public domain texts into data/raw")
    s.add_argument("--source", choices=["starter", "gutenberg"], default="starter")
    s.add_argument("--ids", nargs="*", help="Only these Gutenberg ids")
    s.add_argument("--delay", type=float, default=5.0, help="Seconds between Gutenberg requests")
    s.add_argument("--limit", type=int)
    s.add_argument("--ingest", action="store_true", help="Build the bank after downloading")
    s.set_defaults(fn=cmd_fetch)

    s = sub.add_parser("ingest", help="Index everything in data/raw into the bank")
    s.set_defaults(fn=cmd_ingest)

    s = sub.add_parser("add", help="Add one text file to the bank")
    s.add_argument("path")
    s.add_argument("--title", required=True)
    s.add_argument("--author", default="Unknown")
    s.add_argument("--genre", default="literary")
    s.add_argument("--kind", choices=["prose", "play", "script"])
    s.add_argument("--license", default="user supplied")
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("stats", help="Show what is in the bank")
    s.set_defaults(fn=cmd_stats)

    s = sub.add_parser("analyze", help="Scan a text for machine-writing tells")
    s.add_argument("file", help="Path or - for stdin")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_analyze)

    s = sub.add_parser("search", help="Find exemplar passages for a text")
    s.add_argument("file")
    s.add_argument("--mode", default="auto", choices=["auto", *MODES])
    s.add_argument("-k", type=int, default=5)
    s.set_defaults(fn=cmd_search)

    s = sub.add_parser("rewrite", help="Humanize a text (or print the prompt to paste into Claude)")
    s.add_argument("file")
    s.add_argument("--mode", default="auto", choices=["auto", *MODES])
    s.add_argument("--profile", default="default", choices=PROFILES)
    s.add_argument("--strength", default="medium", choices=STRENGTHS)
    s.add_argument("-k", type=int, default=5, help="Exemplar passages")
    s.add_argument("--attempts", type=int, default=2)
    s.add_argument("--rename-stock-names", action="store_true")
    s.add_argument("--dry-run", action="store_true", help="Only build and print the prompt")
    s.add_argument("--json", action="store_true")
    s.add_argument("--out", help="Write the result to this file")
    s.add_argument("--prompt-dir", help="Write system.md and message.md here instead of printing them (implies --dry-run)")
    s.set_defaults(fn=cmd_rewrite)

    s = sub.add_parser("check", help="Check a rewrite made elsewhere against its original")
    s.add_argument("original")
    s.add_argument("draft")
    s.add_argument("--mode", default="auto", choices=["auto", *MODES])
    s.add_argument("--profile", default="default", choices=PROFILES)
    s.add_argument("--strength", default="medium", choices=STRENGTHS)
    s.add_argument("-k", type=int, default=5, help="Exemplar passages to compare against")
    s.add_argument("--rename-stock-names", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("install-skill", help="Install the /myhumanizer command for Claude Code")
    s.add_argument("--project", action="store_true", help="Write .claude/skills/ inside this repo instead of your home folder")
    s.add_argument("--dest", help="Skills folder to write into (default ~/.claude/skills)")
    s.add_argument("--print", action="store_true", help="Print the skill instead of writing it")
    s.set_defaults(fn=cmd_install_skill)

    s = sub.add_parser("split", help="Cut a long text into parts on disk (for rewriting piece by piece)")
    s.add_argument("file")
    s.add_argument("--dir", required=True, help="Folder for the parts and manifest")
    s.add_argument("--mode", default="auto", choices=["auto", *MODES])
    s.add_argument("--chunk-words", type=int, default=2200)
    s.add_argument(
        "--paragraphs", default="auto", choices=["auto", "lines", "blank"],
        help="How paragraphs are marked in the file: one per line, or separated by blank lines",
    )
    s.set_defaults(fn=cmd_split)

    s = sub.add_parser("join", help="Join rewritten parts from a split folder into one file")
    s.add_argument("dir")
    s.add_argument("out")
    s.add_argument("--partial", action="store_true", help="Join what exists even if some parts are missing")
    s.set_defaults(fn=cmd_join)

    s = sub.add_parser("book", help="Humanize a long text (chapters, whole books) with the API, resumable")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--mode", default="auto", choices=["auto", *MODES])
    s.add_argument("--profile", default="plain", choices=PROFILES)
    s.add_argument("--strength", default="medium", choices=STRENGTHS)
    s.add_argument("--chunk-words", type=int, default=2200, help="Target size of each part")
    s.add_argument("-k", type=int, default=4, help="Exemplar passages per part")
    s.add_argument("--attempts", type=int, default=3, help="Tries per part when a check fails")
    s.add_argument("--rename-stock-names", action="store_true")
    s.add_argument("--first", type=int, help="Only rewrite the first N parts, as a cheap trial")
    s.add_argument("--dry-run", action="store_true", help="Only show the parts and a rough size")
    s.add_argument("--fresh", action="store_true", help="Ignore saved parts and start over")
    s.add_argument("--work-dir", help="Where parts are saved (default work/<name>-book)")
    s.add_argument(
        "--paragraphs", default="auto", choices=["auto", "lines", "blank"],
        help="How paragraphs are marked in the file: one per line, or separated by blank lines",
    )
    s.set_defaults(fn=cmd_book)

    s = sub.add_parser("instructions", help="Print the assembled instructions")
    s.add_argument("--mode", default="storytelling", choices=MODES)
    s.add_argument("--profile", default="default", choices=PROFILES)
    s.add_argument("--write-project", action="store_true", help="Regenerate claude_project/INSTRUCTIONS.md")
    s.set_defaults(fn=cmd_instructions)

    s = sub.add_parser("serve", help="Run the web app and API")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
