"""Translate a parsed Ab Initio graph into one ANSI SQL file.

Design: one CTE per graph component, in topological order, and a final
``SELECT`` from the CTE feeding the Output File component. The SQL is
deliberately ANSI so the same file runs in Spark SQL *and* in SQLite
(the local test harness). No Spark-only functions are emitted.

Ab Initio -> SQL mapping (see README.md for the full table):

* Input File      -> ``SELECT * FROM <table>`` (table = input file stem)
* Reformat        -> ``SELECT <translated xfr expr> AS <field>, ...``
* Filter          -> ``SELECT * ... WHERE <translated expression>``
* Join            -> ``SELECT ... FROM <left> l <JOIN> <right> r ON ...``
* Rollup          -> ``SELECT <keys>, <agg>(<field>) ... GROUP BY <keys>``
* Sort            -> ``SELECT * ... ORDER BY <keys>``
* Dedup Sort      -> ``SELECT DISTINCT * ... ORDER BY <keys>``
* Union           -> ``SELECT ... UNION ALL SELECT ...``
* Replicate       -> pass-through ``SELECT *`` (fan-out is a routing
                     concern; the SQL keeps one copy of the stream)
* Partition by Expression -> pass-through ``SELECT *`` (same reason)

Expression translation (``translate_expression``):

* ``in.field`` / ``out.field`` prefixes are stripped (single-input
  components); ``in0.field`` / ``in1.field`` map to the join aliases
  ``l`` / ``r``.
* ``string_concat(a, b)`` -> ``a || b``
* ``upper`` / ``lower`` / ``trim`` pass through unchanged.
* ``to_date(x, 'fmt')`` -> ``DATE(x)`` (format ignored; ISO dates work
  in both Spark SQL and SQLite).
* ``(decimal) expr`` -> ``CAST(expr AS DECIMAL(18,2))`` (also
  ``(int)`` / ``(string)`` / ``(date)``).
* ``if (cond) a else b`` -> ``CASE WHEN cond THEN a ELSE b END``.
* ``==`` -> ``=``, ``&&`` -> ``AND``, ``||`` -> ``OR`` (logical ops are
  translated *before* ``string_concat`` is expanded, so the ``||``
  produced by ``string_concat`` is not mistaken for OR).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..parser.dml_parser import DmlRecord
from ..parser.graph_parser import Component, Graph

__all__ = ["SqlResult", "SqlTranslator", "translate_expression"]

# ---------------------------------------------------------------------------
# Expression translation
# ---------------------------------------------------------------------------

_DEFAULT_PREFIX_MAP = {"in": "", "out": "", "in0": "l", "in1": "r"}

_CAST_SQL = {
    "decimal": "DECIMAL(18,2)",
    "int": "INTEGER",
    "integer": "INTEGER",
    "string": "TEXT",
    "date": "DATE",
}


def _find_matching_paren(text: str, open_idx: int) -> int:
    """Index of the ')' matching the '(' at ``open_idx`` (quote-aware)."""
    depth = 0
    in_quote: str | None = None
    i = open_idx
    while i < len(text):
        ch = text[i]
        if in_quote:
            if ch == in_quote:
                in_quote = None
        elif ch in ("'", '"'):
            in_quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError(f"Unbalanced parentheses in expression: {text!r}")


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    """Split on ``sep`` at depth 0, outside quotes."""
    parts: list[str] = []
    depth = 0
    in_quote: str | None = None
    start = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if in_quote:
            if ch == in_quote:
                in_quote = None
        elif ch in ("'", '"'):
            in_quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def _find_top_level_else(text: str) -> int | None:
    """Index of a top-level ``else`` keyword, or None."""
    depth = 0
    in_quote: str | None = None
    for m in re.finditer(r"\belse\b", text):
        before = text[: m.start()]
        depth = before.count("(") - before.count(")")
        in_q = False
        quote = ""
        for ch in before:
            if in_q:
                if ch == quote:
                    in_q = False
            elif ch in ("'", '"'):
                in_q = True
                quote = ch
        if depth == 0 and not in_q:
            return m.start()
    return None


def _translate_if_else(expr: str, prefix_map: dict[str, str]) -> str:
    """Recursively rewrite ``if (cond) a else b`` as CASE WHEN."""
    m = re.search(r"\bif\s*\(", expr)
    if not m:
        return expr
    open_idx = expr.index("(", m.start())
    close_idx = _find_matching_paren(expr, open_idx)
    cond = expr[open_idx + 1 : close_idx]
    rest = expr[close_idx + 1 :].strip()
    else_idx = _find_top_level_else(rest)
    if else_idx is None:
        raise ValueError(
            f"'if' without matching 'else' in expression: {expr!r}"
        )
    then_part = rest[:else_idx].strip()
    else_part = rest[else_idx + len("else") :].strip()
    translated = (
        f"CASE WHEN {translate_expression(cond, prefix_map)} "
        f"THEN {translate_expression(then_part, prefix_map)} "
        f"ELSE {translate_expression(else_part, prefix_map)} END"
    )
    prefix = expr[: m.start()]
    suffix = ""  # anything after the else-branch was consumed as else_part
    return prefix + translated + suffix


def _translate_function_call(
    expr: str, name: str, prefix_map: dict[str, str], replacement
) -> str:
    """Rewrite every ``name(...)`` call using ``replacement(args)``."""
    out = []
    i = 0
    pattern = re.compile(r"\b" + re.escape(name) + r"\s*\(")
    while True:
        m = pattern.search(expr, i)
        if not m:
            out.append(expr[i:])
            break
        out.append(expr[i : m.start()])
        open_idx = expr.index("(", m.start())
        close_idx = _find_matching_paren(expr, open_idx)
        args = _split_top_level(expr[open_idx + 1 : close_idx])
        out.append(replacement([translate_expression(a, prefix_map) for a in args]))
        i = close_idx + 1
    return "".join(out)


def _translate_casts(expr: str, prefix_map: dict[str, str]) -> str:
    """Rewrite ``(decimal) operand`` as ``CAST(operand AS DECIMAL(18,2))``."""
    pattern = re.compile(
        r"\(\s*(decimal|int|integer|string|date)\s*\)\s*"
        r"(\([^()]*\)|[A-Za-z_][A-Za-z0-9_.]*)"
    )

    def _repl(m: re.Match[str]) -> str:
        sql_type = _CAST_SQL[m.group(1).lower()]
        operand = translate_expression(m.group(2), prefix_map)
        return f"CAST({operand} AS {sql_type})"

    previous = None
    while previous != expr:
        previous = expr
        expr = pattern.sub(_repl, expr)
    return expr


def _translate_prefixes(expr: str, prefix_map: dict[str, str]) -> str:
    """Replace ``in.`` / ``in0.`` / ``in1.`` / ``out.`` prefixes."""

    def _repl(m: re.Match[str]) -> str:
        alias = prefix_map.get(m.group(1), "")
        return f"{alias}." if alias else ""

    return re.sub(r"\b(in0|in1|in|out)\.", _repl, expr)


def translate_expression(
    expr: str, prefix_map: dict[str, str] | None = None
) -> str:
    """Translate one Ab Initio expression to ANSI SQL.

    ``prefix_map`` maps input-port prefixes to SQL aliases; the default
    strips ``in.``/``out.`` and maps ``in0`` -> ``l``, ``in1`` -> ``r``.
    """
    pm = dict(_DEFAULT_PREFIX_MAP)
    if prefix_map:
        pm.update(prefix_map)
    expr = expr.strip()
    # Logical operators first: the || produced by string_concat below
    # must not be mistaken for OR.
    expr = re.sub(r"(?<![<>=!])==(?!=)", "=", expr)
    expr = expr.replace("&&", " AND ").replace("||", " OR ")
    expr = _translate_if_else(expr, pm)
    expr = _translate_function_call(
        expr, "string_concat", pm, lambda args: " || ".join(args)
    )
    expr = _translate_function_call(
        expr, "to_date", pm, lambda args: f"DATE({args[0]})"
    )
    expr = _translate_casts(expr, pm)
    expr = _translate_prefixes(expr, pm)
    return " ".join(expr.split())


# ---------------------------------------------------------------------------
# SQL generation
# ---------------------------------------------------------------------------

_AGG_SQL = {"sum": "SUM", "count": "COUNT", "avg": "AVG", "min": "MIN", "max": "MAX"}


def sanitize_identifier(name: str) -> str:
    """Lower-case, non-alphanumeric -> underscore; safe as a SQL name."""
    clean = re.sub(r"\W+", "_", name.strip().lower()).strip("_")
    if not clean:
        clean = "unnamed"
    if clean[0].isdigit():
        clean = "_" + clean
    return clean


@dataclass
class InputInfo:
    component: str
    name: str  # file stem, e.g. "customers"
    path: str  # resolved path from control/override
    parameter: str  # control parameter name, e.g. "INPUT_CUSTOMERS"
    table: str  # SQL table / temp-view name
    format: str  # csv | parquet
    dml: DmlRecord | None = None
    dml_path: Path | None = None


@dataclass
class OutputInfo:
    component: str
    name: str
    path: str
    parameter: str
    table: str
    format: str


@dataclass
class SqlResult:
    sql: str
    job_name: str
    inputs: list[InputInfo] = field(default_factory=list)
    outputs: list[OutputInfo] = field(default_factory=list)
    cte_names: list[str] = field(default_factory=list)
    component_cte: dict[str, str] = field(default_factory=dict)
    schemas: dict[str, list[str]] = field(default_factory=dict)


def _file_format(path: str) -> str:
    suffix = Path(path).suffix.lower()
    return {"": "csv", ".csv": "csv", ".parquet": "parquet"}.get(suffix, "csv")


def _table_name(path: str) -> str:
    return sanitize_identifier(Path(path).stem)


class SqlTranslator:
    """Build the SQL file for a parsed graph."""

    def __init__(self, graph: Graph, resolved_params: dict[str, str]):
        self.graph = graph
        self.params = resolved_params
        self.schemas: dict[str, list[str]] = {}
        self.component_cte: dict[str, str] = {}

    # -- helpers ------------------------------------------------------------
    def _resolve_param(self, raw: str) -> str:
        """Resolve a ``${NAME}`` value against the resolved parameters."""
        value = raw.strip()
        if value.startswith("${") and value.endswith("}"):
            name = value[2:-1]
            if name not in self.params:
                raise ValueError(
                    f"Graph references parameter ${{{name}}} which is not "
                    "defined in the control or override file."
                )
            return self.params[name]
        return re.sub(
            r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
            lambda m: self.params.get(m.group(1), m.group(0)),
            value,
        )

    def _cte_name(self, component_name: str) -> str:
        return sanitize_identifier(component_name)

    def _upstream_cte(self, comp: Component, port: str = "in") -> str:
        up = self.graph.upstream(comp.name, port)
        if up is None:
            raise ValueError(
                f"Component {comp.name!r} ({comp.type}) has no connection "
                f"on port {port!r}; every non-input component needs one."
            )
        return self.component_cte[up.name]

    def _upstream_schema(self, comp: Component, port: str = "in") -> list[str]:
        up = self.graph.upstream(comp.name, port)
        if up is None:
            return []
        return self.schemas.get(up.name, [])

    # -- main entry ---------------------------------------------------------
    def translate(self) -> SqlResult:
        graph = self.graph
        inputs: list[InputInfo] = []
        outputs: list[OutputInfo] = []
        for comp in graph.components.values():
            if comp.type == "Input File":
                inputs.append(self._input_info(comp))
            elif comp.type == "Output File":
                outputs.append(self._output_info(comp))
        if not outputs:
            raise ValueError(
                "Graph has no Output File component; v1 needs exactly one "
                "output to generate the final SELECT."
            )
        if len(outputs) > 1:
            raise ValueError(
                "Graph has more than one Output File component "
                f"({[o.component for o in outputs]}); v1 supports exactly "
                "one output. Split the graph or use fan-out handling."
            )

        order = graph.topological_order()
        cte_defs: list[str] = []
        for name in order:
            comp = graph.components[name]
            if comp.type == "Output File":
                continue  # output is the final SELECT, not a CTE
            cte = self._cte_name(name)
            self.component_cte[name] = cte
            body, schema = self._component_sql(comp)
            self.schemas[name] = schema
            cte_defs.append(f"    {cte} AS (\n{body}\n    )")

        final_comp = graph.components[outputs[0].component]
        final_cte = self._upstream_cte(final_comp)
        sql_lines = [
            f"WITH",
            ",\n".join(cte_defs),
            f"SELECT * FROM {final_cte};",
        ]
        return SqlResult(
            sql="\n".join(sql_lines) + "\n",
            job_name=graph.name,
            inputs=inputs,
            outputs=outputs,
            cte_names=[self.component_cte[n] for n in order if n in self.component_cte],
            component_cte=dict(self.component_cte),
            schemas=dict(self.schemas),
        )

    # -- inputs / outputs ----------------------------------------------------
    def _input_info(self, comp: Component) -> InputInfo:
        raw_url = comp.param("url")
        if raw_url is None:
            raise ValueError(
                f"Input File component {comp.name!r} needs a 'url' parameter."
            )
        path = self._resolve_param(raw_url)
        param_name = (
            raw_url.strip()[2:-1]
            if raw_url.strip().startswith("${") and raw_url.strip().endswith("}")
            else ""
        )
        return InputInfo(
            component=comp.name,
            name=Path(path).stem,
            path=path,
            parameter=param_name,
            table=_table_name(path),
            format=_file_format(path),
            dml=comp.dml,
            dml_path=comp.dml_path,
        )

    def _output_info(self, comp: Component) -> OutputInfo:
        raw_url = comp.param("url")
        if raw_url is None:
            raise ValueError(
                f"Output File component {comp.name!r} needs a 'url' parameter."
            )
        path = self._resolve_param(raw_url)
        param_name = (
            raw_url.strip()[2:-1]
            if raw_url.strip().startswith("${") and raw_url.strip().endswith("}")
            else ""
        )
        return OutputInfo(
            component=comp.name,
            name=Path(path).stem,
            path=path,
            parameter=param_name,
            table=_table_name(path),
            format=_file_format(path),
        )

    # -- per-component SQL ---------------------------------------------------
    def _component_sql(self, comp: Component) -> tuple[str, list[str]]:
        handler = {
            "Input File": self._sql_input,
            "Reformat": self._sql_reformat,
            "Filter": self._sql_filter,
            "Join": self._sql_join,
            "Rollup": self._sql_rollup,
            "Sort": self._sql_sort,
            "Dedup Sort": self._sql_dedup_sort,
            "Union": self._sql_union,
            "Replicate": self._sql_passthrough,
            "Partition by Expression": self._sql_passthrough,
        }[comp.type]
        return handler(comp)

    def _sql_input(self, comp: Component) -> tuple[str, list[str]]:
        info = self._input_info(comp)
        schema = comp.dml.column_names if comp.dml else []
        return f"        SELECT * FROM {info.table}", schema

    def _sql_reformat(self, comp: Component) -> tuple[str, list[str]]:
        if not comp.transform_rules:
            raise ValueError(
                f"Reformat component {comp.name!r} has no <transform> rules."
            )
        upstream = self._upstream_cte(comp)
        selects = [
            f"{translate_expression(rule.expression)} AS {sanitize_identifier(rule.output_field)}"
            for rule in comp.transform_rules
        ]
        schema = [sanitize_identifier(r.output_field) for r in comp.transform_rules]
        body = "        SELECT " + ",\n               ".join(selects)
        body += f"\n        FROM {upstream}"
        return body, schema

    def _sql_filter(self, comp: Component) -> tuple[str, list[str]]:
        if not comp.expression:
            raise ValueError(
                f"Filter component {comp.name!r} has no <expression>."
            )
        upstream = self._upstream_cte(comp)
        schema = self._upstream_schema(comp)
        body = (
            f"        SELECT * FROM {upstream}\n"
            f"        WHERE {translate_expression(comp.expression)}"
        )
        return body, schema

    def _sql_join(self, comp: Component) -> tuple[str, list[str]]:
        left = self.graph.upstream(comp.name, "in0")
        right = self.graph.upstream(comp.name, "in1")
        if left is None or right is None:
            raise ValueError(
                f"Join component {comp.name!r} needs connections on both "
                "in0 and in1 ports."
            )
        if not comp.keys:
            raise ValueError(
                f"Join component {comp.name!r} needs join key(s) "
                "(<key> children or a 'key' parameter)."
            )
        join_type = (comp.param("join_type") or "inner").strip().lower()
        join_sql = {
            "inner": "INNER JOIN",
            "left": "LEFT JOIN",
            "left outer": "LEFT JOIN",
            "right": "RIGHT JOIN",
            "full": "FULL OUTER JOIN",
            "cross": "CROSS JOIN",
        }.get(join_type)
        if join_sql is None:
            raise ValueError(
                f"Join component {comp.name!r} has unsupported join_type "
                f"{join_type!r}; use inner, left, right, full or cross."
            )
        left_cte, right_cte = self.component_cte[left.name], self.component_cte[right.name]
        left_schema = self.schemas.get(left.name, [])
        right_schema = self.schemas.get(right.name, [])
        selects: list[str] = [f"l.{f} AS {f}" for f in left_schema]
        schema: list[str] = list(left_schema)
        for f in right_schema:
            if f in comp.keys:
                continue  # key already carried from the left side
            selects.append(f"r.{f} AS {f}")
            schema.append(f)
        if not selects:  # no DML anywhere: fall back to star expansion
            selects = ["l.*", "r.*"]
            schema = left_schema + [f for f in right_schema if f not in comp.keys]
        on_clause = " AND ".join(f"l.{k} = r.{k}" for k in comp.keys)
        body = (
            "        SELECT " + ",\n               ".join(selects)
            + f"\n        FROM {left_cte} AS l\n"
            + f"        {join_sql} {right_cte} AS r"
            + (f"\n        ON {on_clause}" if join_sql != "CROSS JOIN" else "")
        )
        return body, schema

    def _sql_rollup(self, comp: Component) -> tuple[str, list[str]]:
        if not comp.keys:
            raise ValueError(
                f"Rollup component {comp.name!r} needs group-by key(s)."
            )
        if not comp.aggregates:
            raise ValueError(
                f"Rollup component {comp.name!r} needs at least one "
                "<aggregate>."
            )
        upstream = self._upstream_cte(comp)
        selects = list(comp.keys)
        schema = list(comp.keys)
        for agg in comp.aggregates:
            fn = _AGG_SQL.get(agg.function.lower())
            if fn is None:
                raise ValueError(
                    f"Rollup {comp.name!r}: unsupported aggregate function "
                    f"{agg.function!r}; use sum, count, avg, min or max."
                )
            arg = "*" if agg.field == "*" else agg.field
            selects.append(f"{fn}({arg}) AS {sanitize_identifier(agg.output)}")
            schema.append(sanitize_identifier(agg.output))
        body = (
            "        SELECT " + ",\n               ".join(selects)
            + f"\n        FROM {upstream}"
            + "\n        GROUP BY " + ", ".join(comp.keys)
        )
        return body, schema

    def _sql_sort(self, comp: Component) -> tuple[str, list[str]]:
        upstream = self._upstream_cte(comp)
        schema = self._upstream_schema(comp)
        direction = (comp.param("direction") or "asc").strip().upper()
        if direction not in ("ASC", "DESC"):
            raise ValueError(
                f"Sort component {comp.name!r}: direction must be asc/desc."
            )
        order_by = ", ".join(f"{k} {direction}" for k in comp.keys) if comp.keys else ""
        body = f"        SELECT * FROM {upstream}"
        if order_by:
            body += f"\n        ORDER BY {order_by}"
        return body, schema

    def _sql_dedup_sort(self, comp: Component) -> tuple[str, list[str]]:
        upstream = self._upstream_cte(comp)
        schema = self._upstream_schema(comp)
        order_by = ", ".join(comp.keys) if comp.keys else ""
        body = f"        SELECT DISTINCT * FROM {upstream}"
        if order_by:
            body += f"\n        ORDER BY {order_by}"
        return body, schema

    def _sql_union(self, comp: Component) -> tuple[str, list[str]]:
        incoming = self.graph.incoming(comp.name)
        if len(incoming) < 2:
            raise ValueError(
                f"Union component {comp.name!r} needs at least two incoming "
                "connections."
            )
        parts = []
        schema: list[str] = []
        for i, conn in enumerate(incoming):
            up = self.graph.components[conn.source_component]
            parts.append(f"        SELECT * FROM {self.component_cte[up.name]}")
            if i == 0:
                schema = self.schemas.get(up.name, [])
        return "\n        UNION ALL\n".join(parts), schema

    def _sql_passthrough(self, comp: Component) -> tuple[str, list[str]]:
        upstream = self._upstream_cte(comp)
        return f"        SELECT * FROM {upstream}", self._upstream_schema(comp)
