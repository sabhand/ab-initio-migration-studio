"""Slowly Changing Dimension helpers (SCD Type 1 and Type 2).

SCD handling is generated only when the ``incremental_delta_load``
pattern is detected. These are working implementations over lists of
dict rows — adapt the key / tracked-column lists to the real target
table before using them in production. In particular, Type 2 here uses
``effective_from`` / ``effective_to`` / ``is_current`` columns and the
sentinel date ``9999-12-31``.
"""

from __future__ import annotations

__all__ = ["scd1_merge", "scd2_merge"]

SENTINEL_END = "9999-12-31"


def scd1_merge(
    target_rows: list[dict],
    source_rows: list[dict],
    key_fields: list[str],
) -> tuple[list[dict], dict[str, int]]:
    """Type 1: overwrite matching target rows in place, insert new ones.

    Returns ``(merged_rows, counts)`` with counts for inserted/updated.
    """
    by_key = {tuple(r.get(f) for f in key_fields): r for r in target_rows}
    inserted = updated = 0
    for src in source_rows:
        key = tuple(src.get(f) for f in key_fields)
        if key in by_key:
            by_key[key].update(src)
            updated += 1
        else:
            by_key[key] = dict(src)
            inserted += 1
    return list(by_key.values()), {"inserted": inserted, "updated": updated}


def scd2_merge(
    target_rows: list[dict],
    source_rows: list[dict],
    key_fields: list[str],
    tracked_fields: list[str],
    effective_date: str,
) -> tuple[list[dict], dict[str, int]]:
    """Type 2: close the current version and open a new one on change.

    Only rows where a ``tracked_fields`` value changed get a new version;
    unchanged rows are left alone and new keys are inserted as current.
    Returns ``(merged_rows, counts)`` with inserted/updated/unchanged.
    """
    current = {}
    history = []
    for row in target_rows:
        if row.get("is_current"):
            current[tuple(row.get(f) for f in key_fields)] = row
        else:
            history.append(dict(row))
    inserted = updated = unchanged = 0
    for src in source_rows:
        key = tuple(src.get(f) for f in key_fields)
        cur = current.get(key)
        if cur is None:
            new_row = dict(src)
            new_row.update(
                {"effective_from": effective_date,
                 "effective_to": SENTINEL_END, "is_current": True}
            )
            history.append(new_row)
            current[key] = new_row
            inserted += 1
            continue
        if any(str(cur.get(f)) != str(src.get(f)) for f in tracked_fields):
            cur["effective_to"] = effective_date
            cur["is_current"] = False
            history.append(cur)
            new_row = dict(src)
            new_row.update(
                {"effective_from": effective_date,
                 "effective_to": SENTINEL_END, "is_current": True}
            )
            history.append(new_row)
            current[key] = new_row
            updated += 1
        else:
            unchanged += 1
    merged = history + [r for r in current.values() if r not in history]
    return merged, {"inserted": inserted, "updated": updated, "unchanged": unchanged}
