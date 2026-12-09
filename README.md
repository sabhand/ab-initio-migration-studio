# Ab Initio Migration Studio

A CLI tool — with a browser UI that needs no extra install — that
converts an Ab Initio graph (`.mp`) plus its control file
(`.ctl`) and override file (`.ovr`) into:

1. **A SQL file** with the ETL transformations (one CTE per component,
   ANSI SQL so it runs in Spark SQL *and* SQLite).
2. **A PySpark / Databricks Python script** — a generic, config-driven
   runner — plus a stdlib-only local runner for testing on a laptop.
3. **Config files** (`config/env.yaml` for dev/test/prod,
   `config/job.yaml` as the job manifest).
4. **A test harness** that replays the generated SQL on the *same input*
   the graph used and diffs the result against expected graph output.
5. **A pattern report** (`PATTERNS.md` + `patterns_detected.json`) and
   helper modules for the migration patterns the graph exhibits.
6. **An optional LLM explain layer** (off by default) that can explain
   a job, a test failure, or suggest SQL for an unsupported
   expression — explanations/suggestions only, never applied. See
   [Optional LLM explain](#optional-llm-explain).

Status: **v1 — working, with documented limits.** It handles the
simplified, documented XML graph format described below, not Ab Initio's
proprietary binary `.mp` files, and a subset of Ab Initio components.
See [Limitations](#limitations).

There is also a **browser UI** — no extra install beyond the steps
below. See [Browser UI](#browser-ui).

## Installation

Prerequisites: **Python 3.10 or newer** and **git**. No other tools are
needed to run the CLI or the browser UI. (PySpark / Databricks is only
needed to run a *generated* Spark script on a cluster; the local
runner and the test harness use only the standard library + PyYAML.)

```bash
# 1. Get the code
git clone https://github.com/sabhand/ab-initio-migration-studio.git
cd ab-initio-migration-studio

# 2. Create and activate a virtual environment (recommended)
python -m venv .venv

# macOS / Linux:
source .venv/bin/activate
# Windows (PowerShell):
# .venv\Scripts\Activate.ps1
# Windows (cmd):
# .venv\Scripts\activate.bat

# 3. Install the only runtime dependency (PyYAML) — and pytest, for
#    running the test suite
pip install -r requirements.txt

# 4. Verify the install — expect 69 tests passing
python -m pytest -q
```

Troubleshooting:

- `python: command not found` — use `python3` instead of `python`
  (macOS/Linux), or install Python 3.10+ from python.org and tick
  "Add Python to PATH" on Windows.
- `pip install` fails on permissions — make sure the virtual
  environment is activated (your prompt should show `(.venv)`); do
  not use `sudo pip install`.
- `ModuleNotFoundError: yaml` — the virtual environment was not
  activated when you ran `pip install`; activate it and re-run step 3.
- Tests fail on a fresh clone — run them from the repo root
  (`cd ab-initio-migration-studio` first); the tests import the
  package from the repo root.

## Browser UI

Prefer clicking to typing? The same migrate + test pipeline is
available in a browser UI, with **no extra install** — it is a
standard-library-only web server (``http.server``) that ships with
the package, so anything you installed in [Installation](#installation)
is already enough. No Streamlit, Flask, FastAPI or npm.

```bash
# From the repo root, with the virtual environment activated:
python -m abinitio_migration_studio.ui
# — or the CLI alias:
python -m abinitio_migration_studio.cli ui
# Open http://127.0.0.1:8000 in your browser (press Ctrl+C to stop).
# Use --port 8001 (or any free port) if 8000 is taken.
```

What you see, step by step:

1. **Step 1 — Try a built-in example, or upload your own graph.**
   Click a built-in example (Customer orders, Case Study 1, or
   DML/XFR) to migrate *and* test it in one click, or upload your
   own graph (`.mp`, required), control file (`.ctl`, required),
   override file (`.ovr`, optional) and any `.dml` files the graph
   references. Files are sent only to this local server and are
   parsed as data, never executed; max 5 MB per file.
2. **Step 2 — Environment & job name.** Pick dev / test / prod and
   a job name (letters, numbers, `_` and `-` only).
3. **Step 3 — Migrate.** The results appear in tabs: **Generated
   SQL** (with a Copy button), **Patterns detected** (name, confidence
   bar, evidence, helper files), **Generated files** (download links
   plus "Download all as .zip"), and **Test the output** — upload the
   graph's input CSVs and its expected output CSV, click Run test,
   and get a PASS / FAIL badge, row counts and a diff table of the
   first differing rows.

The UI is **local only**: by default it binds to `127.0.0.1`, so it
is reachable only from your own machine. Do not pass
`--host 0.0.0.0` unless you understand that it exposes the UI (and
its file uploads) on your network.

API (for scripting, same server): `GET /api/examples`,
`POST /api/migrate` (multipart: `graph`, `control`, optional
`override` and `dml`, plus `env` and `job_name`),
`POST /api/test` (multipart: `job_name`, `inputs`, `expected`),
`POST /api/load-example` (`example`, `env`),
`GET /api/download?job=<name>&path=<file>`,
`GET /api/download-zip?job=<name>`,
`GET /api/llm-status`, `POST /api/explain` (JSON: `job`, `mode`
`graph`/`suggest`, optional `question` / `expression` — see
[Optional LLM explain](#optional-llm-explain)).

## Optional LLM explain

The core pipeline is deterministic and offline — it never calls an
LLM. The explain layer is an **optional, off-by-default** add-on
that asks an LLM to *explain* a job, a test failure, or *suggest*
SQL for one unsupported expression. Its output is suggestions and
explanations only: it is **never written into generated SQL**,
configs, or any other file, and it is labelled as AI-generated and
unverified in the CLI and the UI.

**It is off by default.** With no environment variables set, `explain`
exits with `LLM not configured — set AB_INITIO_LLM_PROVIDER,
AB_INITIO_LLM_MODEL, AB_INITIO_LLM_BASE_URL and
AB_INITIO_LLM_API_KEY …` and everything else works exactly as before.

**Enable it** (provider-agnostic, OpenAI-compatible chat completions,
standard library only — no new dependencies):

```bash
export AB_INITIO_LLM_PROVIDER=openai-compatible
export AB_INITIO_LLM_MODEL=<model name, e.g. gpt-4o-mini>
export AB_INITIO_LLM_BASE_URL=https://api.openai.com/v1
export AB_INITIO_LLM_API_KEY=<your key>
# Optional: AB_INITIO_LLM_TIMEOUT_SECONDS (default 60)
```

The API key comes **only** from that environment variable: never
hard-code it, never commit it, never put it in a file in this repo.
It is sent only as an `Authorization` header, never in a request
body, and never logged. **Your provider may charge per request** —
check its pricing before enabling this, and prefer a small/cheap
model for explanations.

**What is sent / not sent:**

- Sent by default: structure only — component names and types,
  transform expressions, the generated SQL, detected pattern names
  and confidences, row counts, and (in failure mode) missing/extra
  *counts* and column names. No absolute file paths are sent.
- **Never sent by default:** input CSV contents, expected/actual
  row values, or any other data rows.
- Opt-in only: `--allow-data` (CLI, failure mode) sends up to 5
  sample differing rows. Do not use it with sensitive data. The UI
  has no allow-data option — it always sends structure only.

**Commands:**

```bash
# Explain a generated job (structure, flow, patterns)
python -m abinitio_migration_studio.cli explain \
  --job generated/sample_customer_orders

# Ask a specific question
python -m abinitio_migration_studio.cli explain \
  --job generated/sample_customer_orders \
  --question "What does the Rollup do here?"

# Explain a test failure — counts only, unless --allow-data is passed
python -m abinitio_migration_studio.cli explain \
  --job generated/sample_customer_orders --mode failure \
  --expected examples/sample_customer_orders/expected_output.csv \
  --actual generated/sample_customer_orders/output/actual.csv

# Suggest SQL for one unsupported expression — labelled
# "SUGGESTION — NOT APPLIED", never written into the generated SQL
python -m abinitio_migration_studio.cli explain \
  --job generated/sample_customer_orders --mode suggest \
  --expression "out.x :: is_defined(in.y) ? in.y : 0;" \
  --component REFORMAT_ORDERS
```

In the browser UI, the **Explain (LLM)** tab (inside the results,
after a migrate or example load) shows whether the LLM is configured
and has an "Ask the LLM" button — nothing is sent until you click
it, and the answer is shown labelled as AI-generated / unverified.

**Try it without a key:** set `AB_INITIO_LLM_PROVIDER=stub` and the
explain commands use a deterministic offline test double that needs
no network and no key. That is what the test suite uses.

**Trust note:** LLM output can be wrong, including confidently wrong
about a transformation. Treat every explanation and suggestion as
unverified: check it against the generated SQL and the graph, and
test any suggested SQL with the harness before using it.

## Quick start

Follow [Installation](#installation) first, then from the repo root:

```bash
# (requirements are already installed from the Installation step)
# Migrate the synthetic example (Join + Reformat + Filter + Rollup)

# Migrate the synthetic example (Join + Reformat + Filter + Rollup)
python -m abinitio_migration_studio.cli migrate \
  --graph examples/sample_customer_orders/sample.mp \
  --control examples/sample_customer_orders/sample.ctl \
  --override examples/sample_customer_orders/sample.ovr \
  --env dev --out generated/sample_customer_orders

# Test the generated SQL against the expected graph output
python -m abinitio_migration_studio.cli test \
  --job generated/sample_customer_orders \
  --input-dir examples/sample_customer_orders/input \
  --expected examples/sample_customer_orders/expected_output.csv \
  --generated-output generated/sample_customer_orders/output/actual.csv

# Or run the generated local runner directly (no Spark needed)
python generated/sample_customer_orders/sample_customer_orders_local.py --env dev

# Run the test suite
python -m pytest -q
```

The same two commands work for the other examples — replace
`sample_customer_orders` with `public_case_study_1` or
`public_dml_xfr`.

## Architecture

```
.mp graph (XML) ──┐
.ctl control ─────┤── parser/ ──► Graph (components, connections, DML, XFR)
.ovr override ────┘                │
                                  ├── translator/ ──► <job>.sql (one CTE per component)
                                  ├── patterns/  ──► PATTERNS.md + patterns_detected.json
                                  └── generator/ ──► <job>.py (Spark) + <job>_local.py (SQLite)
                                                     config/env.yaml + config/job.yaml
                                                     helpers/*.py (per detected pattern)
                                  validator/ ──► test harness (SQLite replay + diff)
                                  llm/ (optional, off by default) ──► explanation /
                                    suggestion only — never written back into SQL
```

The generated scripts are **generic runners**: they contain no table
names, columns, or job logic. They load `config/job.yaml` (inputs,
outputs, SQL file) and `config/env.yaml` (environment parameters),
register each input as a temp view / table, execute the SQL file, and
write the outputs. The SQL file holds all job-specific logic — so the
same script shape works for any graph.

## Where the sample graphs come from

**No public `.mp` download was found.** Ab Initio is proprietary
software; its example graphs ship inside `$AB_HOME/examples/` with a
licensed install, not on the public web, and no public GitHub repo with
a downloadable real `.mp` was found. Nothing in this repo claims to be
a downloaded real `.mp`.

Instead, the examples are **reconstructions in this tool's documented
simplified XML format**, built from public training material, with exact
input data and task wording preserved where given. Each public example
has a `SOURCE.md` with the source URL, quoted task/data, and a list of
everything that was adapted:

| Example | Origin | What's verbatim | What's adapted |
|---|---|---|---|
| `examples/public_case_study_1/` | Scribd, "Ab Initio Basics", Case Study 1 — https://www.scribd.com/doc/93926638/01-Ab-Initio-Basics | Task wording, field names, the 6 input rows, expected totals | Graph shape (standard Sort → Rollup); comma CSV instead of the source's pipe-delimited file; plain Rollup sum (each customer has exactly 3 records, so "first three" = full sum here) |
| `examples/public_dml_xfr/` | Scribd, "Ab Initio DML and XFR Overview" — https://www.scribd.com/presentation/409029756/Ab-Initio-session2 | Both DML blocks (fixed + delimited) and the 5 sample rows | The Reformat + Filter graph is this example's own addition, in the style of the deck's transform teaching; curly quotes normalised to straight quotes |
| `examples/sample_customer_orders/` | **Synthetic** — invented for this repo | — | Everything; labelled SYNTHETIC in its README |

Other public sources consulted (not turned into examples):

- Mage AI, "Ab Initio Graph Migration Guide" —
  https://www.mage.ai/blog/migrate-ab-initio — a synthetic
  reconciliation example (`trade_raw` / `ledger_raw`).
- DZone, "Parse Data With Ab Initio Batch Graph" —
  https://netbeans.dzone.com/articles/parse-data-with-abinitio-batch-graph-and-write-to —
  an `msisdn` sample with a Replicate + Read Multiple Files flow.
- Spiceworks, "Combining multiple records into one (Ab Initio)" —
  https://community.spiceworks.com/t/combining-multiple-records-into-one-ab-initio/895222 —
  a Rollup `string_concat` example.

## Ab Initio concepts → SQL / Spark

| Ab Initio | This tool generates |
|---|---|
| Input File (`.dml` layout) | `SELECT * FROM <table>`; the Spark script reads the file and registers a temp view named `<table>` |
| Output File | Final `SELECT * FROM <last CTE>`; the script writes it to the resolved output path |
| Reformat (`.xfr`) | `SELECT <expr> AS <field>, ...` — see expression mapping below |
| Filter by Expression | `SELECT * ... WHERE <expr>` |
| Join (key, inner/left/right/full) | `SELECT ... FROM <l> INNER/LEFT/... JOIN <r> ON <keys>` |
| Rollup (keys + aggregates) | `SELECT <keys>, SUM/COUNT/AVG/MIN/MAX(...) ... GROUP BY <keys>` |
| Sort | `SELECT * ... ORDER BY <keys>` |
| Dedup Sort | `SELECT DISTINCT * ... ORDER BY <keys>` |
| Union / Gather | `SELECT ... UNION ALL SELECT ...` |
| Replicate / Partition by Expression | Pass-through `SELECT *` (fan-out is routing; the SQL keeps one copy) |
| Control file (`.ctl`) `[INPUT]` / `[OUTPUT]` / `[PARAMETERS]` | `config/env.yaml` parameters + `config/job.yaml` inputs/outputs |
| Override file (`.ovr`) `[dev]` / `[test]` / `[prod]` | Per-environment sections in `config/env.yaml` |
| DML `record ... end` | Column names/types for the local runner + harness (SQLite types) |

Expression mapping (`in.field` prefixes are stripped; `in0.`/`in1.`
become the join aliases `l`/`r`):

| Ab Initio expression | SQL |
|---|---|
| `in.qty * in.price` | `qty * price` |
| `upper(x)`, `lower(x)`, `trim(x)` | unchanged |
| `string_concat(a, b)` | `a \|\| b` |
| `to_date(x, 'fmt')` | `DATE(x)` (format ignored; ISO dates work in both engines) |
| `(decimal) x`, `(int) x`, `(string) x` | `CAST(x AS DECIMAL(18,2))`, `CAST(x AS INTEGER)`, `CAST(x AS TEXT)` |
| `if (c) a else b` | `CASE WHEN c THEN a ELSE b END` |
| `==`, `&&`, `\|\|` | `=`, `AND`, `OR` |

## Pattern detection

`abinitio_migration_studio/patterns/detector.py` inspects the parsed
graph (components, connections, transforms, filters, joins) — never the
job name — and reports which common migration patterns it exhibits,
with a confidence (0.0–1.0) and the evidence behind each call. A pattern
that is not confidently present is reported as **not detected**, never
claimed. Every migration emits `PATTERNS.md` and
`patterns_detected.json`, and copies the relevant helper modules into
`generated/<job>/helpers/` (always: `config_loader`, `io_utils`,
`logging_utils`).

| Pattern | Detected when | Confidence | Helpers |
|---|---|---|---|
| `staging_to_cleanse_to_load` | Input → Reformat/Filter → Output in one chain | 0.95 | — |
| `lookup_enrichment` | Join against a lookup/dimension-named input, or a plain untransformed input file | 0.9 / 0.7 | `lookup.py` |
| `dedup_and_surrogate_key` | Dedup Sort, or `row_number` / sequence key in a transform | 0.95 / 0.85 | `dedup.py` |
| `aggregation_summary` | Rollup present | 0.95 | `aggregation.py` |
| `filter_with_reject_flow` | Filter feeds a reject/error-named branch or a second output | 0.95 / 0.75 | `dq_checks.py`, `reject_handling.py` |
| `fan_out_split` | Replicate / Partition by Expression, or one component feeding 2+ branches | 0.95 / 0.9 | `split.py` |
| `union_merge` | Union component, or a non-Join component merging 2+ inputs | 0.95 / 0.75 | — |
| `incremental_delta_load` | Previous/target/delta naming, or a new-or-changed filter | 0.8 / 0.75 | `delta.py`, `scd.py` |
| `reformat_only_passthrough` | A Reformat whose rules are only renames/casts | 0.9 | — |
| `sort_then_aggregate` | Sort immediately upstream of a Rollup | 0.95 | — |
| `type_conversion_and_cleansing` | Casts, trim/upper/lower, `to_date`, null handling in a Reformat | 0.85 | `dq_checks.py` |
| `join_then_aggregate` | A Rollup downstream of a Join | 0.95 | `aggregation.py` |
| `lookup_then_filter` | A Filter downstream of a Join | 0.95 | `lookup.py` |

The shared helper library lives in `abinitio_migration_studio/helpers/`
(`lookup`, `dedup`, `scd` — SCD1/SCD2, clearly marked as adapt-before-use
scaffolds — `aggregation`, `dq_checks`, `reject_handling`, `delta`,
`split`, plus the always-needed `config_loader`, `io_utils`,
`logging_utils`). The generated job gets copies, so it is self-contained.

**Adding a new pattern:** write a `_detect_<name>` function in
`patterns/detector.py`, register it in `_DETECTORS`, describe it in
`PATTERN_DESCRIPTIONS`, map it to helpers in `PATTERN_HELPERS` if needed,
document it in the table above, and add a test in
`tests/test_patterns.py` with a fixture graph.

What each example detects (verified by tests):

| Example | Detected |
|---|---|
| `sample_customer_orders` | staging_to_cleanse_to_load, lookup_enrichment, aggregation_summary, type_conversion_and_cleansing, join_then_aggregate, lookup_then_filter |
| `public_case_study_1` | aggregation_summary, sort_then_aggregate |
| `public_dml_xfr` | staging_to_cleanse_to_load, type_conversion_and_cleansing |

## How to bring your own graph

1. **Export or write the graph** in the simplified XML format the
   parser accepts — see `examples/sample_customer_orders/sample.mp`
   for the shape, and `abinitio_migration_studio/parser/graph_parser.py`
   for the exact contract. One `<component>` per Ab Initio component,
   `<connection from="A.out" to="B.in"/>` per flow, `<transform>` with
   `out.field :: expression;` rules, `<expression>` for filters,
   `<key>` / `<aggregate>` for joins and rollups.
2. **Put the `.dml` files next to the graph** and reference them with a
   `dml` parameter (`customers.dml`), or inline the DML in a `<dml>`
   element. DML format: `record string(",") id; decimal("\n") amount; end`.
3. **Write the control file** (`.ctl`, INI-style `[INPUT]`, `[OUTPUT]`,
   `[PARAMETERS]`, values may use `${PARAM}`) and the **override file**
   (`.ovr`, `[dev]` / `[test]` / `[prod]` sections).
4. **Run** `migrate` and then `test` (commands at the top of this README).
5. **Check `PATTERNS.md`** — it tells you what the tool recognised and
   what it did not.

**If your real `.mp` looks different:** real Ab Initio `.mp` files are
proprietary/binary and this tool does not read them. What helps most is:
the graph exported (or re-drawn) in the XML shape above, the `.dml`
files, the `.ctl`/`.xfr` text, and — for anything the parser rejects —
the exact error message plus the component's XML/text. Open an issue
with those attached and the parser can be extended to the new shape.

## Project structure

```
ab-initio-migration-studio/
  README.md
  pyproject.toml  requirements.txt  LICENSE  .gitignore
  abinitio_migration_studio/
    __init__.py  cli.py
    parser/       graph_parser.py  control_parser.py  override_parser.py
                  dml_parser.py  xfr_parser.py
    translator/   sql_translator.py
    patterns/     detector.py
    helpers/      config_loader.py  io_utils.py  logging_utils.py
                  lookup.py  dedup.py  scd.py  aggregation.py
                  dq_checks.py  reject_handling.py  delta.py  split.py
    generator/    script_generator.py  config_generator.py
    validator/    test_harness.py
    llm/          provider.py  prompts.py  explain.py
                  (optional LLM explain — off by default, see README)
    ui/           server.py  __main__.py  index.html
                  (stdlib-only local web UI — see "Browser UI" above)
  tests/          test_parser.py  test_translator.py  test_patterns.py
                  test_end_to_end.py  test_ui.py  test_llm.py  fixtures/
  examples/
    sample_customer_orders/   (synthetic)
    public_case_study_1/      (Scribd Case Study 1 + SOURCE.md)
    public_dml_xfr/           (Scribd DML/XFR deck + SOURCE.md)
  generated/                  (output of running the examples)
```

## Author

**Sameer Bhand** (goes by Sam) — Azure Data Engineer, 13+ years.

- GitHub: https://github.com/sabhand
- LinkedIn: https://www.linkedin.com/in/sameer-bhand
- Also on Hugging Face as `sabhand`.

Stack: Azure Databricks, Azure Data Factory, Azure Data Lake, PySpark,
Control-M, Hadoop, Hive, Oozie, Python, Impala, Data Migration.

Experience: Azure Tower Lead, TCS Toronto (Feb 2022–present); previously
Big Data Tech Lead, TIAA Pune (2017–2022); PwC (2015–2017); Capgemini
(2012–2015). Education: BE, Rajiv Gandhi Technical University, Indore
(2008–2012).

**Repo:** https://github.com/sabhand/ab-initio-migration-studio — live, v1 pushed 2026-12-09 (commit bb271c6d). A public profile check on 2026-12-09 showed only forks visible there before this, so this is Sam's first original public project repo in this series. Contact: work.sameerbhand@gmail.com.

## Limitations — read before trusting the output

- **Graph format:** only the documented simplified XML export is parsed.
  Real binary `.mp` files, `.mp` files with components outside the
  supported list, and graphs with multiple Output Files are rejected
  with an error, not silently approximated.
- **Components:** Input File, Output File, Reformat, Filter by
  Expression, Join, Rollup, Sort, Dedup Sort, Union, Replicate,
  Partition by Expression. No Partitioners, Scan/Aggregate (multistage),
  Normalize/Denormalize, Lookup (as a component — use Join), database
  components, or custom components.
- **Expressions:** the translator covers arithmetic, comparisons,
  `string_concat`, `upper`/`lower`/`trim`, `to_date`, casts,
  `if/else`, and `&&`/`||`/`==`. Anything else (e.g. `is_defined`,
  `string_split`, `lookup()` calls, vector operations) raises an error
  or passes through untranslated — check the generated SQL.
- **"First N per group"** (e.g. Case Study 1's "first three records")
  is not implemented; a Rollup sums all records per key. It agrees
  with the source data here, but do not rely on it for larger inputs.
- **CSV only, comma-delimited, for local runs.** The Spark script also
  reads Parquet. Pipe-delimited files (as in Case Study 1's source)
  are not yet supported by the local loader.
- **The test harness proves the SQL matches the expected output for the
  given inputs** — it does not prove the graph and the SQL agree on
  inputs you haven't tested. Treat it as a regression check, not a
  proof of equivalence.
- **SCD helpers are scaffolds:** `helpers/scd.py` implements SCD1/SCD2
  over in-memory rows; adapt key/tracked columns and effective-date
  handling to the real target before production use.
