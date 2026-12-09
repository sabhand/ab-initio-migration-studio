# Example: public_dml_xfr

A reconstruction built from the DML and sample rows in the public
Scribd deck "Ab Initio DML and XFR Overview" — see `SOURCE.md` for the
full attribution, the quoted DML, and what was adapted. Run it from the
repo root:

```bash
python -m abinitio_migration_studio.cli migrate \
  --graph examples/public_dml_xfr/sample.mp \
  --control examples/public_dml_xfr/sample.ctl \
  --override examples/public_dml_xfr/sample.ovr \
  --env dev --out generated/public_dml_xfr

python -m abinitio_migration_studio.cli test \
  --job generated/public_dml_xfr \
  --input-dir examples/public_dml_xfr/input \
  --expected examples/public_dml_xfr/expected_output.csv \
  --generated-output generated/public_dml_xfr/output/actual.csv
```

## What the graph does, in plain English

1. **Read** `employees.csv` — 5 employees in the deck's delimited DML:
   `id`, `join_date` (DD-MM-YY), `salary_per_day`, `first_name`,
   `last_name`.
2. **Reformat** each row: `employee_id = id + 1000000`, and
   `full_name = first_name + ' ' + last_name` (via `string_concat`).
3. **Filter** to `salary_per_day > 900` — this drops Elvis Jones
   (890.50) and William Black (500.00).
4. **Write** the three remaining employees to `employees_out.csv`.

## Why this example exists

It exercises the parts the other examples don't: a `date("DD-MM-YY")`
format mask with a delimiter in the DML, a `decimal(7,2)` precision /
scale, an arithmetic transform, and a multi-argument `string_concat`.
The fixed-length variant of the same DML is kept alongside as
`employees_fixed.dml` for reference.

## Patterns this graph triggers

`staging_to_cleanse_to_load` and `type_conversion_and_cleansing`
(`string_concat`). It does **not** trigger `aggregation_summary` —
there is no Rollup — another useful negative check for the detector.
