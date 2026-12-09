"""Tests for expression translation and the SQL translator."""

from pathlib import Path

from abinitio_migration_studio.parser import (
    parse_control_file,
    parse_graph,
    resolve_parameters,
)
from abinitio_migration_studio.translator import SqlTranslator, translate_expression

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "sample_customer_orders"


def _sample_sql():
    graph = parse_graph(EXAMPLES / "sample.mp")
    control = parse_control_file(EXAMPLES / "sample.ctl")
    resolved = resolve_parameters(control)
    return SqlTranslator(graph, resolved).translate()


def test_translate_expression_arithmetic_and_functions():
    assert translate_expression("in.qty * in.price") == "qty * price"
    assert translate_expression("upper(in.name)") == "upper(name)"
    assert translate_expression("string_concat(in.first, in.last)") == "first || last"
    assert translate_expression("trim(lower(in.code))") == "trim(lower(code))"


def test_translate_expression_cast_and_date():
    assert translate_expression("(decimal) in.amount") == "CAST(amount AS DECIMAL(18,2))"
    assert translate_expression("(int) in.qty") == "CAST(qty AS INTEGER)"
    assert translate_expression("to_date(in.d, 'yyyy-MM-dd')") == "DATE(d)"


def test_translate_expression_if_else():
    sql = translate_expression("if (in.qty > 0) in.price else 0")
    assert sql == "CASE WHEN qty > 0 THEN price ELSE 0 END"


def test_translate_expression_logical_ops():
    assert translate_expression("in.a == 1 && in.b != 2") == "a = 1 AND b != 2"
    assert translate_expression("in.a > 0 || in.b < 0") == "a > 0 OR b < 0"


def test_translate_expression_join_prefixes():
    sql = translate_expression("in0.customer_id = in1.customer_id")
    assert sql == "l.customer_id = r.customer_id"


def test_full_example_sql_has_ctes_in_order():
    result = _sample_sql()
    sql = result.sql
    assert sql.startswith("WITH")
    positions = [sql.index(cte) for cte in result.cte_names]
    assert positions == sorted(positions)
    assert result.cte_names == [
        "in_customers", "in_orders", "join_orders", "reformat_orders",
        "filter_positive", "rollup_customer",
    ]
    assert sql.rstrip().endswith("SELECT * FROM rollup_customer;")


def test_full_example_sql_join_and_rollup():
    sql = _sample_sql().sql
    assert "INNER JOIN in_orders AS r" in sql
    assert "ON l.customer_id = r.customer_id" in sql
    assert "upper(name) AS customer_name" in sql
    assert "qty * price AS total_amount" in sql
    assert "WHERE total_amount > 0" in sql
    assert "SUM(total_amount) AS total_amount" in sql
    assert "COUNT(order_id) AS order_count" in sql
    assert "GROUP BY customer_id, customer_name, region" in sql


def test_full_example_sql_inputs_outputs():
    result = _sample_sql()
    assert [i.table for i in result.inputs] == ["customers", "orders"]
    assert [o.table for o in result.outputs] == ["customer_order_summary"]
    assert result.inputs[0].dml is not None
