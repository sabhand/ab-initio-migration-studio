# Pattern report — public_case_study_1

Generated on 2026-12-09 by Ab Initio Migration Studio.
Patterns are detected from the graph structure (components,
connections, transforms, filters, joins) — never from the job name.
A pattern listed as *not detected* was checked and did not meet
its confidence threshold; it is not claimed.

## Detected (2)

### aggregation_summary — confidence 0.95

Rows are rolled up into a summary (Rollup / GROUP BY).

**Evidence:**

- Rollup ROLLUP_CUST groups by cust_id with sum(amount) as total_amount.

**Components:** ROLLUP_CUST
**SQL/CTEs:** rollup_cust
**Helper files:** helpers/aggregation.py

### sort_then_aggregate — confidence 0.95

Data is sorted immediately before a Rollup.

**Evidence:**

- Sort SORT_CUST feeds directly into Rollup ROLLUP_CUST.

**Components:** SORT_CUST, ROLLUP_CUST
**SQL/CTEs:** sort_cust, rollup_cust
**Helper files:** —

## Not detected (11)

- **staging_to_cleanse_to_load** — Needs an Input File, a Reformat/Filter, and an Output File in one chain.
- **lookup_enrichment** — No Join component found.
- **dedup_and_surrogate_key** — No Dedup Sort, distinct, or row-number/sequence key found.
- **filter_with_reject_flow** — No Filter feeds a reject/error branch.
- **fan_out_split** — No component fans out to multiple branches or outputs.
- **union_merge** — No Union component and no multi-input merge found.
- **incremental_delta_load** — No previous/target dataset, delta naming, or new-or-changed filter found.
- **reformat_only_passthrough** — No Reformat component found.
- **type_conversion_and_cleansing** — No casts, trim/upper/lower, to_date, or null handling in any Reformat.
- **join_then_aggregate** — Needs both a Join and a downstream Rollup.
- **lookup_then_filter** — No Join component found.

## Adding a new pattern

1. Add a `_detect_<name>` function in `abinitio_migration_studio/patterns/detector.py`.
2. Register it in `_DETECTORS` and describe it in `PATTERN_DESCRIPTIONS`.
3. Map it to helper modules in `PATTERN_HELPERS` if it needs any.
4. Document it in README.md under “Pattern detection”.
5. Add a test in `tests/test_patterns.py` with a fixture graph.
