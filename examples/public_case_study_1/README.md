# Example: public_case_study_1

A reconstruction of **Case Study 1** from the public Scribd training
deck "Ab Initio Basics" — see `SOURCE.md` for the full attribution,
the quoted task, and what was adapted. Run it from the repo root:

```bash
python -m abinitio_migration_studio.cli migrate \
  --graph examples/public_case_study_1/sample.mp \
  --control examples/public_case_study_1/sample.ctl \
  --override examples/public_case_study_1/sample.ovr \
  --env dev --out generated/public_case_study_1

python -m abinitio_migration_studio.cli test \
  --job generated/public_case_study_1 \
  --input-dir examples/public_case_study_1/input \
  --expected examples/public_case_study_1/expected_output.csv \
  --generated-output generated/public_case_study_1/output/actual.csv
```

## What the graph does, in plain English

A shop's customer file has two fields, `cust_id` and `amount`. The task:
take the first three records of each customer and sum the amounts.

1. **Read** `customer_amounts.csv` (6 rows).
2. **Sort** by `cust_id` (a Rollup needs sorted input on its key).
3. **Rollup** by `cust_id`: `total_amount = sum(amount)`.
4. **Write** one row per customer to `customer_totals.csv`.

## Expected output — working

- 215657: 1000 + 2500 + 4500 = **8000**
- 462310: 1500 + 2000 + 5500 = **9000**

Both customers have exactly 3 records in the sample, so the "first
three records" rule and a full sum agree here — see `SOURCE.md`.

## Patterns this graph triggers

`aggregation_summary` and `sort_then_aggregate`. It does **not** trigger
`staging_to_cleanse_to_load` (there is no Reformat/Filter cleanse step),
which is a useful negative check for the detector.
