import dataclasses

import pytest
from fastapi.testclient import TestClient

from humanizer.api import create_app
from humanizer.llm import ScriptedLLM
from humanizer.pipeline import Engine

from .conftest import AI_FANTASY, FANTASY_TEXT, GOOD_REWRITE


@pytest.fixture()
def client(settings, bank):
    eng = Engine(settings, bank, ScriptedLLM([GOOD_REWRITE]))
    return TestClient(create_app(settings, eng))


def test_health_and_index(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["llm_ready"] is True and h["bank"]["documents"] == 3
    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_analyze(client):
    r = client.post("/api/analyze", json={"text": AI_FANTASY}).json()
    assert r["mode"] == "heroic_fantasy"
    assert r["tells"]["score"] > 60
    assert r["genre_scores"]


def test_exemplars(client):
    r = client.post("/api/exemplars", json={"text": AI_FANTASY, "k": 3}).json()
    assert r["hits"] and "preview" in r["hits"][0]


def test_humanize_with_model(client):
    r = client.post("/api/humanize", json={"text": AI_FANTASY, "strength": "medium"}).json()
    assert r["status"] == "rewritten"
    assert r["output"] == GOOD_REWRITE
    assert r["after"]["score"] < r["before"]["score"]


def test_humanize_dry_run_returns_prompt(client):
    r = client.post("/api/humanize", json={"text": AI_FANTASY, "dry_run": True, "include_prompt": True}).json()
    assert r["status"] == "prompt_only" and r["prompt"]["system"] and r["prompt"]["user"]


def test_validation_errors(client):
    assert client.post("/api/humanize", json={"text": AI_FANTASY, "mode": "bogus"}).status_code == 400
    assert client.post("/api/humanize", json={"text": ""}).status_code == 422


def test_size_limit(settings, bank):
    s = dataclasses.replace(settings, max_input_chars=100)
    client = TestClient(create_app(s, Engine(s, bank, None)))
    assert client.post("/api/analyze", json={"text": "x" * 200}).status_code == 413


def test_bearer_token_protects_api(settings, bank):
    s = dataclasses.replace(settings, api_token="secret")
    client = TestClient(create_app(s, Engine(s, bank, None)))
    assert client.post("/api/analyze", json={"text": "hello there"}).status_code == 401
    ok = client.post("/api/analyze", json={"text": "hello there"}, headers={"Authorization": "Bearer secret"})
    assert ok.status_code == 200
    assert client.get("/api/health").status_code == 200


def test_instructions_endpoint(client):
    t = client.get("/api/instructions", params={"mode": "screenplay", "profile": "plain"}).json()["text"]
    assert "Humanizer: core instructions" in t and "screenplay" in t.lower() and "Profile: plain" in t
    full = client.get("/api/instructions", params={"project": "true"}).json()["text"]
    assert "Humanizer for Claude Projects" in full


def test_bank_write_is_off_by_default_and_works_when_enabled(settings, bank):
    body = {"title": "My Saga", "author": "Me", "genre": "heroic_fantasy", "text": FANTASY_TEXT}
    off = TestClient(create_app(settings, Engine(settings, bank, None)))
    assert off.post("/api/bank/add", json=body).status_code == 403
    s = dataclasses.replace(settings, allow_bank_write=True)
    on = TestClient(create_app(s, Engine(s, bank, None)))
    r = on.post("/api/bank/add", json=body)
    assert r.status_code == 200 and r.json()["status"] in {"added", "replaced"}
