# Source — public_dml_xfr

## Where this example comes from

This example is a **reconstruction** in this tool's documented simplified
XML graph format. No real `.mp` file was downloaded: Ab Initio is
proprietary software and its example graphs ship inside `$AB_HOME/examples/`
with a licensed install, not on the public web. No public GitHub repo with
a downloadable real `.mp` was found.

The DML and the sample rows below are taken verbatim from a public
training document:

- **Source:** "Ab Initio DML and XFR Overview" (Ab Initio Session 2)
- **URL:** https://www.scribd.com/presentation/409029756/Ab-Initio-session2
- **Accessed:** 2026-12-09 (text verified against the live page)

## What the source says (quoted)

Fixed-length DML:

```
record
  decimal(4) id;
  string(6) first_name;
  string(6) last_name;
end
```

Delimited DML (this example's input layout):

```
record
  decimal(",") id;
  date("DD-MM-YY")(",") join_date;
  decimal(7,2) salary_per_day;
  string(",") first_name;
  string("\n") last_name;
end
```

Sample rows (delimited), as printed in the deck:

```
0345,01-09-02,1000.00,John,Smith
0212,05-07-03,950.00,Sam,Spade
0322,17-01-00,890.50,Elvis,Jones
0492,25-12-02,1000.00,Sue,West
0221,28-02-03,500.00,William,Black
```

## What was adapted (and why)

1. **Quotes:** the deck renders the DML delimiters with curly quotes
   (`“,”`); this example uses straight quotes (`","`). The parser
   accepts both, so either form works.
2. **Row spacing:** the deck's slide rendering interleaves the
   fixed-width and delimited renderings of the same rows (e.g.
   `1000.00John,Smith`), so the rows above are the cleaned delimited
   reading: `id,join_date,salary_per_day,first_name,last_name`. Values
   are unchanged.
3. **The graph itself is this example's own addition.** The deck teaches
   DML and XFR syntax and shows component screenshots, but it does not
   publish a graph for these rows. The Reformat (`employee_id = id +
   1000000`, `full_name = first_name + ' ' + last_name`) and the Filter
   (`salary_per_day > 900`) are built in the style of the deck's
   transform teaching so the DML can be exercised end to end.
4. **Expected output — working:** the filter keeps the three rows with
   salary above 900 (John Smith 1000.00, Sam Spade 950.00, Sue West
   1000.00) and drops Elvis Jones (890.50) and William Black (500.00);
   ids gain 1000000 (0345 → 1000345, 0212 → 1000212, 0492 → 1000492).
