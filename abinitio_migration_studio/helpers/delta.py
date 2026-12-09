"""Incremental / delta-load helpers.

Used when the ``incremental_delta_load`` pattern is detected: compare a
new batch against the previous load and classify rows as inserts,
updates, or unchanged. Only inserts + updates need to be applied
downstream.
"""

from __future__ import annotations

__all__ = ["detect_new_changed", "delta_summary"]


def detect_new_changed(
    new_rows: list[dict],
    old_rows: list[dict],
    key_fields: list[str],
    compare_fields: list[str],
) -> dict[str, list[dict]]:
    """Classify ``new_rows`` against ``old_rows``.

    Returns ``{"inserts": [...], "updates": [...], "unchanged": [...]}``.
    A row is an *update* when its key exists in the old data but any
    ``compare_fields`` value differs (compared as strings); otherwise
    it is *unchanged*. Rows whose key is absent are *inserts*.
    """
    old_by_key = {
        tuple(r.get(f) for f in key_fields): r for r in old_rows
    }
    inserts, updates, unchanged = [], [], []
    for row in new_rows:
        key = tuple(row.get(f) for f in key_fields)
        old = old_by_key.get(key)
        if old is None:
            inserts.append(row)
        elif any(
            str(row.get(f)) != str(old.get(f)) for f in compare_fields
        ):
            updates.append(row)
        else:
            unchanged.append(row)
    return {"inserts": inserts, "updates": updates, "unchanged": unchanged}


def delta_summary(delta: dict[str, list[dict]]) -> dict[str, int]:
    """Row counts per delta class."""
    return {kind: len(rows) for kind, rows in delta.items()}
