"""Generate config files, the pattern report, and helper copies.

Outputs for a migrated job ``<job>`` under ``generated/<job>/``:

* ``config/env.yaml`` — one section per environment (dev/test/prod),
  each with fully resolved parameters plus input/output directories.
* ``config/job.yaml`` — the job manifest: inputs, outputs, SQL and
  script file names, parameters for the selected environment. The
  generated scripts are driven entirely by this file.
* ``PATTERNS.md`` + ``patterns_detected.json`` — what the pattern
  detector found (and did not find), with confidence and evidence.
* ``helpers/`` — copies of the shared helper modules: always
  ``config_loader``, ``io_utils`` and ``logging_utils``, plus one
  module per detected pattern (see ``patterns.detector.PATTERN_HELPERS``).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import yaml

import abinitio_migration_studio.helpers as _helpers_pkg
from ..parser.control_parser import ControlFile, resolve_parameters
from ..parser.override_parser import overrides_for_env
from ..patterns.detector import ALWAYS_HELPERS, PATTERN_HELPERS, PatternDetection
from ..translator.sql_translator import SqlResult

__all__ = [
    "generate_env_yaml",
    "generate_job_yaml",
    "generate_pattern_report",
    "copy_helpers",
]


def _env_names(overrides_by_env: dict[str, dict[str, str]]) -> list[str]:
    names = ["dev", "test", "prod"]
    for env in sorted(overrides_by_env):
        if env and env not in names:
            names.append(env)
    return names


def generate_env_yaml(
    job_name: str,
    control: ControlFile,
    overrides_by_env: dict[str, dict[str, str]],
) -> str:
    """Build the env.yaml text (all environments, resolved parameters)."""
    environments: dict[str, dict] = {}
    for env in _env_names(overrides_by_env):
        resolved = resolve_parameters(
            control, overrides_for_env(overrides_by_env, env)
        )
        input_paths = [v for k, v in resolved.items() if k in control.inputs]
        output_paths = [v for k, v in resolved.items() if k in control.outputs]
        environments[env] = {
            "input_dir": str(Path(input_paths[0]).parent) if input_paths else "",
            "output_dir": str(Path(output_paths[0]).parent) if output_paths else "",
            "parameters": resolved,
        }
    data = {
        "job_name": job_name,
        "environments": environments,
        "spark": {
            "app_name": job_name,
            "master": "local[*]",
            "shuffle_partitions": "200",
        },
    }
    return yaml.safe_dump(data, sort_keys=False, default_flow_style=False)


def generate_job_yaml(
    job_name: str,
    sql_result: SqlResult,
    graph_path: Path,
    control_path: Path,
    override_path: Path | None,
    env: str,
    resolved_params: dict[str, str],
    sql_filename: str,
    script_filename: str,
    local_script_filename: str,
) -> str:
    """Build the job.yaml manifest text for the selected environment."""
    inputs = []
    for inp in sql_result.inputs:
        inputs.append(
            {
                "component": inp.component,
                "name": inp.name,
                "path": inp.path,
                "parameter": inp.parameter,
                "table": inp.table,
                "format": inp.format,
                "dml_file": (
                    f"dml/{inp.dml_path.name}" if inp.dml_path else None
                ),
            }
        )
    outputs = [
        {
            "component": out.component,
            "name": out.name,
            "path": out.path,
            "parameter": out.parameter,
            "table": out.table,
            "format": out.format,
        }
        for out in sql_result.outputs
    ]
    data = {
        "job_name": job_name,
        "graph": str(graph_path),
        "control": str(control_path),
        "override": str(override_path) if override_path else None,
        "environment": env,
        "sql_file": sql_filename,
        "script_file": script_filename,
        "local_script_file": local_script_filename,
        "inputs": inputs,
        "outputs": outputs,
        "parameters": resolved_params,
    }
    return yaml.safe_dump(data, sort_keys=False, default_flow_style=False)


def generate_pattern_report(
    out_dir: Path,
    job_name: str,
    detections: list[PatternDetection],
) -> tuple[Path, Path]:
    """Write ``PATTERNS.md`` and ``patterns_detected.json`` into ``out_dir``.

    Every known pattern is listed; detected ones carry confidence,
    evidence, the CTEs involved and the helper files created, while
    not-detected ones say why the detector did not fire.
    """
    detected = [d for d in detections if d.detected]
    not_detected = [d for d in detections if not d.detected]
    payload = {
        "job_name": job_name,
        "generated_on": date.today().isoformat(),
        "patterns": [d.to_dict() for d in detections],
    }
    json_path = out_dir / "patterns_detected.json"
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    lines = [
        f"# Pattern report — {job_name}",
        "",
        f"Generated on {date.today().isoformat()} by Ab Initio Migration Studio.",
        "Patterns are detected from the graph structure (components,",
        "connections, transforms, filters, joins) — never from the job name.",
        "A pattern listed as *not detected* was checked and did not meet",
        "its confidence threshold; it is not claimed.",
        "",
        f"## Detected ({len(detected)})",
        "",
    ]
    if not detected:
        lines.append("No patterns were detected with confidence >= 0.6.")
        lines.append("")
    for d in detected:
        lines += [
            f"### {d.name} — confidence {d.confidence:.2f}",
            "",
            f"{d.description}",
            "",
            "**Evidence:**",
            "",
        ]
        lines += [f"- {e}" for e in d.evidence]
        lines += [
            "",
            f"**Components:** {', '.join(d.components) if d.components else '—'}",
            f"**SQL/CTEs:** {', '.join(d.sql_ctes) if d.sql_ctes else '—'}",
            f"**Helper files:** {', '.join(d.helper_files) if d.helper_files else '—'}",
            "",
        ]
    lines += [f"## Not detected ({len(not_detected)})", ""]
    for d in not_detected:
        reason = d.evidence[0] if d.evidence else "No evidence."
        lines.append(f"- **{d.name}** — {reason}")
    lines += [
        "",
        "## Adding a new pattern",
        "",
        "1. Add a `_detect_<name>` function in "
        "`abinitio_migration_studio/patterns/detector.py`.",
        "2. Register it in `_DETECTORS` and describe it in "
        "`PATTERN_DESCRIPTIONS`.",
        "3. Map it to helper modules in `PATTERN_HELPERS` if it needs any.",
        "4. Document it in README.md under “Pattern detection”.",
        "5. Add a test in `tests/test_patterns.py` with a fixture graph.",
        "",
    ]
    md_path = out_dir / "PATTERNS.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path, json_path


def copy_helpers(out_dir: Path, detections: list[PatternDetection]) -> list[str]:
    """Copy the needed shared helper modules into ``out_dir/helpers/``.

    Always copies ``config_loader``, ``io_utils`` and ``logging_utils``;
    adds one module per detected pattern. Returns the copied module names.
    """
    needed = list(ALWAYS_HELPERS)
    for d in detections:
        if d.detected:
            for module in PATTERN_HELPERS.get(d.name, []):
                if module not in needed:
                    needed.append(module)
    helpers_dir = out_dir / "helpers"
    helpers_dir.mkdir(parents=True, exist_ok=True)
    src_dir = Path(_helpers_pkg.__file__).parent
    header = (
        "# Generated copy of abinitio_migration_studio.helpers.<module>.\n"
        "# Source of truth is the package; regenerate after editing it there.\n"
    )
    (helpers_dir / "__init__.py").write_text(
        '"""Helper modules copied in for this generated job."""\n', encoding="utf-8"
    )
    for module in needed:
        src = src_dir / f"{module}.py"
        dst = helpers_dir / f"{module}.py"
        dst.write_text(
            header.replace("<module>", module) + src.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    return needed
