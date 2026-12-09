# Generated copy of abinitio_migration_studio.helpers.io_utils.
# Source of truth is the package; regenerate after editing it there.
"""Small I/O utilities for generated migration jobs: CSV read/write and
SQL file loading. Format is inferred from the file extension (``.csv``,
``.parquet`` is handled by the Spark runner, not here).
"""

from __future__ import annotations

import csv
from pathlib import Path

__all__ = ["read_csv_rows", "write_csv_rows", "read_sql_file", "file_format"]


def file_format(path: str | Path) -> str:
    """Return ``csv`` or ``parquet`` from a file extension."""
    suffix = Path(path).suffix.lower()
    return {"": "csv", ".csv": "csv", ".parquet": "parquet"}.get(suffix, "csv")


def read_csv_rows(path: str | Path) -> list[dict[str, str]]:
    """Read a CSV file (with header) into a list of dict rows."""
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv_rows(path: str | Path, rows: list[dict], fieldnames: list[str]) -> None:
    """Write rows to a CSV file, creating parent directories as needed."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def read_sql_file(path: str | Path) -> str:
    """Read a SQL file, stripping a leading ``--`` header comment block."""
    return Path(path).read_text(encoding="utf-8")
