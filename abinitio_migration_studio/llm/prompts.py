"""Prompt builders for the optional LLM explain layer.

Every prompt carries the same ground rules, because the LLM must not
invent graph behaviour it was not shown:

* explain only what is in the supplied structure (components, SQL,
  patterns, counts);
* say "I don't know / not shown here" rather than guessing;
* never claim a row, value, or component that is not in the prompt;
* for ``suggest`` mode, the answer is a *suggestion* — the caller
  labels it SUGGESTION — NOT APPLIED and never writes it into SQL.

Prompts include a ``Mode: <mode>`` line as their first line so the
stub provider (and tests) can tell the modes apart deterministically.
"""

from __future__ import annotations

__all__ = [
    "SYSTEM_PROMPT",
    "build_failure_prompt",
    "build_graph_prompt",
    "build_suggest_prompt",
]

SYSTEM_PROMPT = (
    "You are explaining an Ab Initio -> SQL/PySpark migration produced "
    "by a deterministic tool. Explain only what is shown in the job "
    "summary below: component names and types, transform expressions, "
    "the generated SQL, and the detected patterns. Do not invent "
    "components, fields, values, or behaviour that is not shown. If "
    "something is not in the summary, say it is not shown. Keep the "
    "answer short and structured: what the job does, the flow in order, "
    "the key transformations, and anything that looks risky or worth "
    "checking. Never claim the explanation is verified."
)

_SUGGEST_SYSTEM = (
    "You are suggesting a SQL translation for one unsupported Ab Initio "
    "expression. Propose SQL only, with a one-line note on the semantics "
    "to check (nulls, types, rounding). Do not claim the suggestion is "
    "correct — it must be tested against the graph's expected output "
    "before use. Explain only from what is supplied below."
)


def build_graph_prompt(context_text: str, question: str | None = None) -> list[dict]:
    """Prompt asking the LLM to explain a job from its structure."""
    user = (
        "Mode: graph\n"
        "Explain this migrated job in plain language for a data engineer.\n"
        + (f"Question to answer: {question}\n" if question else "")
        + "\n"
        + context_text
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def build_failure_prompt(summary_text: str, question: str | None = None) -> list[dict]:
    """Prompt asking the LLM to explain a test failure from counts only.

    ``summary_text`` must contain counts (expected/actual rows, missing
    / extra counts, column names) — never full row data, unless the
    caller explicitly opted in and says so in the text.
    """
    user = (
        "Mode: failure\n"
        "Explain this test failure and suggest what to check first. "
        "Use only the counts and column names below.\n"
        + (f"Question to answer: {question}\n" if question else "")
        + "\n"
        + summary_text
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def build_suggest_prompt(
    expression: str,
    component: str | None,
    context_text: str,
) -> list[dict]:
    """Prompt asking for a SQL *suggestion* for one unsupported item."""
    user = (
        "Mode: suggest\n"
        "Suggest an ANSI SQL translation for this unsupported Ab Initio "
        "expression/component. This is a SUGGESTION ONLY — it will not "
        "be applied automatically.\n"
        f"Component: {component or '(not specified)'}\n"
        f"Expression: {expression}\n"
        "\n"
        + context_text
    )
    return [
        {"role": "system", "content": _SUGGEST_SYSTEM},
        {"role": "user", "content": user},
    ]
