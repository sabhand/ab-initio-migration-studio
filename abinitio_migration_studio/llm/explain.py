"""Explain a generated job with an optional LLM — suggestions only.

What this module does
---------------------
Builds a *structure-only* summary of a generated job (component names
and types, transform expressions, generated SQL, detected patterns,
row counts) and asks a configured LLM to explain it. The LLM's answer
is returned to the caller and printed — it is never written into
generated SQL, config, or any other file. ``ExplainResult.applied``
is always ``False``.

Privacy guardrails (see also README "Optional LLM explain")
------------------------------------------------------------
* By default, **no input CSV data is sent**: no input rows, no
  expected/actual row values. ``load_job_context`` never opens an
  input or expected-output CSV.
* Failure mode sends **counts only** (expected/actual rows, missing
  and extra *counts*, column names). Full differing rows are sent
  only when the caller passes ``allow_data=True`` — an explicit
  opt-in — and then at most 5 rows per side, and the result records
  that data was included.
* File paths are not sent: the summary uses job/graph *names* and
  table names, not absolute paths. (The one exception is the
  ``allow_data`` failure summary, which still contains no paths.)
* The API key is never part of a prompt or a payload; see
  ``provider.build_chat_payload``.

If no LLM is configured, :func:`explain_job` raises
``LlmNotConfiguredError`` — the CLI and UI turn that into a clear
"LLM not configured" message and the rest of the tool is unaffected.

Job context sources
-------------------
The job directory (``generated/<job>/``) is the primary source:
``config/job.yaml`` (job name, inputs/outputs as table names),
``*.sql``, and ``patterns_detected.json``. Graph structure comes from
the original graph file named in ``job.yaml`` (parsed with the normal
deterministic parser) when it still exists, or from an IR file
(``<job>.ir.json`` / ``graph.ir.json``) if one is present — the IR
step is a planned v2 addition, so this is a forward-compatible
fallback, not a requirement.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..parser.graph_parser import Graph, parse_graph
from ..validator.test_harness import _normalise, compare_csvs
from . import prompts
from .provider import (
    LlmConfig,
    LlmNotConfiguredError,
    get_client,
    load_config_from_env,
)

__all__ = [
    "DISCLAIMER",
    "ExplainResult",
    "FailureSummary",
    "JobContext",
    "explain_job",
    "load_job_context",
]

ROOT = Path(__file__).resolve().parents[2]

DISCLAIMER = (
    "AI-generated explanation — unverified. Review it against the "
    "generated SQL and the graph before acting on it. It was not "
    "written into any generated file."
)

_SUGGESTION_LABEL = (
    "SUGGESTION — NOT APPLIED\n"
    "This is a suggestion only. It was NOT written into any generated "
    "SQL. Test it with the harness before using it.\n\n"
)

_MAX_SQL_CHARS = 6000
_MAX_DATA_ROWS = 5


@dataclass
class JobContext:
    """Structure-only summary of a generated job (no input data)."""

    job_name: str
    job_dir: Path
    graph_name: str = ""
    components: list[dict] = field(default_factory=list)
    connections: list[dict] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    parameters: list[str] = field(default_factory=list)
    sql: str = ""
    patterns: list[dict] = field(default_factory=list)
    source: str = ""  # "graph" | "ir" | "job-only"

    def text(self) -> str:
        """Deterministic plain-text summary sent to the LLM."""
        lines = [f"Job: {self.job_name}"]
        if self.graph_name:
            lines.append(f"Graph: {self.graph_name}")
        lines.append(f"Structure source: {self.source}")
        if self.inputs:
            lines.append("Inputs (tables): " + ", ".join(self.inputs))
        if self.outputs:
            lines.append("Outputs (tables): " + ", ".join(self.outputs))
        if self.parameters:
            lines.append("Parameters: " + ", ".join(self.parameters))
        lines.append(f"Components ({len(self.components)}):")
        for comp in self.components:
            detail = f"  - {comp.get('name')} ({comp.get('type')})"
            keys = comp.get("keys") or []
            if keys:
                detail += f" keys={','.join(keys)}"
            rules = comp.get("transform_rules") or []
            for rule in rules:
                detail += f"\n      {rule.get('output_field')} :: {rule.get('expression')}"
            if comp.get("expression"):
                detail += f"\n      filter: {comp['expression']}"
            aggregates = comp.get("aggregates") or []
            for agg in aggregates:
                detail += (
                    f"\n      aggregate: {agg.get('function')}({agg.get('field')})"
                    f" as {agg.get('output')}"
                )
            dml = comp.get("dml_fields") or []
            if dml:
                detail += "\n      fields: " + ", ".join(
                    f"{f.get('name')}:{f.get('type')}" for f in dml
                )
            lines.append(detail)
        lines.append(f"Connections ({len(self.connections)}):")
        for conn in self.connections:
            lines.append(
                f"  - {conn.get('from')} -> {conn.get('to')}"
            )
        if self.patterns:
            lines.append("Detected patterns:")
            for pat in self.patterns:
                lines.append(
                    f"  - {pat.get('name')} (confidence {pat.get('confidence')})"
                )
        if self.sql:
            sql = self.sql
            truncated = len(sql) > _MAX_SQL_CHARS
            if truncated:
                sql = sql[:_MAX_SQL_CHARS]
            lines.append("Generated SQL:")
            lines.append(sql)
            if truncated:
                lines.append(f"[SQL truncated to {_MAX_SQL_CHARS} characters]")
        return "\n".join(lines)

    def sent_summary(self) -> dict:
        """What was sent to the LLM — keys/counts only, no data."""
        return {
            "job_name": self.job_name,
            "components": len(self.components),
            "connections": len(self.connections),
            "inputs": self.inputs,
            "outputs": self.outputs,
            "patterns": [p.get("name") for p in self.patterns],
            "includes_input_data": False,
            "includes_row_values": False,
        }


def _graph_to_context(graph: Graph) -> tuple[list[dict], list[dict]]:
    components = []
    for comp in graph.components.values():
        components.append(
            {
                "name": comp.name,
                "type": comp.type,
                "keys": list(comp.keys),
                "transform_rules": [
                    {"output_field": r.output_field, "expression": r.expression}
                    for r in comp.transform_rules
                ],
                "expression": comp.expression,
                "aggregates": [
                    {
                        "output": a.output,
                        "function": a.function,
                        "field": a.field,
                    }
                    for a in comp.aggregates
                ],
                "dml_fields": (
                    [
                        {"name": f.name, "type": f.type}
                        for f in comp.dml.fields
                    ]
                    if comp.dml is not None
                    else []
                ),
            }
        )
    connections = [
        {
            "from": f"{c.source_component}.{c.source_port}",
            "to": f"{c.target_component}.{c.target_port}",
        }
        for c in graph.connections
    ]
    return components, connections


def _ir_to_context(ir: dict) -> tuple[list[dict], list[dict], str]:
    """Read components/connections from an IR JSON file (v2 format).

    Accepts the planned ``<job>.ir.json`` shape: top-level
    ``graph.name``, ``components`` (list of dicts with name/type/keys/
    transform_rules/expression/aggregates/dml_fields) and
    ``connections`` (list of ``{"from": ..., "to": ...}``). Unknown
    extra keys are ignored.
    """
    graph = ir.get("graph") or {}
    components = []
    for comp in ir.get("components") or []:
        components.append(
            {
                "name": comp.get("name", ""),
                "type": comp.get("type", ""),
                "keys": list(comp.get("keys") or []),
                "transform_rules": list(comp.get("transform_rules") or []),
                "expression": comp.get("expression"),
                "aggregates": list(comp.get("aggregates") or []),
                "dml_fields": list(comp.get("dml_fields") or []),
            }
        )
    connections = [
        {"from": c.get("from", ""), "to": c.get("to", "")}
        for c in (ir.get("connections") or [])
    ]
    return components, connections, str(graph.get("name", ""))


def load_job_context(
    job_dir: str | Path, graph_path: str | Path | None = None
) -> JobContext:
    """Load a structure-only context for a generated job directory.

    Never opens input or expected-output CSVs. Raises
    ``FileNotFoundError`` if the job directory or its
    ``config/job.yaml`` is missing.
    """
    job_dir = Path(job_dir)
    if not job_dir.is_dir():
        raise FileNotFoundError(f"No generated job found: {job_dir}")
    job_yaml_path = job_dir / "config" / "job.yaml"
    if not job_yaml_path.exists():
        raise FileNotFoundError(
            f"Job manifest not found: {job_yaml_path} — migrate the job first."
        )
    job = yaml.safe_load(job_yaml_path.read_text(encoding="utf-8")) or {}
    job_name = str(job.get("job_name") or job_dir.name)

    sql_files = sorted(job_dir.glob("*.sql"))
    sql = sql_files[0].read_text(encoding="utf-8") if sql_files else ""

    patterns: list[dict] = []
    patterns_path = job_dir / "patterns_detected.json"
    if patterns_path.exists():
        try:
            payload = json.loads(patterns_path.read_text(encoding="utf-8"))
            patterns = [
                {"name": p.get("name"), "confidence": p.get("confidence")}
                for p in payload.get("patterns", [])
                if p.get("detected")
            ]
        except (ValueError, OSError):
            patterns = []

    ctx = JobContext(
        job_name=job_name,
        job_dir=job_dir,
        inputs=[str(i.get("table")) for i in job.get("inputs", [])],
        outputs=[str(o.get("table")) for o in job.get("outputs", [])],
        parameters=sorted(str(k) for k in (job.get("parameters") or {})),
        sql=sql,
        patterns=patterns,
    )

    # Graph structure: explicit --graph first, then an IR file if one
    # exists, then the graph named in job.yaml, then job-only fallback.
    ir_files = sorted(job_dir.glob("*.ir.json")) + sorted(
        job_dir.glob("graph.ir.json")
    )
    if graph_path is not None:
        graph = parse_graph(graph_path)
        ctx.components, ctx.connections = _graph_to_context(graph)
        ctx.graph_name = graph.name
        ctx.source = "graph"
    elif ir_files:
        ir = json.loads(ir_files[0].read_text(encoding="utf-8"))
        ctx.components, ctx.connections, ctx.graph_name = _ir_to_context(ir)
        ctx.source = "ir"
    else:
        graph_rel = job.get("graph")
        graph_file = None
        if graph_rel:
            for candidate in (Path(graph_rel), ROOT / graph_rel, job_dir / graph_rel):
                if candidate.exists():
                    graph_file = candidate
                    break
        if graph_file is not None:
            graph = parse_graph(graph_file)
            ctx.components, ctx.connections = _graph_to_context(graph)
            ctx.graph_name = graph.name
            ctx.source = "graph"
        else:
            ctx.source = "job-only"
    return ctx


@dataclass
class FailureSummary:
    """Counts-only summary of a test failure (no row values by default)."""

    expected_rows: int
    actual_rows: int
    missing_count: int
    extra_count: int
    columns: list[str]
    message: str = ""
    included_rows: list[dict] = field(default_factory=list)

    def text(self) -> str:
        lines = [
            "Test result: FAIL",
            f"Expected rows: {self.expected_rows}",
            f"Actual rows: {self.actual_rows}",
            f"Missing rows (in expected, not in actual): {self.missing_count}",
            f"Extra rows (in actual, not in expected): {self.extra_count}",
        ]
        if self.columns:
            lines.append("Columns: " + ", ".join(self.columns))
        if self.message:
            lines.append(f"Note: {self.message}")
        if self.included_rows:
            lines.append(
                "Sample differing rows (explicitly opted in by the user):"
            )
            for row in self.included_rows:
                lines.append(
                    f"  - {row.get('kind')}: "
                    + ", ".join(str(v) for v in row.get("values", []))
                )
        else:
            lines.append(
                "No row values included — counts only, by default."
            )
        return "\n".join(lines)


def summarise_failure(
    expected: str | Path,
    actual: str | Path,
    *,
    allow_data: bool = False,
) -> FailureSummary:
    """Summarise a test diff from two CSVs, counts only by default.

    Counts are full counts, not the first-10 rows ``compare_csvs``
    returns in its ``missing``/``extra`` lists: they are recomputed
    here with the harness's own normalisation so a large diff is not
    under-reported.
    """
    result = compare_csvs(expected, actual)
    expected_counts: Counter = Counter()
    actual_counts: Counter = Counter()
    for path, counts in ((expected, expected_counts), (actual, actual_counts)):
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            columns = reader.fieldnames or []
            for row in reader:
                counts[
                    tuple(_normalise(row.get(col)) for col in columns)
                ] += 1
    missing_count = sum((expected_counts - actual_counts).values())
    extra_count = sum((actual_counts - expected_counts).values())
    included: list[dict] = []
    if allow_data:
        for row in result.missing[:_MAX_DATA_ROWS]:
            included.append({"kind": "missing", "values": list(row)})
        for row in result.extra[:_MAX_DATA_ROWS]:
            included.append({"kind": "extra", "values": list(row)})
    return FailureSummary(
        expected_rows=result.expected_rows,
        actual_rows=result.actual_rows,
        missing_count=missing_count,
        extra_count=extra_count,
        columns=list(result.columns),
        message=result.message,
        included_rows=included,
    )


@dataclass
class ExplainResult:
    """The LLM's answer plus provenance. ``applied`` is always False."""

    mode: str
    job_name: str
    provider: str
    model: str
    answer: str
    disclaimer: str = DISCLAIMER
    sent: dict = field(default_factory=dict)
    applied: bool = False


def explain_job(
    job_dir: str | Path,
    *,
    mode: str = "graph",
    question: str | None = None,
    expression: str | None = None,
    component: str | None = None,
    expected: str | Path | None = None,
    actual: str | Path | None = None,
    allow_data: bool = False,
    graph_path: str | Path | None = None,
    config: LlmConfig | None = None,
    client=None,
) -> ExplainResult:
    """Explain a job with the LLM. Returns the answer; writes nothing.

    Modes: ``graph`` (explain the job), ``failure`` (explain a test
    diff — needs ``expected`` and ``actual`` CSVs, counts only unless
    ``allow_data=True``), ``suggest`` (suggest SQL for one unsupported
    ``expression`` — labelled SUGGESTION — NOT APPLIED).

    Raises ``LlmNotConfiguredError`` when no LLM is configured and
    ``ValueError`` for a bad mode or a missing ``expression`` in
    suggest mode. The deterministic pipeline is untouched: this
    function only reads the job directory.
    """
    if mode not in ("graph", "failure", "suggest"):
        raise ValueError(
            f"Unknown explain mode {mode!r}; use graph, failure or suggest."
        )
    if mode == "suggest" and not (expression or "").strip():
        raise ValueError("Suggest mode needs --expression <text>.")

    resolved_config = config or load_config_from_env()
    resolved_client = client or get_client(resolved_config)
    ctx = load_job_context(job_dir, graph_path=graph_path)
    sent = ctx.sent_summary()

    if mode == "graph":
        messages = prompts.build_graph_prompt(ctx.text(), question)
    elif mode == "failure":
        if expected is None or actual is None:
            raise ValueError(
                "Failure mode needs --expected <csv> and --actual <csv>."
            )
        summary = summarise_failure(expected, actual, allow_data=allow_data)
        sent["failure"] = {
            "expected_rows": summary.expected_rows,
            "actual_rows": summary.actual_rows,
            "missing_count": summary.missing_count,
            "extra_count": summary.extra_count,
            "columns": summary.columns,
            "includes_row_values": bool(summary.included_rows),
        }
        messages = prompts.build_failure_prompt(
            summary.text() + "\n\nJob summary (structure only):\n" + ctx.text(),
            question,
        )
    else:  # suggest
        messages = prompts.build_suggest_prompt(
            expression or "", component, ctx.text()
        )

    answer = resolved_client.complete(messages).strip()
    if mode == "suggest" and "SUGGESTION — NOT APPLIED" not in answer:
        answer = _SUGGESTION_LABEL + answer
    return ExplainResult(
        mode=mode,
        job_name=ctx.job_name,
        provider=resolved_config.provider,
        model=resolved_config.model,
        answer=answer,
        sent=sent,
        applied=False,
    )
