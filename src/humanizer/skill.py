"""Render the /myhumanizer Claude Code skill from its template."""

from __future__ import annotations

import sys
from pathlib import Path

from .config import Settings

TEMPLATE = Path("claude_skill") / "myhumanizer.template.md"
PROJECT_TARGET = Path(".claude") / "skills" / "myhumanizer" / "SKILL.md"

PROJECT_WHERE = (
    "This skill lives inside the humanizer repository. Run commands from the repository root. "
    "The command is `humanize`. It needs the project's virtual environment. If `humanize` is not found, try "
    "`.venv/bin/humanize`, then `.venv/Scripts/humanize.exe`. If neither exists, tell the user to run "
    '`python -m venv .venv`, activate it, and run `pip install -e ".[dev]"` in the repository.'
)

PERSONAL_WHERE = (
    "The humanizer repository is at `{repo}`. The command is `{run}`. It works from any folder, because it reads "
    "the repository's bank and settings itself. In PowerShell put `&` before the quoted path. If the command "
    "is not found, the repository or its virtual environment has moved: tell the user to run "
    "`humanize install-skill` again from inside the repository."
)


def _runner() -> str:
    """Quoted command that starts the humanize CLI from this Python environment."""
    bindir = Path(sys.executable).parent
    for name in ("humanize.exe", "humanize"):
        exe = bindir / name
        if exe.is_file():
            return f'"{exe.as_posix()}"'
    return f'"{Path(sys.executable).as_posix()}" -m humanizer.cli'


def render_skill(settings: Settings, personal: bool) -> str:
    template = (settings.root / TEMPLATE).read_text(encoding="utf-8")
    if personal:
        repo = settings.root.as_posix()
        run = _runner()
        where = PERSONAL_WHERE.format(repo=repo, run=run)
    else:
        repo, run, where = ".", "humanize", PROJECT_WHERE
    return template.replace("{{WHERE}}", where).replace("{{REPO}}", repo).replace("{{RUN}}", run)


def install_skill(settings: Settings, personal: bool = True, dest: Path | None = None) -> Path:
    """Write the skill and return the file path. Personal installs go to ~/.claude/skills."""
    text = render_skill(settings, personal)
    if dest is not None:
        target = Path(dest) / "myhumanizer" / "SKILL.md"
    elif personal:
        target = Path.home() / ".claude" / "skills" / "myhumanizer" / "SKILL.md"
    else:
        target = settings.root / PROJECT_TARGET
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target
