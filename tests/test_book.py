import re

import pytest

from humanizer import cli
from humanizer.book import Chunk, join_chunks, split_book, tail_words
from humanizer.llm import ScriptedLLM
from humanizer.pipeline import Engine
from humanizer.prompts import build_user_message

from .conftest import AI_FANTASY, GOOD_REWRITE


def make_book(chapters: int = 3, scenes: int = 2) -> str:
    out = ["# The Long Road"]
    for ch in range(1, chapters + 1):
        out.append(f"Chapter {ch}")
        for s in range(scenes):
            out.append(AI_FANTASY)
            if s < scenes - 1:
                out.append("* * *")
    return "\n\n".join(out)


def paragraphs(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def test_headings_start_chunks_and_stay_out_of_the_text():
    chunks = split_book(make_book(3, 1))
    assert [c.heading for c in chunks] == ["# The Long Road\n\nChapter 1", "Chapter 2", "Chapter 3"]
    assert all("Chapter" not in c.text for c in chunks)


def test_join_restores_every_paragraph():
    book = make_book(3, 2)
    chunks = split_book(book)
    assert paragraphs(join_chunks(chunks, [c.text for c in chunks])) == paragraphs(book)


def test_size_limits_and_paragraphs_are_not_cut():
    body = "\n\n".join(AI_FANTASY for _ in range(40))
    chunks = split_book(body, target=300, hard_max=420)
    assert len(chunks) > 3
    assert all(c.words <= 420 for c in chunks)
    assert paragraphs(join_chunks(chunks, [c.text for c in chunks])) == paragraphs(body)


def test_one_huge_paragraph_is_cut_at_sentence_ends():
    huge = " ".join(f"Sentence number {i} walks down the long road." for i in range(400))
    chunks = split_book(huge, target=200, hard_max=300)
    assert len(chunks) >= 2 and all(c.words <= 300 for c in chunks)
    assert all(c.text.rstrip().endswith(".") for c in chunks)


def test_scene_break_cuts_only_when_the_chunk_is_full():
    short = split_book("Chapter 1\n\n" + AI_FANTASY + "\n\n* * *\n\n" + AI_FANTASY, target=2000)
    assert len(short) == 1 and "* * *" in short[0].text
    long = split_book("Chapter 1\n\n" + AI_FANTASY + "\n\n* * *\n\n" + AI_FANTASY, target=200, hard_max=250)
    assert len(long) == 2 and long[1].heading == "* * *"


def test_heading_at_the_end_and_prose_that_starts_with_a_heading_word():
    chunks = split_book("Part of the road was gone.\n\n" + AI_FANTASY + "\n\nEpilogue")
    assert chunks[0].heading == "" and chunks[-1].heading == "Epilogue" and chunks[-1].text == ""


def test_tail_words_ends_on_a_sentence():
    tail = tail_words(AI_FANTASY, 40)
    assert len(tail.split()) <= 60 and tail.rstrip().endswith((".", "\u201d", '"'))


def test_context_goes_into_the_prompt(engine):
    hits = engine.find_exemplars(AI_FANTASY, "heroic_fantasy", 2)
    before = engine.scanner.scan(AI_FANTASY)
    msg = build_user_message(AI_FANTASY, "heroic_fantasy", "plain", "medium", before, {"rows": []}, hits, context="Earlier text.")
    assert "<previous_passage>\nEarlier text.\n</previous_passage>" in msg and "continues straight on" in msg
    plain = build_user_message(AI_FANTASY, "heroic_fantasy", "plain", "medium", before, {"rows": []}, hits)
    assert "previous_passage" not in plain


class FlakyLLM(ScriptedLLM):
    def __init__(self, replies, fail_on_call: int | None):
        super().__init__(replies)
        self.fail_on_call = fail_on_call

    def complete(self, system, messages, max_tokens, temperature=None):
        if self.fail_on_call is not None and len(self.calls) + 1 == self.fail_on_call:
            self.calls.append({})
            raise RuntimeError("overloaded")
        return super().complete(system, messages, max_tokens, temperature)


@pytest.fixture()
def book_run(settings, bank, monkeypatch, tmp_path):
    holder = {"llm": ScriptedLLM([GOOD_REWRITE])}
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(
        cli, "_engine", lambda with_llm=True: Engine(settings, bank, holder["llm"] if with_llm else None)
    )
    src = tmp_path / "book.txt"
    src.write_text(make_book(3, 1), encoding="utf-8")

    def run(*argv: str) -> int:
        return cli.main(["book", str(src), str(tmp_path / "out.txt"), "--work-dir", str(tmp_path / "job"), *argv])

    run.holder, run.src, run.out, run.tmp = holder, src, tmp_path / "out.txt", tmp_path
    return run


def test_book_rewrites_every_part_and_keeps_headings(book_run, capsys):
    assert book_run() == 0
    text = book_run.out.read_text(encoding="utf-8")
    assert text.count("Chapter") == 3 and text.startswith("# The Long Road\n\nChapter 1")
    assert len(book_run.holder["llm"].calls) == 3
    second_call_message = book_run.holder["llm"].calls[1]["messages"][0]["content"]
    assert "<previous_passage>" in second_call_message
    assert "[3/3]" in capsys.readouterr().out


def test_book_resumes_after_a_failure(book_run, capsys):
    book_run.holder["llm"] = FlakyLLM([GOOD_REWRITE], fail_on_call=3)
    assert book_run() == 1
    assert "Run the same command again to resume" in capsys.readouterr().err
    assert len(list((book_run.tmp / "job" / "out").glob("*.txt"))) == 2
    book_run.holder["llm"] = ScriptedLLM([GOOD_REWRITE])
    assert book_run() == 0
    assert len(book_run.holder["llm"].calls) == 1
    assert book_run.out.read_text(encoding="utf-8").count("Chapter") == 3


def test_book_first_trial_then_full(book_run, capsys):
    assert book_run("--first", "1") == 0
    assert book_run.out.read_text(encoding="utf-8").count("Chapter") == 1
    assert "first 1 of 3 parts" in capsys.readouterr().out
    assert book_run() == 0
    assert len(book_run.holder["llm"].calls) == 3


def test_book_refuses_a_job_folder_that_belongs_to_other_options(book_run, capsys):
    assert book_run() == 0
    assert book_run("--strength", "heavy") == 2
    assert "--fresh" in capsys.readouterr().err
    assert book_run("--strength", "heavy", "--fresh") == 0


def test_book_dry_run_and_missing_key(book_run, capsys):
    assert book_run("--dry-run") == 0
    assert "3 parts" in capsys.readouterr().out and book_run.holder["llm"].calls == []
    book_run.holder["llm"] = None
    assert book_run() == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_split_and_join_commands(book_run, capsys):
    job = book_run.tmp / "parts"
    assert cli.main(["split", str(book_run.src), "--dir", str(job)]) == 0
    assert len(list((job / "chunks").glob("*.txt"))) == 3
    assert cli.main(["join", str(job), str(book_run.tmp / "joined.txt")]) == 2
    assert "not rewritten yet" in capsys.readouterr().err
    for p in (job / "chunks").glob("*.txt"):
        (job / "out" / p.name).write_text(GOOD_REWRITE, encoding="utf-8")
    assert cli.main(["join", str(job), str(book_run.tmp / "joined.txt")]) == 0
    assert (book_run.tmp / "joined.txt").read_text(encoding="utf-8").count("Chapter") == 3


def test_chunk_label():
    assert Chunk(2, "Chapter 2", "x", 1).label() == "Chapter 2" and Chunk(5, "", "x", 1).label() == "part 5"


def test_reads_bom_and_windows_1252_files(book_run, capsys):
    bom = book_run.tmp / "bom.txt"
    bom.write_bytes("\ufeffChapter 1\n\nShe said nothing.".encode("utf-8"))
    assert cli._read_text(str(bom)).startswith("Chapter 1")
    ansi = book_run.tmp / "ansi.txt"
    ansi.write_bytes("\u201cYes,\u201d she said.".encode("cp1252"))
    assert cli._read_text(str(ansi)) == "\u201cYes,\u201d she said."
    assert "Windows-1252" in capsys.readouterr().err


def make_line_book(chapters: int = 6) -> str:
    """What Word's plain text export looks like: one paragraph per line, no blank lines."""
    lines = ["The Long Road"]
    for ch in range(1, chapters + 1):
        lines.append(f"Chapter {ch}")
        lines.extend(AI_FANTASY.split("\n\n"))
    return "\n".join(lines)


def test_line_per_paragraph_files_are_detected():
    from humanizer.book import detect_line_paragraphs

    assert detect_line_paragraphs(make_line_book())
    assert not detect_line_paragraphs(make_book(8, 2))
    wrapped = "\n\n".join(
        "\n".join(" ".join(["the old road runs on"] * 3) for _ in range(6)) for _ in range(12)
    )
    assert not detect_line_paragraphs(wrapped)


def test_line_per_paragraph_file_keeps_headings_and_layout():
    book = make_line_book()
    assert len(split_book(book)) == 1
    chunks = split_book(book, line_paragraphs=True)
    assert [c.heading for c in chunks] == [""] + [f"Chapter {i}" for i in range(1, 7)]
    assert chunks[0].text == "The Long Road"
    assert all(c.words < 400 for c in chunks)
    assert join_chunks(chunks, [c.text for c in chunks], compact=True).strip().split("\n") == book.split("\n")


def test_book_command_on_a_line_per_paragraph_file(book_run, capsys):
    src = book_run.tmp / "lines.txt"
    src.write_text(make_line_book(), encoding="utf-8")
    out = book_run.tmp / "lines.humanized.txt"
    code = cli.main(["book", str(src), str(out), "--work-dir", str(book_run.tmp / "linejob")])
    assert code == 0
    assert "Each line of the file is a paragraph" in capsys.readouterr().out
    result = out.read_text(encoding="utf-8")
    assert "\n\n" not in result
    assert result.splitlines()[:2] == ["The Long Road", "Chapter 1"]
    assert result.count("Chapter") == 6 and len(book_run.holder["llm"].calls) == 6


def test_paragraph_choice_can_be_forced(book_run, capsys):
    src = book_run.tmp / "plain.txt"
    src.write_text(make_book(2, 1), encoding="utf-8")
    assert cli.main(["split", str(src), "--dir", str(book_run.tmp / "p"), "--paragraphs", "lines"]) == 0
    assert "Each line of the file is a paragraph" in capsys.readouterr().out


def test_a_chapter_that_fits_stays_whole_and_a_long_one_is_cut_evenly():
    chapter = "\n\n".join(AI_FANTASY for _ in range(18))  # about 2,800 words
    whole = split_book("Chapter 1\n\n" + chapter, target=2200, hard_max=3190)
    assert len(whole) == 1 and whole[0].heading == "Chapter 1"
    long_chapter = "\n\n".join(AI_FANTASY for _ in range(40))  # about 6,300 words
    parts = split_book("Chapter 1\n\n" + long_chapter, target=2200, hard_max=3190)
    assert len(parts) == 3 and parts[0].heading == "Chapter 1" and parts[1].heading == ""
    assert max(c.words for c in parts) - min(c.words for c in parts) < 450
