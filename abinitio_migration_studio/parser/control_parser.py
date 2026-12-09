"""Parser for Ab Initio control files (.ctl).

A control file is INI-style with three sections::

    [INPUT]
    INPUT_CUSTOMERS = ${DATA_DIR}/customers.csv

    [OUTPUT]
    OUTPUT_SUMMARY = ${OUTPUT_DIR}/summary.csv

    [PARAMETERS]
    DATA_DIR = examples/sample_customer_orders/input
    OUTPUT_DIR = generated/sample_customer_orders/output

Values may reference parameters with ``${NAME}``. Substitution is
resolved by :func:`resolve_parameters`, which also applies override
values and falls back to environment variables.
"""

from __future__ import annotations

import configparser
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["ControlFile", "parse_control_file", "resolve_parameters"]

_PARAM_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


@dataclass
class ControlFile:
    """A parsed .ctl file."""

    inputs: dict[str, str] = field(default_factory=dict)
    outputs: dict[str, str] = field(default_factory=dict)
    parameters: dict[str, str] = field(default_factory=dict)
    source_path: Path | None = None


def _read_ini(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str  # keep key case exactly as written
    read = parser.read(path, encoding="utf-8")
    if not read:
        raise FileNotFoundError(f"Control file not found: {path}")
    return parser


def parse_control_file(path: str | Path) -> ControlFile:
    """Parse a .ctl file. Unknown sections are ignored with their keys kept
    under ``parameters`` only if they are named [PARAMETERS]; other sections
    are ignored."""
    path = Path(path)
    parser = _read_ini(path)
    if not parser.sections():
        raise ValueError(f"Control file has no sections: {path}")
    return ControlFile(
        inputs=dict(parser["INPUT"]) if parser.has_section("INPUT") else {},
        outputs=dict(parser["OUTPUT"]) if parser.has_section("OUTPUT") else {},
        parameters=(
            dict(parser["PARAMETERS"]) if parser.has_section("PARAMETERS") else {}
        ),
        source_path=path,
    )


def resolve_parameters(
    control: ControlFile,
    overrides: dict[str, str] | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """Merge [PARAMETERS] + [INPUT] + [OUTPUT], apply overrides, then
    resolve ``${NAME}`` references.

    Precedence (highest last): parameters < inputs/outputs < overrides <
    ``extra``. A reference that is still unresolved after substitution is
    looked up in the process environment; if it is nowhere, a
    :class:`ValueError` names the missing parameter.
    """
    merged: dict[str, str] = {}
    merged.update(control.parameters)
    merged.update(control.inputs)
    merged.update(control.outputs)
    if overrides:
        merged.update(overrides)
    if extra:
        merged.update(extra)

    for _ in range(10):  # iterative so chained references resolve
        changed = False
        for key, value in list(merged.items()):
            def _replace(match: re.Match[str]) -> str:
                name = match.group(1)
                if name in merged:
                    return merged[name]
                if name in os.environ:
                    return os.environ[name]
                raise ValueError(
                    f"Unresolved parameter ${{{name}}} referenced in "
                    f"control value for {key!r}. Define it in [PARAMETERS], "
                    "in the override file, or as an environment variable."
                )

            new_value = _PARAM_RE.sub(_replace, value)
            if new_value != value:
                merged[key] = new_value
                changed = True
        if not changed:
            break
    else:
        raise ValueError("Parameter substitution did not converge (circular reference?).")

    still_unresolved = [k for k, v in merged.items() if _PARAM_RE.search(v)]
    if still_unresolved:
        raise ValueError(
            "Unresolved parameters remain after substitution: "
            + ", ".join(still_unresolved)
        )
    return merged
