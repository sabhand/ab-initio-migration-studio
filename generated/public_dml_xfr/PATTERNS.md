# Pattern report — public_dml_xfr

Generated on 2026-12-09 by Ab Initio Migration Studio.
Patterns are detected from the graph structure (components,
connections, transforms, filters, joins) — never from the job name.
A pattern listed as *not detected* was checked and did not meet
its confidence threshold; it is not claimed.

## Detected (2)

### staging_to_cleanse_to_load — confidence 0.95

Raw input is cleansed (Reformat/Filter) and then loaded to an output.

**Evidence:**

- Input(s) ['IN_EMPLOYEES'] feed REFORMAT_EMPLOYEES (Reformat) which feeds Output ['OUT_EMPLOYEES'].

**Components:** REFORMAT_EMPLOYEES, OUT_EMPLOYEES
**SQL/CTEs:** reformat_employees
**Helper files:** —

### type_conversion_and_cleansing — confidence 0.85

A Reformat casts types or cleanses text (trim/upper/lower/to_date/null handling).

**Evidence:**

- Reformat REFORMAT_EMPLOYEES uses string_concat(.

**Components:** REFORMAT_EMPLOYEES
**SQL/CTEs:** reformat_employees
**Helper files:** helpers/dq_checks.py

## Not detected (11)

- **lookup_enrichment** — No Join component found.
- **dedup_and_surrogate_key** — No Dedup Sort, distinct, or row-number/sequence key found.
- **aggregation_summary** — No Rollup component found.
- **filter_with_reject_flow** — No Filter feeds a reject/error branch.
- **fan_out_split** — No component fans out to multiple branches or outputs.
- **union_merge** — No Union component and no multi-input merge found.
- **incremental_delta_load** — No previous/target dataset, delta naming, or new-or-changed filter found.
- **reformat_only_passthrough** — Every Reformat contains business logic (arithmetic, functions, or conditions).
- **sort_then_aggregate** — No Sort immediately upstream of a Rollup.
- **join_then_aggregate** — Needs both a Join and a downstream Rollup.
- **lookup_then_filter** — No Join component found.

## Adding a new pattern

1. Add a `_detect_<name>` function in `abinitio_migration_studio/patterns/detector.py`.
2. Register it in `_DETECTORS` and describe it in `PATTERN_DESCRIPTIONS`.
3. Map it to helper modules in `PATTERN_HELPERS` if it needs any.
4. Document it in README.md under “Pattern detection”.
5. Add a test in `tests/test_patterns.py` with a fixture graph.
