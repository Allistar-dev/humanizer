import json
from pathlib import Path

import pytest

from humanizer import cli
from humanizer.skill import PROJECT_TARGET, render_skill

from .conftest import AI_FANTASY, GOOD_REWRITE


@pytest.fixture()
def run(settings, bank, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_settings", lambda: settings)

    def _run(*argv: str) -> int:
        return cli.main(list(argv))

    original = tmp_path / "ep.txt"
    original.write_text(AI_FANTASY, encoding="utf-8")
    _run.original = original
    _run.tmp = tmp_path
    return _run


def test_check_passes_a_clean_rewrite(run, capsys):
    good = run.tmp / "good.txt"
    good.write_text(GOOD_REWRITE, encoding="utf-8")
    code = run("check", str(run.original), str(good), "--profile", "plain")
    out = capsys.readouterr().out
    assert code == 0
    assert "PASS  no_dashes" in out and "Result: 0 failure(s)" in out


def test_check_fails_the_untouched_text(run, capsys):
    code = run("check", str(run.original), str(run.original))
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL  tells_reduced" in out


def test_check_fails_dashes_and_preamble(run, capsys):
    bad = run.tmp / "bad.txt"
    bad.write_text("Here is the rewritten text:\n\n" + GOOD_REWRITE.replace("She nodded.", "She nodded \u2014 once."), encoding="utf-8")
    assert run("check", str(run.original), str(bad)) == 1
    out = capsys.readouterr().out
    assert "FAIL  no_dashes" in out and "FAIL  bare_output" in out


def test_check_json(run, capsys):
    good = run.tmp / "good.txt"
    good.write_text(GOOD_REWRITE, encoding="utf-8")
    assert run("check", str(run.original), str(good), "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["after"] < data["before"] and all(c["ok"] for c in data["checks"])


def test_rewrite_prompt_dir_writes_two_files(run, capsys):
    out_dir = run.tmp / "work" / "prompt"
    assert run("rewrite", str(run.original), "--prompt-dir", str(out_dir), "--profile", "plain") == 0
    assert (out_dir / "system.md").read_text(encoding="utf-8").strip()
    message = (out_dir / "message.md").read_text(encoding="utf-8")
    assert "Elara" in message
    assert "heroic_fantasy" in capsys.readouterr().out


def test_install_skill_personal_uses_absolute_paths(run, settings, capsys):
    dest = run.tmp / "skills"
    assert run("install-skill", "--dest", str(dest)) == 0
    text = (dest / "myhumanizer" / "SKILL.md").read_text(encoding="utf-8")
    assert "{{" not in text and "$ARGUMENTS" in text
    assert settings.root.as_posix() + "/work/prompt" in text
    assert text.startswith("---\nname: myhumanizer\n")


def test_install_skill_print(run, capsys):
    assert run("install-skill", "--print", "--project") == 0
    assert "name: myhumanizer" in capsys.readouterr().out


def test_committed_project_skill_is_current(settings):
    committed = (settings.root / PROJECT_TARGET).read_text(encoding="utf-8")
    assert committed == render_skill(settings, personal=False), "run: humanize install-skill --project"


def test_skill_has_no_dashes_and_the_right_switches(settings):
    text = render_skill(settings, personal=False)
    assert "\u2014" not in text and "\u2013" not in text
    assert "disable-model-invocation: true" in text
    for command in ("stats", "setup", "rewrite", "check", "split", "join", "book"):
        assert f"humanize {command}" in text


def test_permissions_file(settings):
    cfg = json.loads((Path(settings.root) / ".claude" / "settings.json").read_text(encoding="utf-8"))
    perms = cfg["permissions"]
    assert "Bash(humanize *)" in perms["allow"] and "Bash(git commit *)" in perms["allow"]
    assert "Bash(git push *)" in perms["ask"]
    assert "Bash(git push --force *)" in perms["deny"] and "Read(./.env)" in perms["deny"]
    assert not any(rule.startswith("Bash(git push") for rule in perms["allow"])
