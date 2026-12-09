"""Test harness: replay the generated SQL on the graph's own input and
diff the result against expected graph output.

Usage::

    python -m abinitio_migration_studio.validator.test_harness \\
        --job generated/sample_customer_orders \\
        --input-dir examples/sample_customer_orders/input \\
        --expected examples/sample_customer_orders/expected_output.csv \\
        --generated-output generated/sample_customer_orders/output/actual.csv

The harness loads each job input CSV into an in-memory SQLite database
(table names and column types come from ``config/job.yaml`` and the
job's ``.dml`` files), executes the generated SQL file, writes the
actual output CSV, and compares it row-by-row with the expected CSV:

* column sets must match (order may differ);
* rows are compared order-insensitively by default (``--ordered`` makes
  the comparison order-sensitive — use it when the graph ends in a Sort);
* numeric values compare with a tolerance (default 1e-6), so ``61.0``
  and ``61.00`` match;
* exit code is 0 on PASS, 1 on FAIL (or 2 on a usage/setup error).

It prints row counts, the first missing/extra rows (up to 10 each),
and a PASS/FAIL verdict.
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from collections import Counter
from pathlib import Path

import yaml

__all__ = [
    "compare_csvs",
    "ComparisonResult",
    "run_harness",
    "main",
]

TOLERANCE = 1e-6


class ComparisonResult:
    """Outcome of comparing an expected CSV with an actual CSV."""

    def __init__(
        self,
        passed: bool,
        expected_rows: int,
        actual_rows: int,
        missing: list[tuple],
        extra: list[tuple],
        columns: list[str],
        message: str = "",
    ):
        self.passed = passed
        self.expected_rows = expected_rows
        self.actual_rows = actual_rows
        self.missing = missing
        self.extra = extra
        self.columns = columns
        self.message = message


def _normalise(value: str | None) -> str:
    """Canonical form for comparison: numbers as rounded floats, else stripped text."""
    if value is None:
        return ""
    text = str(value).strip()
    if text == "":
        return ""
    try:
        number = float(text)
    except ValueError:
        return text
    if number == int(number) and abs(number) < 1e15:
        return f"{int(number)}"
    return f"{round(number, 6)}"


def _rows_as_tuples(path: Path, columns: list[str]) -> list[tuple]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            return []
        return [
            tuple(_normalise(row.get(col)) for col in columns) for row in reader
        ]


def compare_csvs(
    expected_path: str | Path,
    actual_path: str | Path,
    ordered: bool = False,
    tolerance: float = TOLERANCE,
) -> ComparisonResult:
    """Compare two CSV files; see module docstring for the rules."""
    expected_path = Path(expected_path)
    actual_path = Path(actual_path)
    if not expected_path.exists():
        return ComparisonResult(False, 0, 0, [], [], [], f"Expected file not found: {expected_path}")
    if not actual_path.exists():
        return ComparisonResult(False, 0, 0, [], [], [], f"Actual file not found: {actual_path}")

    with open(expected_path, newline="", encoding="utf-8") as fh:
        expected_header = next(csv.reader(fh))
    with open(actual_path, newline="", encoding="utf-8") as fh:
        actual_header = next(csv.reader(fh))
    if set(expected_header) != set(actual_header):
        return ComparisonResult(
            False, 0, 0, [], [], expected_header,
            "Column mismatch — expected "
            f"{sorted(expected_header)}, got {sorted(actual_header)}.",
        )

    expected_rows = _rows_as_tuples(expected_path, expected_header)
    actual_rows = _rows_as_tuples(actual_path, expected_header)
    if ordered:
        missing = [r for r in expected_rows if r not in actual_rows]
        extra = [r for r in actual_rows if r not in expected_rows]
        passed = expected_rows == actual_rows
        if not passed and not missing and not extra:
            message = "Same rows, different order (use --ordered only for sorted outputs)."
            return ComparisonResult(False, len(expected_rows), len(actual_rows),
                                    [], [], expected_header, message)
    else:
        expected_counts: Counter = Counter(expected_rows)
        actual_counts: Counter = Counter(actual_rows)
        missing = list((expected_counts - actual_counts).elements())
        extra = list((actual_counts - expected_counts).elements())
        passed = not missing and not extra
    return ComparisonResult(
        passed, len(expected_rows), len(actual_rows),
        missing[:10], extra[:10], expected_header,
    )


def _infer_column_types(
    rows: list[dict], fieldnames: list[str]
) -> list[tuple[str, str]]:
    """Infer INTEGER/NUMERIC/TEXT per column from CSV values.

    Used when no .dml file is available. Without this, every column
    would be TEXT and a numeric filter such as ``salary > 900`` would
    compare lexicographically ('1000.00' < '900' as text) and silently
    drop rows.
    """
    columns: list[tuple[str, str]] = []
    for name in fieldnames:
        values = [r.get(name) for r in rows if r.get(name) not in (None, "")]
        kind = "TEXT"
        if values:
            try:
                [int(v) for v in values]
                kind = "INTEGER"
            except ValueError:
                try:
                    [float(v) for v in values]
                    kind = "NUMERIC"
                except ValueError:
                    kind = "TEXT"
        columns.append((name, kind))
    return columns


def _load_csv_into_sqlite(
    conn: sqlite3.Connection, table: str, path: Path, dml_path: Path | None
) -> int:
    """Create ``table`` (typed from DML when available) and load a CSV."""
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    columns: list[tuple[str, str]] | None = None
    if dml_path is not None and dml_path.exists():
        try:
            from ..parser.dml_parser import dml_type_to_sqlite, parse_dml

            record = parse_dml(dml_path.read_text(encoding="utf-8"))
            columns = [(f.name, dml_type_to_sqlite(f.type)) for f in record.fields]
        except Exception:
            columns = None
    if columns is None:
        columns = _infer_column_types(rows, fieldnames)
    col_defs = ", ".join(f'"{name}" {ctype}' for name, ctype in columns)
    conn.execute(f'DROP TABLE IF EXISTS "{table}"')
    conn.execute(f'CREATE TABLE "{table}" ({col_defs})')
    placeholders = ", ".join("?" for _ in columns)
    col_names = ", ".join(f'"{name}"' for name, _ in columns)
    for row in rows:
        values = [
            (None if row.get(name) in (None, "") else row.get(name))
            for name, _ in columns
        ]
        conn.execute(
            f'INSERT INTO "{table}" ({col_names}) VALUES ({placeholders})', values
        )
    return len(rows)


def run_harness(
    job_dir: str | Path,
    input_dir: str | Path | None,
    expected: str | Path,
    generated_output: str | Path,
    env: str = "dev",
    ordered: bool = False,
) -> int:
    """Run the harness for one generated job. Returns a process exit code."""
    job_dir = Path(job_dir)
    config_dir = job_dir / "config"
    job_yaml = config_dir / "job.yaml"
    if not job_yaml.exists():
        print(f"ERROR: job manifest not found: {job_yaml}", file=sys.stderr)
        return 2
    job = yaml.safe_load(job_yaml.read_text(encoding="utf-8")) or {}
    sql_file = job_dir / job.get("sql_file", f"{job.get('job_name', 'job')}.sql")
    if not sql_file.exists():
        print(f"ERROR: generated SQL not found: {sql_file}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(":memory:")
    try:
        for inp in job.get("inputs", []):
            if input_dir is not None:
                csv_path = Path(input_dir) / Path(inp["path"]).name
            else:
                csv_path = Path(inp["path"])
            if not csv_path.exists():
                print(f"ERROR: input CSV not found: {csv_path}", file=sys.stderr)
                return 2
            dml_rel = inp.get("dml_file")
            dml_path = (job_dir / dml_rel) if dml_rel else None
            count = _load_csv_into_sqlite(conn, inp["table"], csv_path, dml_path)
            print(f"Loaded {count} rows: {csv_path} -> table {inp['table']}")
        sql = sql_file.read_text(encoding="utf-8")
        cursor = conn.execute(sql)
        columns = [d[0] for d in cursor.description]
        rows = cursor.fetchall()
    finally:
        conn.close()

    out_path = Path(generated_output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {out_path}")

    result = compare_csvs(expected, out_path, ordered=ordered)
    print(f"Expected rows: {result.expected_rows}, actual rows: {result.actual_rows}")
    if result.message:
        print(f"NOTE: {result.message}")
    if result.passed:
        print("RESULT: PASS — generated SQL output matches expected graph output.")
        return 0
    print("RESULT: FAIL — generated SQL output differs from expected graph output.")
    if result.missing:
        print(f"Missing rows (in expected, not in actual) [{len(result.missing)} shown]:")
        for row in result.missing:
            print("  - " + ", ".join(f"{c}={v}" for c, v in zip(result.columns, row)))
    if result.extra:
        print(f"Extra rows (in actual, not in expected) [{len(result.extra)} shown]:")
        for row in result.extra:
            print("  + " + ", ".join(f"{c}={v}" for c, v in zip(result.columns, row)))
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Test generated SQL against expected graph output."
    )
    parser.add_argument("--job", required=True, help="Generated job directory.")
    parser.add_argument("--input-dir", default=None, help="Directory with input CSVs.")
    parser.add_argument("--expected", required=True, help="Expected output CSV.")
    parser.add_argument("--generated-output", required=True, help="Where to write the actual output CSV.")
    parser.add_argument("--env", default="dev", help="Environment (for reporting).")
    parser.add_argument("--ordered", action="store_true", help="Compare rows in order.")
    args = parser.parse_args(argv)
    return run_harness(
        args.job, args.input_dir, args.expected, args.generated_output,
        env=args.env, ordered=args.ordered,
    )


if __name__ == "__main__":
    raise SystemExit(main())
