"""FastAPI backend. Run with: humanize serve"""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .bank import Bank
from .config import Settings, load_settings
from .fetch import clean_text
from .llm import LLM, ClaudeClient
from .pipeline import Engine, Options
from .prompts import MODES, PROFILES, STRENGTHS, assemble_claude_project, load_instructions

WEB_DIR = Path(__file__).parent / "web"


class TextIn(BaseModel):
    text: str = Field(min_length=1)


class ExemplarsIn(TextIn):
    mode: str = "auto"
    k: int = Field(5, ge=1, le=10)


class HumanizeIn(TextIn):
    mode: str = "auto"
    profile: str = "default"
    strength: str = "medium"
    k: int = Field(5, ge=0, le=10)
    attempts: int = Field(2, ge=1, le=4)
    dry_run: bool = False
    rename_stock_names: bool = False
    include_prompt: bool = False


class BankAddIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    author: str = Field("Unknown", max_length=200)
    genre: str = Field("literary", max_length=60, pattern=r"^[a-z_]+$")
    kind: str = Field("prose", pattern=r"^(prose|play|script)$")
    license: str = Field("user supplied", max_length=200)
    text: str = Field(min_length=200)


def create_app(settings: Settings | None = None, engine: Engine | None = None, llm: LLM | None = None) -> FastAPI:
    settings = settings or load_settings()
    if engine is None:
        if llm is None and settings.llm_ready:
            llm = ClaudeClient(settings)
        engine = Engine(settings, Bank(settings.db_path), llm)

    app = FastAPI(title="Humanizer", version=__version__)

    def auth(authorization: str | None = Header(default=None)) -> None:
        if settings.api_token and authorization != f"Bearer {settings.api_token}":
            raise HTTPException(status_code=401, detail="Missing or wrong bearer token")

    def check_size(text: str) -> None:
        if len(text) > settings.max_input_chars:
            raise HTTPException(status_code=413, detail=f"Text is over {settings.max_input_chars} characters")

    @app.get("/api/health")
    def health() -> dict:
        stats = engine.bank.stats()
        return {
            "status": "ok",
            "version": __version__,
            "llm_ready": engine.llm is not None,
            "model": settings.model,
            "auth_required": bool(settings.api_token),
            "bank_write_enabled": settings.allow_bank_write,
            "bank": {k: stats[k] for k in ("documents", "passages", "words", "genres")},
            "modes": MODES,
            "profiles": PROFILES,
            "strengths": STRENGTHS,
        }

    @app.get("/api/bank", dependencies=[Depends(auth)])
    def bank_stats() -> dict:
        return engine.bank.stats()

    @app.get("/api/instructions", dependencies=[Depends(auth)])
    def instructions(mode: str = "storytelling", profile: str = "default", project: bool = False) -> dict:
        if project:
            return {"text": assemble_claude_project(settings)}
        if mode not in MODES or profile not in PROFILES:
            raise HTTPException(status_code=400, detail="Unknown mode or profile")
        return {"text": load_instructions(settings, mode, profile)}

    @app.post("/api/analyze", dependencies=[Depends(auth)])
    def analyze(body: TextIn) -> dict:
        check_size(body.text)
        return engine.analyze(body.text)

    @app.post("/api/exemplars", dependencies=[Depends(auth)])
    def exemplars(body: ExemplarsIn) -> dict:
        check_size(body.text)
        mode = engine.detect_mode(body.text) if body.mode == "auto" else body.mode
        if mode not in MODES:
            raise HTTPException(status_code=400, detail="Unknown mode")
        hits = engine.find_exemplars(body.text, mode, body.k)
        return {"mode": mode, "hits": [{**h.public(preview_chars=900)} for h in hits]}

    @app.post("/api/humanize", dependencies=[Depends(auth)])
    def humanize(body: HumanizeIn) -> dict:
        check_size(body.text)
        opts = Options(
            mode=body.mode, profile=body.profile, strength=body.strength, k=body.k, attempts=body.attempts,
            dry_run=body.dry_run, rename_stock_names=body.rename_stock_names, include_prompt=body.include_prompt,
        )
        try:
            return engine.humanize(body.text, opts)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # provider errors become a clean 502 without leaking keys
            if type(exc).__module__.startswith("anthropic"):
                raise HTTPException(status_code=502, detail=f"Claude API error: {type(exc).__name__}") from exc
            raise

    @app.post("/api/bank/add", dependencies=[Depends(auth)])
    def bank_add(body: BankAddIn) -> dict:
        if not settings.allow_bank_write:
            raise HTTPException(status_code=403, detail="Bank writes are off. Set HUMANIZER_ENABLE_BANK_WRITE=1.")
        text = clean_text(body.text, kind=body.kind)
        return engine.bank.add_document(
            title=body.title, author=body.author, genre=body.genre, text=text, kind=body.kind,
            source="api upload", license=body.license,
        )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app


def app_factory() -> FastAPI:  # for: uvicorn humanizer.api:app_factory --factory
    return create_app()
