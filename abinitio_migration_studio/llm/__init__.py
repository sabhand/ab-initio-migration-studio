"""Optional LLM explain layer for Ab Initio Migration Studio.

This package is entirely optional and off by default. The core
migration pipeline (parser -> SQL translator -> generator -> test
harness) is deterministic and never calls this package. The LLM is
only used to *explain* a job, a test failure, or to *suggest* a
translation — its output is never written into generated SQL.

Configuration comes only from environment variables; see
``provider.load_config_from_env``. With nothing configured, every
explain path fails gracefully with ``LlmNotConfiguredError`` and the
rest of the tool works exactly as before.
"""

from __future__ import annotations

from .explain import ExplainResult, explain_job, load_job_context
from .provider import (
    LlmConfig,
    LlmError,
    LlmNotConfiguredError,
    build_chat_payload,
    get_client,
    load_config_from_env,
)

__all__ = [
    "ExplainResult",
    "LlmConfig",
    "LlmError",
    "LlmNotConfiguredError",
    "build_chat_payload",
    "explain_job",
    "get_client",
    "load_config_from_env",
    "load_job_context",
]
