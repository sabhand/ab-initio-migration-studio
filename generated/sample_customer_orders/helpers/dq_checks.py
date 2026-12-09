# Generated copy of abinitio_migration_studio.helpers.dq_checks.
# Source of truth is the package; regenerate after editing it there.
"""Data-quality check helpers.

Used when ``filter_with_reject_flow`` or
``type_conversion_and_cleansing`` is detected. Each check returns a
``{"check": ..., "passed": bool, "failures": [...]}`` dict so a job can
log the report and decide whether to fail.
"""

from __future__ import annotations

__all__ = ["check_not_null", "check_unique", "check_range", "run_dq_checks"]


def check_not_null(
    rows: list[dict], field: str, sample_limit: int = 5
) -> dict:
    """Fail rows where ``field`` is None or an empty string."""
    failures = [
        i for i, r in enumerate(rows)
        if r.get(field) in (None, "")
    ]
    return {
        "check": f"not_null({field})",
        "passed": not failures,
        "failure_count": len(failures),
        "failure_rows": failures[:sample_limit],
    }


def check_unique(
    rows: list[dict], field: str, sample_limit: int = 5
) -> dict:
    """Fail when ``field`` has duplicate values."""
    seen: dict = {}
    failures = []
    for i, r in enumerate(rows):
        value = r.get(field)
        if value in seen:
            failures.append(i)
        else:
            seen[value] = i
    return {
        "check": f"unique({field})",
        "passed": not failures,
        "failure_count": len(failures),
        "failure_rows": failures[:sample_limit],
    }


def check_range(
    rows: list[dict], field: str, minimum=None, maximum=None, sample_limit: int = 5
) -> dict:
    """Fail rows where numeric ``field`` falls outside [minimum, maximum]."""
    failures = []
    for i, r in enumerate(rows):
        try:
            value = float(r.get(field))
        except (TypeError, ValueError):
            failures.append(i)
            continue
        if (minimum is not None and value < minimum) or (
            maximum is not None and value > maximum
        ):
            failures.append(i)
    return {
        "check": f"range({field}, {minimum}, {maximum})",
        "passed": not failures,
        "failure_count": len(failures),
        "failure_rows": failures[:sample_limit],
    }


def run_dq_checks(rows: list[dict], checks: list[dict]) -> dict:
    """Run a list of check specs and return a summary report.

    Each spec is ``{"type": "not_null"|"unique"|"range", "field": ...}``
    (range specs may also carry ``min`` / ``max``).
    """
    results = []
    for spec in checks:
        kind = spec["type"]
        if kind == "not_null":
            results.append(check_not_null(rows, spec["field"]))
        elif kind == "unique":
            results.append(check_unique(rows, spec["field"]))
        elif kind == "range":
            results.append(
                check_range(rows, spec["field"], spec.get("min"), spec.get("max"))
            )
        else:
            raise ValueError(f"Unknown DQ check type {kind!r}.")
    return {
        "row_count": len(rows),
        "checks": results,
        "passed": all(r["passed"] for r in results),
    }
