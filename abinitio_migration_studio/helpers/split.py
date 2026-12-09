"""Fan-out / split helpers.

Used when the ``fan_out_split`` pattern is detected: split one stream
into several named branches by predicate, or partition it by a key
value, so each branch can be written to its own output.
"""

from __future__ import annotations

from collections.abc import Callable

__all__ = ["split_rows", "partition_by"]


def split_rows(
    rows: list[dict], predicates: dict[str, Callable[[dict], bool]]
) -> dict[str, list[dict]]:
    """Split ``rows`` into named branches.

    ``predicates`` maps ``branch_name -> predicate``. A row goes to the
    *first* branch whose predicate matches; rows matching none go to
    the ``"_unmatched"`` branch.
    """
    branches: dict[str, list[dict]] = {name: [] for name in predicates}
    branches["_unmatched"] = []
    for row in rows:
        matched = False
        for name, predicate in predicates.items():
            if predicate(row):
                branches[name].append(row)
                matched = True
                break
        if not matched:
            branches["_unmatched"].append(row)
    return branches


def partition_by(rows: list[dict], key_field: str) -> dict[str, list[dict]]:
    """Partition ``rows`` by the value of ``key_field``."""
    partitions: dict[str, list[dict]] = {}
    for row in rows:
        partitions.setdefault(str(row.get(key_field)), []).append(row)
    return partitions
