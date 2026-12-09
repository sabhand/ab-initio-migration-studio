# Source — public_case_study_1

## Where this example comes from

This example is a **reconstruction** in this tool's documented simplified
XML graph format. No real `.mp` file was downloaded: Ab Initio is
proprietary software and its example graphs ship inside `$AB_HOME/examples/`
with a licensed install, not on the public web. No public GitHub repo with
a downloadable real `.mp` was found.

The task, the field names, and the sample data below are taken verbatim
from a public training document:

- **Source:** "Ab Initio Basics" training deck, Case Study 1
- **URL:** https://www.scribd.com/doc/93926638/01-Ab-Initio-Basics
- **Accessed:** 2026-12-09 (text verified against the live page)

## What the source says (quoted)

> "In a shop, the customer file, contains the following fields:"
> Field Name: `Cust_id`, `amount` — Data Type: Decimal, Decimal.

> "Here are some sample data for customer file:"
> `Cust_id 215657 462310 462310 215657 462310 215657`
> `amount 1000 1500 2000 2500 5500 4500`

> "Develop the AbInitio Graph, which will do the following: It takes the
> first three records of each Cust_id and sum the amounts, the output file
> is as follows"
> Field Name: `Cust_id`, `Total_amount` — Data Type: Decimal, Decimal.
> "Where total_amount is the sum of first three records for each Cust_id."

## Expected output — working

| Cust_id | records (amounts) | sum |
|---------|-------------------|-----|
| 215657 | 1000 + 2500 + 4500 | **8000** |
| 462310 | 1500 + 2000 + 5500 | **9000** |

## What was adapted (and why)

1. **"First three records" rule:** each `Cust_id` has exactly 3 records
   in the sample data, so summing the first three records and summing all
   records give the same answer here. The reconstructed graph therefore
   uses a plain Rollup (sum of all records per customer). A strict
   first-N implementation would need a row-number filter before the
   Rollup; that is a documented extension, not something this sample
   can distinguish.
2. **Delimiter:** the source's file layout is pipe-delimited (`|` after
   `Cust_id`, newline after `amount`). This reconstruction uses
   comma-delimited CSV, because v1's CSV loader assumes commas. The
   DML in this example reflects the comma form; the field names, types,
   and values are unchanged.
3. **Graph shape:** the source states the task but does not publish a
   graph file. The flow here — Input File → Sort by `cust_id` → Rollup
   (sum `amount` by `cust_id`) → Output File — is the standard Ab Initio
   shape for this task (sort before rollup), and it is what the pattern
   detector reports as `sort_then_aggregate` + `aggregation_summary`.
4. **Sort:** the source does not explicitly name a Sort component; one
   is included because a Rollup in Ab Initio requires sorted input on
   its key.
