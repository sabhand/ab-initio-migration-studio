# Example: sample_customer_orders — SYNTHETIC

> **This example is synthetic.** It was invented for this repo to show a
> Join + Reformat + Filter + Rollup flow; it is not a public download and
> is not taken from any Ab Initio training material. The public-source
> examples are `examples/public_case_study_1/` and
> `examples/public_dml_xfr/` (each with a `SOURCE.md`).

A small end-to-end example that the test harness verifies. Run it from
the repo root:

```bash
python -m abinitio_migration_studio.cli migrate \
  --graph examples/sample_customer_orders/sample.mp \
  --control examples/sample_customer_orders/sample.ctl \
  --override examples/sample_customer_orders/sample.ovr \
  --env dev --out generated/sample_customer_orders

python -m abinitio_migration_studio.cli test \
  --job generated/sample_customer_orders \
  --input-dir examples/sample_customer_orders/input \
  --expected examples/sample_customer_orders/expected_output.csv \
  --generated-output generated/sample_customer_orders/output/actual.csv
```

## What the graph does, in plain English

1. **Read two files** — `customers.csv` (5 customers) and `orders.csv`
   (8 orders).
2. **Join** orders to customers on `customer_id`, so each order line
   carries the customer's name and region.
3. **Reformat** each joined row: upper-case the customer name, and
   compute `total_amount = qty * price`.
4. **Filter** out rows where `total_amount` is not positive — this drops
   order `O104` (Bob Jones, qty 0, total 0.00).
5. **Rollup** by customer: sum `total_amount`, count orders.
6. **Write** one summary row per customer to
   `customer_order_summary.csv`.

## The edge cases in the data

- `O104` (qty 0) is the filtered-out row: it must not appear in the
  output, and Bob Jones's total must be 45.00 (only `O103`), not 144.99.
- `O106` (qty 1, price 7.25) is the decimal edge case: David Kim's total
  is 7.25, which checks that decimal arithmetic survives the SQL round
  trip instead of being truncated to an integer.
- Names are mixed case in the input and upper-cased by the Reformat,
  which is what the `type_conversion_and_cleansing` pattern detects.

## Hand-computed expected output

| customer | orders | maths | total |
|----------|--------|-------|-------|
| C001 Alice Smith | O101 (2×25.50=51.00), O102 (1×10.00=10.00) | 51+10 | 61.00, 2 orders |
| C002 Bob Jones | O103 (3×15.00=45.00); O104 dropped (0×99.99=0) | 45 | 45.00, 1 order |
| C003 Carol Lee | O105 (5×12.00=60.00) | 60 | 60.00, 1 order |
| C004 David Kim | O106 (1×7.25=7.25) | 7.25 | 7.25, 1 order |
| C005 Eve Patel | O107 (4×20.00=80.00), O108 (2×30.00=60.00) | 80+60 | 140.00, 2 orders |

`expected_output.csv` holds exactly these five rows. The test harness
compares the SQL's actual output against it (order-insensitive, numeric
tolerance 1e-6) and exits non-zero on any mismatch.

## Patterns this graph triggers

Running `migrate` on this graph detects: `staging_to_cleanse_to_load`,
`lookup_enrichment`, `aggregation_summary`,
`type_conversion_and_cleansing`, `join_then_aggregate` and
`lookup_then_filter`. See `generated/sample_customer_orders/PATTERNS.md`
after running it.
