# Generated copy of abinitio_migration_studio.helpers.aggregation.
# Source of truth is the package; regenerate after editing it there.
"""Aggregation helpers (pure-Python equivalents of Rollup).

Used when the ``aggregation_summary`` or ``join_then_aggregate``
patterns are detected — handy for unit-testing rollup logic without
Spark, or for small local runs.
"""

from __future__ import annotations

from collections import defaultdict

__all__ = ["group_by_sum", "group_by_count", "rollup"]


def group_by_sum(
    rows: list[dict], key_fields: list[str], value_field: str
) -> dict[tuple, float]:
    """Sum ``value_field`` per ``key_fields`` tuple. Non-numeric values count as 0."""
    totals: dict[tuple, float] = defaultdict(float)
    for row in rows:
        try:
            value = float(row.get(value_field) or 0)
        except (TypeError, ValueError):
            value = 0.0
        totals[tuple(row.get(f) for f in key_fields)] += value
    return dict(totals)


def group_by_count(rows: list[dict], key_fields: list[str]) -> dict[tuple, int]:
    """Count rows per ``key_fields`` tuple."""
    counts: dict[tuple, int] = defaultdict(int)
    for row in rows:
        counts[tuple(row.get(f) for f in key_fields)] += 1
    return dict(counts)


def rollup(
    rows: list[dict],
    key_fields: list[str],
    aggregations: dict[str, tuple[str, str]],
) -> list[dict]:
    """Roll rows up by ``key_fields``.

    ``aggregations`` maps ``output_field -> (function, source_field)``
    where function is ``sum`` or ``count``. Returns one dict per group
    with the key fields plus the aggregation outputs.
    """
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        groups[tuple(row.get(f) for f in key_fields)].append(row)
    result = []
    for key, members in groups.items():
        out = dict(zip(key_fields, key))
        for output_field, (fn, source) in aggregations.items():
            if fn == "sum":
                out[output_field] = sum(
                    float(m.get(source) or 0) for m in members
                )
            elif fn == "count":
                out[output_field] = (
                    len(members) if source == "*"
                    else sum(1 for m in members if m.get(source) not in (None, ""))
                )
            else:
                raise ValueError(f"Unsupported aggregation {fn!r}; use sum/count.")
        result.append(out)
    return result
