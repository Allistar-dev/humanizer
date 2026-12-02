"""Settings, read from environment variables and an optional .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _find_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd()


def _load_dotenv(path: Path) -> None:
    """Tiny .env reader. Existing environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    root: Path
    data_dir: Path
    raw_dir: Path
    db_path: Path
    instructions_dir: Path
    lexicon_path: Path
    manifest_path: Path
    claude_project_dir: Path
    model: str
    api_key: str | None
    api_token: str | None
    allow_bank_write: bool
    max_input_chars: int
    max_output_tokens: int
    temperature: float | None
    contact: str
    gutenberg_mirror: str

    @property
    def llm_ready(self) -> bool:
        return bool(self.api_key)


def load_settings() -> Settings:
    root = Path(os.environ.get("HUMANIZER_HOME") or _find_root()).resolve()
    _load_dotenv(root / ".env")
    data_dir = Path(os.environ.get("HUMANIZER_DATA") or root / "data").resolve()
    return Settings(
        root=root,
        data_dir=data_dir,
        raw_dir=data_dir / "raw",
        db_path=Path(os.environ.get("HUMANIZER_DB") or data_dir / "bank.db").resolve(),
        instructions_dir=root / "instructions",
        lexicon_path=root / "lexicon" / "ai_tells.json",
        manifest_path=root / "corpus" / "sources.json",
        claude_project_dir=root / "claude_project",
        model=os.environ.get("HUMANIZER_MODEL", "claude-sonnet-5-5"),
        api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
        api_token=os.environ.get("HUMANIZER_API_TOKEN") or None,
        allow_bank_write=os.environ.get("HUMANIZER_ENABLE_BANK_WRITE", "0") == "1",
        max_input_chars=int(os.environ.get("HUMANIZER_MAX_INPUT_CHARS", "60000")),
        max_output_tokens=int(os.environ.get("HUMANIZER_MAX_OUTPUT_TOKENS", "16000")),
        temperature=float(os.environ["HUMANIZER_TEMPERATURE"]) if os.environ.get("HUMANIZER_TEMPERATURE") else None,
        contact=os.environ.get("HUMANIZER_CONTACT", "set HUMANIZER_CONTACT to your email"),
        gutenberg_mirror=os.environ.get("GUTENBERG_MIRROR", "https://www.gutenberg.org").rstrip("/"),
    )
