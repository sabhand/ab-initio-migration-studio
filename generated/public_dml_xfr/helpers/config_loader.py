# Generated copy of abinitio_migration_studio.helpers.config_loader.
# Source of truth is the package; regenerate after editing it there.
"""Config loading for generated migration jobs.

Loads ``config/env.yaml`` and ``config/job.yaml``, selects one
environment, and resolves ``${PARAM}`` references. Used by both the
PySpark script and the local (sqlite3) runner — the scripts never
hard-code paths, table names, or parameters.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

__all__ = [
    "load_env_config",
    "load_job_config",
    "resolve_params",
    "input_paths_for_env",
    "output_paths_for_env",
]

_PARAM_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def load_yaml(path: str | Path) -> dict:
    """Load a YAML file into a dict (empty dict for an empty file)."""
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_env_config(config_dir: str | Path, env: str) -> dict:
    """Return the resolved parameter dict for ``env`` from env.yaml.

    Raises KeyError if the environment is not defined.
    """
    data = load_yaml(Path(config_dir) / "env.yaml")
    environments = data.get("environments", {})
    if env not in environments:
        raise KeyError(
            f"Environment {env!r} not found in env.yaml; available: "
            + ", ".join(sorted(environments))
        )
    return resolve_params(dict(environments[env].get("parameters", {})))


def load_job_config(config_dir: str | Path) -> dict:
    """Load job.yaml (job name, inputs, outputs, sql/script file names)."""
    return load_yaml(Path(config_dir) / "job.yaml")


def resolve_params(params: dict[str, str]) -> dict[str, str]:
    """Resolve ``${NAME}`` references inside a parameter dict.

    A reference is looked up in the dict itself first, then in the
    process environment. Unresolved references raise ValueError.
    """
    merged = dict(params)
    for _ in range(10):
        changed = False
        for key, value in list(merged.items()):
            def _replace(match: re.Match[str]) -> str:
                name = match.group(1)
                if name in merged:
                    return merged[name]
                if name in os.environ:
                    return os.environ[name]
                raise ValueError(f"Unresolved parameter ${{{name}}} in {key!r}.")

            new_value = _PARAM_RE.sub(_replace, str(value))
            if new_value != str(value):
                merged[key] = new_value
                changed = True
        if not changed:
            break
    return merged


def input_paths_for_env(job: dict, env_params: dict[str, str]) -> dict[str, str]:
    """Map input table name -> concrete file path for this environment.

    The path comes from the environment parameter named in the job
    config (``parameter``), falling back to the job's default ``path``.
    """
    paths = {}
    for inp in job.get("inputs", []):
        param = inp.get("parameter") or ""
        paths[inp["table"]] = env_params.get(param, inp["path"])
    return paths


def output_paths_for_env(job: dict, env_params: dict[str, str]) -> dict[str, str]:
    """Map output table name -> concrete file path for this environment."""
    paths = {}
    for out in job.get("outputs", []):
        param = out.get("parameter") or ""
        paths[out["table"]] = env_params.get(param, out["path"])
    return paths
