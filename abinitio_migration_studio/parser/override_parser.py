"""Parser for Ab Initio override files (.ovr).

An override file is INI-style. Keys before any section header apply to
every environment; each ``[env]`` section holds overrides for that
environment (``dev`` / ``test`` / ``prod`` by convention)::

    DATA_DIR = /data/shared/input

    [dev]
    DATA_DIR = examples/sample_customer_orders/input
    OUTPUT_DIR = generated/sample_customer_orders/output

    [prod]
    DATA_DIR = /data/prod/input
    OUTPUT_DIR = /data/prod/output

:func:`parse_override_file` returns ``{env_name: {key: value}}`` with the
default (section-less) keys under the empty-string key ``""``.
:func:`overrides_for_env` merges the defaults with one environment's
section.
"""

from __future__ import annotations

import configparser
from pathlib import Path

__all__ = ["parse_override_file", "overrides_for_env"]


def parse_override_file(path: str | Path) -> dict[str, dict[str, str]]:
    """Parse an .ovr file into ``{env: {key: value}}``.

    Section names are lower-cased (``[DEV]`` and ``[dev]`` are the same
    environment). Keys before the first section header land under ``""``.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Override file not found: {path}")
    text = path.read_text(encoding="utf-8")
    # configparser requires a section header; prepend a dummy one when the
    # file starts with bare key=value lines.
    stripped = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith(("#", ";"))]
    if stripped and not stripped[0].strip().startswith("["):
        text = "[__default__]\n" + text
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read_string(text)
    result: dict[str, dict[str, str]] = {}
    for section in parser.sections():
        key = "" if section == "__default__" else section.lower()
        result[key] = dict(parser[section])
    return result


def overrides_for_env(
    overrides: dict[str, dict[str, str]], env: str
) -> dict[str, str]:
    """Merge the default (section-less) overrides with ``env``'s section."""
    merged: dict[str, str] = {}
    merged.update(overrides.get("", {}))
    merged.update(overrides.get(env.lower(), {}))
    return merged
