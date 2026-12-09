"""Dedup and surrogate-key helpers.

Used when the ``dedup_and_surrogate_key`` pattern is detected: remove
duplicate rows on a key and/or attach a sequential surrogate key.
"""

from __future__ import annotations

__all__ = ["dedup_rows", "add_surrogate_key"]


def dedup_rows(
    rows: list[dict], key_fields: list[str], keep: str = "first"
) -> tuple[list[dict], list[dict]]:
    """Remove duplicates on ``key_fields``.

    Returns ``(kept_rows, dropped_rows)``. ``keep`` is ``"first"`` or
    ``"last"`` (which duplicate survives).
    """
    if keep not in ("first", "last"):
        raise ValueError("keep must be 'first' or 'last'.")
    seen: dict[tuple, dict] = {}
    order: list[tuple] = []
    for row in rows:
        key = tuple(row.get(f) for f in key_fields)
        if key not in seen:
            order.append(key)
        seen[key] = row if keep == "last" else seen.get(key, row)
    kept = [seen[k] for k in order]
    kept_ids = {id(r) for r in kept}
    dropped = [r for r in rows if id(r) not in kept_ids]
    return kept, dropped


def add_surrogate_key(
    rows: list[dict], key_name: str = "sk_id", start: int = 1
) -> list[dict]:
    """Return copies of ``rows`` with a sequential integer ``key_name``.

    The key is assigned in the rows' current order — sort first if the
    key must be deterministic across runs.
    """
    out = []
    for i, row in enumerate(rows, start=start):
        new_row = dict(row)
        new_row[key_name] = i
        out.append(new_row)
    return out
