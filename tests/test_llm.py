"""Runs ClaudeClient through the real Anthropic SDK against a tiny local fake of the Messages API."""

import dataclasses
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from humanizer.llm import ClaudeClient

MESSAGE = {
    "id": "msg_test", "type": "message", "role": "assistant", "model": "test-model",
    "content": [{"type": "text", "text": "  The rewritten text.  "}],
    "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 3, "output_tokens": 4},
}


class Fake(BaseHTTPRequestHandler):
    seen: list = []
    reject_temperature = False

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append(body)
        if Fake.reject_temperature and "temperature" in body:
            payload, code = {"type": "error", "error": {"type": "invalid_request_error", "message": "temperature is not supported"}}, 400
        else:
            payload, code = MESSAGE, 200
        raw = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture()
def server(monkeypatch):
    Fake.seen, Fake.reject_temperature = [], False
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    yield Fake
    srv.shutdown()


def test_client_sends_system_messages_and_parses_text(settings, server):
    s = dataclasses.replace(settings, api_key="test-key", model="test-model")
    out = ClaudeClient(s).complete("SYSTEM", [{"role": "user", "content": "hi"}], 500, 0.9)
    assert out == "The rewritten text."
    sent = server.seen[0]
    assert sent["system"] == "SYSTEM" and sent["model"] == "test-model" and sent["max_tokens"] == 500
    assert sent["temperature"] == 0.9 and sent["messages"][0]["content"] == "hi"


def test_client_retries_without_temperature_when_rejected(settings, server):
    server.reject_temperature = True
    s = dataclasses.replace(settings, api_key="test-key", model="test-model")
    assert ClaudeClient(s).complete("S", [{"role": "user", "content": "hi"}], 500, 0.9) == "The rewritten text."
    assert "temperature" in server.seen[0] and "temperature" not in server.seen[1]


def test_client_requires_a_key(settings):
    with pytest.raises(RuntimeError):
        ClaudeClient(dataclasses.replace(settings, api_key=None))


def test_client_omits_temperature_when_unset(settings, server):
    s = dataclasses.replace(settings, api_key="test-key", model="test-model")
    ClaudeClient(s).complete("S", [{"role": "user", "content": "hi"}], 500, None)
    assert "temperature" not in server.seen[0]
