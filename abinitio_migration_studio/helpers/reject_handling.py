"""Reject / error-row handling helpers.

Used when the ``filter_with_reject_flow`` pattern is detected: split a
stream into accepted and rejected rows, and persist the rejects with a
reason so they can be inspected and reprocessed.
"""

from __future__ import annotations

from collections.abc import Callable

__all__ = ["split_rejects", "write_rejects"]


def split_rejects(
    rows: list[dict], accept: Callable[[dict], bool], reason: str = "rejected"
) -> tuple[list[dict], list[dict]]:
    """Split ``rows`` into ``(accepted, rejected)`` using ``accept``.

    Rejected rows get an extra ``_reject_reason`` field.
    """
    accepted: list[dict] = []
    rejected: list[dict] = []
    for row in rows:
        if accept(row):
            accepted.append(row)
        else:
            bad = dict(row)
            bad["_reject_reason"] = reason
            rejected.append(bad)
    return accepted, rejected


def write_rejects(rejected: list[dict], path: str) -> str | None:
    """Write rejected rows to a CSV file; returns the path, or None if empty."""
    if not rejected:
        return None
    from .io_utils import write_csv_rows

    fieldnames = list(rejected[0].keys())
    write_csv_rows(path, rejected, fieldnames)
    return path
