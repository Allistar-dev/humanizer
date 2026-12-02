"""Command line interface: humanize <command>"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .bank import Bank, ingest_directory
from .config import load_settings
from .fetch import clean_text, fetch_gutenberg, fetch_starter
from .llm import ClaudeClient
from .pipeline import Engine, Options
from .prompts import MODES, PROFILES, STRENGTHS, assemble_claude_project, load_instructions
from .skill import install_skill, render_skill


def _read_text(arg: str) -> str:
    if arg == "-":
        return sys.stdin.read()
    return Path(arg).read_text(encoding="utf-8")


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
