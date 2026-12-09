# Pattern report — sample_customer_orders

Generated on 2026-12-09 by Ab Initio Migration Studio.
Patterns are detected from the graph structure (components,
connections, transforms, filters, joins) — never from the job name.
A pattern listed as *not detected* was checked and did not meet
its confidence threshold; it is not claimed.

## Detected (6)

### staging_to_cleanse_to_load — confidence 0.95

Raw input is cleansed (Reformat/Filter) and then loaded to an output.

**Evidence:**

- Input(s) ['IN_CUSTOMERS', 'IN_ORDERS'] feed REFORMAT_ORDERS (Reformat) which feeds Output ['OUT_SUMMARY'].

**Components:** REFORMAT_ORDERS, OUT_SUMMARY
**SQL/CTEs:** reformat_orders
**Helper files:** —

### lookup_enrichment — confidence 0.70

A stream is joined to a reference/dimension input to add descriptive attributes.

**Evidence:**

- Join JOIN_ORDERS joins the main stream against IN_CUSTOMERS, a direct Input File with no upstream transform (typical dimension/lookup shape).

**Components:** JOIN_ORDERS, IN_CUSTOMERS
**SQL/CTEs:** join_orders, in_customers
**Helper files:** helpers/lookup.py

### aggregation_summary — confidence 0.95

Rows are rolled up into a summary (Rollup / GROUP BY).

**Evidence:**

- Rollup ROLLUP_CUSTOMER groups by customer_id, customer_name, region with sum(total_amount) as total_amount, count(order_id) as order_count.

**Components:** ROLLUP_CUSTOMER
**SQL/CTEs:** rollup_customer
**Helper files:** helpers/aggregation.py

### type_conversion_and_cleansing — confidence 0.85

A Reformat casts types or cleanses text (trim/upper/lower/to_date/null handling).

**Evidence:**

- Reformat REFORMAT_ORDERS uses upper(.

**Components:** REFORMAT_ORDERS
**SQL/CTEs:** reformat_orders
**Helper files:** helpers/dq_checks.py

### join_then_aggregate — confidence 0.95

A Join feeds directly (or via cleansing) into a Rollup.

**Evidence:**

- Join JOIN_ORDERS feeds Rollup ['ROLLUP_CUSTOMER'].

**Components:** JOIN_ORDERS, ROLLUP_CUSTOMER
**SQL/CTEs:** join_orders, rollup_customer
**Helper files:** helpers/aggregation.py

### lookup_then_filter — confidence 0.95

A Join's enriched stream is filtered downstream.

**Evidence:**

- Join JOIN_ORDERS is followed by Filter ['FILTER_POSITIVE'].

**Components:** JOIN_ORDERS, FILTER_POSITIVE
**SQL/CTEs:** join_orders, filter_positive
**Helper files:** helpers/lookup.py

## Not detected (7)

- **dedup_and_surrogate_key** — No Dedup Sort, distinct, or row-number/sequence key found.
- **filter_with_reject_flow** — No Filter feeds a reject/error branch.
- **fan_out_split** — No component fans out to multiple branches or outputs.
- **union_merge** — No Union component and no multi-input merge found.
- **incremental_delta_load** — No previous/target dataset, delta naming, or new-or-changed filter found.
- **reformat_only_passthrough** — Every Reformat contains business logic (arithmetic, functions, or conditions).
- **sort_then_aggregate** — No Sort immediately upstream of a Rollup.

## Adding a new pattern

1. Add a `_detect_<name>` function in `abinitio_migration_studio/patterns/detector.py`.
2. Register it in `_DETECTORS` and describe it in `PATTERN_DESCRIPTIONS`.
3. Map it to helper modules in `PATTERN_HELPERS` if it needs any.
4. Document it in README.md under “Pattern detection”.
5. Add a test in `tests/test_patterns.py` with a fixture graph.
