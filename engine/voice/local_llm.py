"""Offline local LLM access for P.E.K.K.A (localhost Ollama / local OpenAI-compatible runtime with httpx pooling)."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx

DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_MODEL = "llama3.2"


class LocalLLMUnavailable(RuntimeError):
    """Local LLM is not reachable / not configured / returned no usable JSON."""


def parse_json_loose(text: str) -> dict[str, Any]:
    """Parse a JSON object from model output, tolerating ```json fences and surrounding prose."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {"value": value}
    except ValueError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                value = json.loads(text[start : end + 1])
                return value if isinstance(value, dict) else {"value": value}
            except ValueError as exc:
                raise LocalLLMUnavailable(f"Malformed JSON from local LLM: {text[:300]}") from exc
        raise LocalLLMUnavailable(f"Could not parse JSON from local LLM: {text[:300]}")


class LocalLLM:
    """OpenAI-compatible local LLM (Ollama, LM Studio, or local gateway) with pooled connections."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_s: float | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("PEKKA_LLM_BASE_URL") or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
        self._explicit_model = model or os.getenv("PEKKA_LLM_MODEL")
        self.model = self._explicit_model or DEFAULT_MODEL
        self.api_key = api_key or os.getenv("PEKKA_LLM_API_KEY") or ""
        self.timeout_s = float(timeout_s or os.getenv("PEKKA_LLM_TIMEOUT", "25") or 25)
        self._resolved_once = bool(self._explicit_model)
        self._unreachable_until = 0.0
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        self._client: httpx.AsyncClient | None = None
        self._headers = headers

    def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                headers=self._headers,
                timeout=httpx.Timeout(self.timeout_s, connect=0.6),
                trust_env=False,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    async def list_models(self) -> list[str]:
        try:
            resp = await self._http().get(f"{self.base_url}/models", timeout=httpx.Timeout(2.0, connect=0.5))
            resp.raise_for_status()
            payload = resp.json()
            self._unreachable_until = 0.0
        except Exception as exc:  # noqa: BLE001
            self._unreachable_until = time.monotonic() + 20.0
            raise LocalLLMUnavailable(f"Local LLM not reachable at {self.base_url}: {exc}") from exc
        return [str(m["id"]) for m in payload.get("data", []) if isinstance(m, dict) and m.get("id")]

    async def resolve_model(self) -> str:
        if self._explicit_model or self._resolved_once:
            return self.model
        models = await self.list_models()
        if models:
            self.model = models[0]
            self._resolved_once = True
        return self.model

    async def chat_messages(self, messages: list[dict[str, str]], *, temperature: float = 0.0) -> dict[str, Any]:
        if time.monotonic() < self._unreachable_until:
            raise LocalLLMUnavailable(f"Local LLM cooldown active for {self.base_url}")
        await self.resolve_model()
        url = f"{self.base_url}/chat/completions"
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": 220,
            "stream": False,
        }
        if "11434" in self.base_url:
            body["format"] = "json"
            body["keep_alive"] = "15m"
        try:
            resp = await self._http().post(url, json=body)
            resp.raise_for_status()
            payload = resp.json()
            self._unreachable_until = 0.0
        except Exception as exc:  # noqa: BLE001
            self._unreachable_until = time.monotonic() + 20.0
            raise LocalLLMUnavailable(f"Local LLM error at {url}: {exc}") from exc
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LocalLLMUnavailable(f"Local LLM response missing message.content: {payload}") from exc
        return parse_json_loose(content)

    async def chat_json(self, system: str, user: str, *, temperature: float = 0.0) -> dict[str, Any]:
        return await self.chat_messages(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=temperature,
        )


def make_local_llm() -> LocalLLM | None:
    """Return LocalLLM unless PEKKA_LLM_DISABLE=true. Does not verify reachability."""
    if _bool(os.getenv("PEKKA_LLM_DISABLE"), False):
        return None
    return LocalLLM()


def _bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}
