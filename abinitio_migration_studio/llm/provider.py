"""Provider-agnostic LLM client (OpenAI-compatible chat completions).

Design rules, enforced here and in ``explain.py``:

* **Off by default.** No environment variables -> ``LlmNotConfiguredError``
  with a message naming the variables to set. Nothing in this package
  ever invents a provider, a model, or a key.
* **Env vars only.** Provider, model, base URL and API key come only
  from ``AB_INITIO_LLM_PROVIDER``, ``AB_INITIO_LLM_MODEL``,
  ``AB_INITIO_LLM_BASE_URL`` and ``AB_INITIO_LLM_API_KEY``. The key is
  never hard-coded, never written to a file, and never logged. The
  request *payload* never contains the key — it travels only in the
  ``Authorization`` header — and ``describe_config`` reports only
  whether a key is set, never any part of it.
* **Stdlib only.** ``urllib`` for HTTP, no new runtime dependencies,
  so the Studio's "no extra install" promise still holds.
* **Stub provider for tests.** ``AB_INITIO_LLM_PROVIDER=stub`` needs
  no key and no network; it returns deterministic canned text so the
  test suite (and a demo) never needs a real account.

Supported providers: ``openai-compatible`` (any server speaking the
OpenAI ``/chat/completions`` API — OpenAI itself, or a compatible
endpoint) and ``stub``.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field

__all__ = [
    "ENV_API_KEY",
    "ENV_BASE_URL",
    "ENV_MODEL",
    "ENV_PROVIDER",
    "ENV_TIMEOUT",
    "LlmConfig",
    "LlmError",
    "LlmNotConfiguredError",
    "OpenAICompatibleClient",
    "StubClient",
    "build_chat_payload",
    "describe_config",
    "get_client",
    "load_config_from_env",
]

ENV_PROVIDER = "AB_INITIO_LLM_PROVIDER"
ENV_MODEL = "AB_INITIO_LLM_MODEL"
ENV_BASE_URL = "AB_INITIO_LLM_BASE_URL"
ENV_API_KEY = "AB_INITIO_LLM_API_KEY"
ENV_TIMEOUT = "AB_INITIO_LLM_TIMEOUT_SECONDS"

_DEFAULT_TIMEOUT_SECONDS = 60
_DEFAULT_MAX_TOKENS = 1200

_CONFIGURE_MESSAGE = (
    "LLM not configured — set "
    f"{ENV_PROVIDER}, {ENV_MODEL}, {ENV_BASE_URL} and {ENV_API_KEY} "
    "(or set "
    f"{ENV_PROVIDER}=stub for the offline test double). "
    "The rest of the Studio works without an LLM."
)


class LlmNotConfiguredError(ValueError):
    """Raised when no LLM provider is configured (the default state)."""


class LlmError(Exception):
    """Raised when a configured provider call fails."""


@dataclass(frozen=True)
class LlmConfig:
    """Resolved LLM configuration. ``api_key`` is never printed/logged."""

    provider: str  # "openai-compatible" | "stub"
    model: str
    base_url: str = ""
    api_key: str = field(default="", repr=False)
    timeout_seconds: int = _DEFAULT_TIMEOUT_SECONDS

    def describe(self) -> dict:
        """Safe description: provider/model/URL only, never the key."""
        return {
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "api_key_set": bool(self.api_key),
            "timeout_seconds": self.timeout_seconds,
        }


def load_config_from_env(env: dict | None = None) -> LlmConfig:
    """Build an :class:`LlmConfig` from environment variables.

    ``env`` is injectable for tests; defaults to ``os.environ``.
    Raises :class:`LlmNotConfiguredError` when the provider is unset
    or when a real provider is missing model / base URL / API key.
    """
    source = os.environ if env is None else env
    provider = (source.get(ENV_PROVIDER) or "").strip().lower()
    if not provider:
        raise LlmNotConfiguredError(_CONFIGURE_MESSAGE)
    if provider == "stub":
        return LlmConfig(
            provider="stub",
            model=(source.get(ENV_MODEL) or "stub").strip() or "stub",
        )
    if provider not in ("openai-compatible", "openai"):
        raise ValueError(
            f"Unsupported {ENV_PROVIDER}={provider!r}; "
            "use 'openai-compatible' or 'stub'."
        )
    model = (source.get(ENV_MODEL) or "").strip()
    base_url = (source.get(ENV_BASE_URL) or "").strip().rstrip("/")
    api_key = (source.get(ENV_API_KEY) or "").strip()
    missing = [
        name
        for name, value in (
            (ENV_MODEL, model),
            (ENV_BASE_URL, base_url),
            (ENV_API_KEY, api_key),
        )
        if not value
    ]
    if missing:
        raise LlmNotConfiguredError(
            "LLM not configured — missing "
            + ", ".join(missing)
            + ". Set "
            + ", ".join(
                [ENV_PROVIDER, ENV_MODEL, ENV_BASE_URL, ENV_API_KEY]
            )
            + " (or set "
            + f"{ENV_PROVIDER}=stub for the offline test double)."
        )
    try:
        timeout = int((source.get(ENV_TIMEOUT) or "").strip() or _DEFAULT_TIMEOUT_SECONDS)
    except ValueError:
        timeout = _DEFAULT_TIMEOUT_SECONDS
    return LlmConfig(
        provider="openai-compatible",
        model=model,
        base_url=base_url,
        api_key=api_key,
        timeout_seconds=timeout,
    )


def describe_config(config: LlmConfig) -> dict:
    """Safe, key-free description of a config (for CLI / UI status)."""
    return config.describe()


def build_chat_payload(
    config: LlmConfig,
    messages: list[dict],
    *,
    temperature: float = 0.2,
    max_tokens: int = _DEFAULT_MAX_TOKENS,
) -> dict:
    """Build the ``/chat/completions`` request body.

    The API key is deliberately *not* part of the payload — it is sent
    only as an ``Authorization`` header by the client. Tests assert
    this: serialising the payload must never contain the key.
    """
    return {
        "model": config.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }


class OpenAICompatibleClient:
    """Minimal OpenAI-compatible chat-completions client (urllib only)."""

    def __init__(self, config: LlmConfig):
        if config.provider != "openai-compatible":
            raise ValueError("OpenAICompatibleClient needs provider='openai-compatible'.")
        self.config = config

    def complete(self, messages: list[dict]) -> str:
        """Send ``messages`` and return the assistant's text reply."""
        payload = build_chat_payload(self.config, messages)
        request = urllib.request.Request(
            f"{self.config.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.config.timeout_seconds
            ) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise LlmError(
                f"LLM request failed (HTTP {exc.code}): {detail}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LlmError(f"LLM request failed: {exc}") from exc
        try:
            text = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LlmError(
                "LLM response was not in the expected chat-completions shape."
            ) from exc
        if not isinstance(text, str) or not text.strip():
            raise LlmError("LLM returned an empty reply.")
        return text.strip()


class StubClient:
    """Deterministic offline test double — no key, no network.

    Returns canned text chosen by the ``Mode: <mode>`` line in the user
    prompt, so tests can exercise every explain mode without a real
    provider. The text is clearly marked as a stub.
    """

    def __init__(self, config: LlmConfig | None = None):
        self.config = config or LlmConfig(provider="stub", model="stub")

    def complete(self, messages: list[dict]) -> str:
        user_text = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                user_text = message.get("content", "")
                break
        mode = "graph"
        match = re.search(r"^Mode:\s*(\w+)", user_text, re.MULTILINE)
        if match:
            mode = match.group(1).lower()
        job = "unknown job"
        job_match = re.search(r"^Job:\s*(.+)$", user_text, re.MULTILINE)
        if job_match:
            job = job_match.group(1).strip()
        if mode == "failure":
            return (
                "[stub] Test-failure explanation for "
                f"{job}: the counts in the prompt show expected vs actual rows "
                "and how many rows were missing or extra. Check the differing "
                "keys first — a missing row plus an extra row with the same key "
                "usually means a value changed, not a row lost. "
                "Verify against the generated SQL before changing anything."
            )
        if mode == "suggest":
            return (
                "[stub] Suggested SQL for the unsupported expression in "
                f"{job}. Treat this as a starting point only: check the "
                "expression's semantics (nulls, types, rounding) against the "
                "graph's DML and expected output, and test it with the "
                "harness before using it."
            )
        return (
            f"[stub] Explanation for {job}: this job reads its inputs, "
            "transforms them through the components listed in the prompt, "
            "and writes one output. The patterns listed were detected from "
            "the graph structure. Verify every claim against the generated "
            "SQL — this is an AI-generated explanation, not a verified fact."
        )


def get_client(config: LlmConfig | None = None):
    """Return a client for ``config`` (loaded from env if not given)."""
    resolved = config or load_config_from_env()
    if resolved.provider == "stub":
        return StubClient(resolved)
    return OpenAICompatibleClient(resolved)
