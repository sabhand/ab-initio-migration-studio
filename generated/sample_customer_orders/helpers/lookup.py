# Generated copy of abinitio_migration_studio.helpers.lookup.
# Source of truth is the package; regenerate after editing it there.
"""Lookup (dimension/reference) enrichment helpers.

Used when the ``lookup_enrichment`` pattern is detected: build an
in-memory lookup from a reference dataset and enrich fact rows with it.
"""

from __future__ import annotations

__all__ = ["build_lookup", "lookup_value", "enrich_rows"]


def build_lookup(
    rows: list[dict], key_fields: list[str]
) -> dict[tuple, dict]:
    """Index ``rows`` by a tuple of ``key_fields`` values.

    Later rows overwrite earlier ones for a duplicate key; use
    :func:`dedup.dedup_rows` first if duplicates must be rejected.
    """
    lookup: dict[tuple, dict] = {}
    for row in rows:
        key = tuple(row.get(f) for f in key_fields)
        lookup[key] = row
    return lookup


def lookup_value(
    lookup: dict[tuple, dict], key_values: tuple, field: str, default=None
):
    """Return ``field`` from the lookup row for ``key_values`` (or default)."""
    row = lookup.get(tuple(key_values))
    if row is None:
        return default
    return row.get(field, default)


def enrich_rows(
    rows: list[dict],
    lookup: dict[tuple, dict],
    key_fields: list[str],
    enrich_fields: dict[str, str],
    default=None,
) -> list[dict]:
    """Add fields to each row from the lookup.

    ``enrich_fields`` maps ``output_field -> lookup_field``. Rows with no
    lookup match get ``default`` for every enriched field.
    """
    enriched = []
    for row in rows:
        new_row = dict(row)
        key = tuple(row.get(f) for f in key_fields)
        match = lookup.get(key)
        for out_field, lookup_field in enrich_fields.items():
            new_row[out_field] = (
                match.get(lookup_field, default) if match is not None else default
            )
        enriched.append(new_row)
    return enriched
