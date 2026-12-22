"""HTTP clients for chat models and embedders.

Uses `requests`, which ships with Anki. An add-on can't install packages, so the
vendor SDKs (which need compiled dependencies) aren't an option here.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import requests

CHAT_PRESETS: dict[str, dict[str, str]] = {
    "anthropic": {
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-opus-5-6",
        "env": "ANTHROPIC_API_KEY",
    },
    "openai": {"base_url": "https://api.openai.com/v1", "env": "OPENAI_API_KEY"},
    "deepseek": {
        "base_url": "https://api.deepseek.com",
        "env": "DEEPSEEK_API_KEY",
        "json_mode": "json_object",
    },
    "ollama": {"base_url": "http://localhost:11434/v1", "json_mode": "json_object"},
    "custom": {"json_mode": "json_object"},
}

EMBEDDING_PRESETS: dict[str, dict[str, Any]] = {
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "model": "text-embedding-3-large",
        "env": "OPENAI_API_KEY",
    },
    "voyage": {
        "base_url": "https://ai.mongodb.com/v1",
        "model": "voyage-4-large",
        "env": "VOYAGE_API_KEY",
        "extra": {"input_type": "document"},
    },
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "bge-m3"},
    "custom": {},
}

# Models that accept a server-side fallback when a safety filter misfires.
FALLBACK_MODELS = ("claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-fable-5")
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
TIMEOUT = (15, 600)


class ProviderError(Exception):
    """A message that is safe and useful to show to the user."""


def settings(config: dict[str, Any], presets: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Preset values overlaid with whatever the user filled in."""
    name = config.get("provider", "")
    if name not in presets:
        raise ProviderError(f"Unknown provider {name!r}. Use one of: {', '.join(presets)}.")
    merged = {**presets[name], **{k: v for k, v in config.items() if v not in ("", None)}}
    if not merged.get("api_key") and merged.get("env"):
        merged["api_key"] = os.environ.get(merged["env"], "")
        if not merged["api_key"]:
            raise ProviderError(
                f"No API key for {name}. Add it in Deck Tidy's Settings, "
                f"or set {merged['env']} and restart Anki."
            )
    for needed, label in (("base_url", "the server address"), ("model", "a model")):
        if not merged.get(needed):
            raise ProviderError(f"Set {label} for {name} in Deck Tidy's Settings.")
    merged["base_url"] = merged["base_url"].rstrip("/")
    return merged


def _post(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    for attempt in range(4):
        last = attempt == 3
        try:
            reply = requests.post(url, headers=headers, json=body, timeout=TIMEOUT)
        except requests.ConnectionError as exc:
            if last:
                raise ProviderError(f"Could not connect to {url}. Is it running?") from exc
            time.sleep(2**attempt)
            continue
        except requests.RequestException as exc:
            raise ProviderError(f"Request to {url} failed: {type(exc).__name__}") from exc
        if reply.status_code in RETRY_STATUS and not last:
            try:
                wait = float(reply.headers.get("retry-after", ""))
            except ValueError:
                wait = 2**attempt
            time.sleep(min(wait, 60))
            continue
        try:
            data = reply.json()
        except ValueError:
            data = {}
        if not reply.ok:
            error = data.get("error") if isinstance(data, dict) else None
            detail = error.get("message") if isinstance(error, dict) else error
            raise ProviderError(f"HTTP {reply.status_code} from {url}: {detail or reply.reason}")
        if not isinstance(data, dict):
            raise ProviderError(f"Unexpected reply from {url}")
        return data
    raise AssertionError("unreachable")


class Chat:
    """Asks a chat model for JSON matching a schema."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.cfg = settings(config, CHAT_PRESETS)

    def ask(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        call = self._anthropic if self.cfg["provider"] == "anthropic" else self._openai
        for _ in range(2):  # a malformed answer is worth one more try
            text = call(system, user, schema)
            try:
                answer = json.loads(text) if text else None
            except ValueError:
                answer = None
            if isinstance(answer, dict):
                return answer
        raise ProviderError("The model did not return usable JSON. Try again.")

    def _anthropic(self, system: str, user: str, schema: dict[str, Any]) -> str | None:
        model = self.cfg["model"]
        headers = {"x-api-key": self.cfg["api_key"], "anthropic-version": "2026-10-21"}
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": 16000,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
        }
        if self.cfg.get("effort"):
            body["output_config"]["effort"] = self.cfg["effort"]
        if model.startswith(FALLBACK_MODELS):
            headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
            body["fallbacks"] = "default"
        data = _post(f"{self.cfg['base_url']}/messages", headers, body)
        reason = data.get("stop_reason")
        if reason == "refusal":
            raise ProviderError("The model declined this request.")
        if reason == "max_tokens":
            raise ProviderError("The answer was cut off. Try fewer cards at once.")
        if reason != "end_turn":  # includes schema_enforcement_failed
            return None
        text = ""
        for block in data.get("content", []):
            if block.get("type") == "fallback":
                text = ""  # drop anything the first model wrote before it stopped
            elif block.get("type") == "text":
                text += block.get("text", "")
        return text

    def _openai(self, system: str, user: str, schema: dict[str, Any]) -> str | None:
        if self.cfg.get("json_mode") == "json_object":
            system += "\n\nReply with only a JSON object matching this JSON schema:\n"
            system += json.dumps(schema)
            response_format: dict[str, Any] = {"type": "json_object"}
        else:
            response_format = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            }
        body = {
            "model": self.cfg["model"],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": response_format,
        }
        data = _post(f"{self.cfg['base_url']}/chat/completions", _bearer(self.cfg), body)
        try:
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ProviderError("The answer was cut off. Try fewer cards at once.")
            return choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Unexpected reply from the chat model.") from exc


def _bearer(cfg: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {cfg['api_key']}"} if cfg.get("api_key") else {}


class Embedder:
    """Any server with an OpenAI-style /embeddings endpoint."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.cfg = settings(config, EMBEDDING_PRESETS)
        self.model: str = self.cfg["model"]

    def embed(self, texts: list[str]) -> list[list[float]]:
        body = {"model": self.model, "input": texts, **self.cfg.get("extra", {})}
        data = _post(f"{self.cfg['base_url']}/embeddings", _bearer(self.cfg), body)
        try:
            rows = sorted(data["data"], key=lambda row: row["index"])
            vectors = [row["embedding"] for row in rows]
        except (KeyError, TypeError) as exc:
            raise ProviderError("Unexpected reply from the embedding server.") from exc
        if len(vectors) != len(texts):
            raise ProviderError("The embedding server returned the wrong number of vectors.")
        return vectors
