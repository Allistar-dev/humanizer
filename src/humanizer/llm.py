"""Thin wrapper around the Anthropic Messages API, plus a stand-in used by tests."""

from __future__ import annotations

from typing import Protocol

from .config import Settings


class LLM(Protocol):
    def complete(self, system: str, messages: list[dict], max_tokens: int, temperature: float | None) -> str: ...


class ClaudeClient:
    def __init__(self, settings: Settings):
        if not settings.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        import inspect

        import anthropic  # imported late so the rest of the package works without it

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=settings.api_key)
        self._model = settings.model
        # Newer SDK versions drop sampling arguments from the signature, so check before passing one.
        self._has_temperature = "temperature" in inspect.signature(self._client.messages.create).parameters

    def complete(self, system: str, messages: list[dict], max_tokens: int, temperature: float | None = None) -> str:
        kwargs: dict = dict(model=self._model, max_tokens=max_tokens, system=system, messages=messages)
        if temperature is None:
            resp = self._client.messages.create(**kwargs)
        else:
            sampled = dict(kwargs)
            if self._has_temperature:
                sampled["temperature"] = temperature
            else:
                sampled["extra_body"] = {"temperature": temperature}
            try:
                resp = self._client.messages.create(**sampled)
            except self._anthropic.BadRequestError as exc:  # some models fix their own sampling settings
                if "temperature" not in str(exc).lower():
                    raise
                resp = self._client.messages.create(**kwargs)
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()


class ScriptedLLM:
    """Returns canned replies in order. Used in tests and demos."""

    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def complete(self, system: str, messages: list[dict], max_tokens: int, temperature: float | None = None) -> str:
        self.calls.append({"system": system, "messages": messages})
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
