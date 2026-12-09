"""Ab Initio Migration Studio.

Convert a simplified Ab Initio graph (.mp XML export) plus its control file
(.ctl) and override file (.ovr) into:

* a SQL file with the ETL transformations (one CTE per graph component),
* a PySpark/Databricks Python script (plus a stdlib-only local runner),
* environment + job config files (YAML),
* a test harness that replays the generated SQL on the same input the
  graph used and diffs the result against expected graph output.

This tool works with a *simplified, documented* XML form of an Ab Initio
graph. It does not read Ab Initio's proprietary binary .mp files and it
does not claim to cover every Ab Initio component — see README.md.
"""

__version__ = "0.1.0"
