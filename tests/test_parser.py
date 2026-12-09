"""Tests for the parsers: DML, XFR, graph, control and override files."""

from pathlib import Path

import pytest

from abinitio_migration_studio.parser import (
    parse_control_file,
    parse_dml,
    parse_graph,
    parse_override_file,
    parse_xfr,
    resolve_parameters,
    overrides_for_env,
)

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "sample_customer_orders"


def test_parse_dml_basic():
    record = parse_dml(
        'record\n string(",") customer_id;\n string("\\n") name;\nend\n'
    )
    assert record.column_names == ["customer_id", "name"]
    assert record.fields[0].type == "string"
    assert record.fields[0].delimiter == ","
    assert record.fields[1].delimiter == "\n"


def test_parse_dml_types_and_params():
    record = parse_dml(
        "record\n"
        "  int(\",\") qty;\n"
        "  decimal(10,2) price;\n"
        "  string(50) code;\n"
        "  date(\",\") order_date;\n"
        "end\n"
    )
    assert [f.type for f in record.fields] == ["int", "decimal", "string", "date"]
    assert record.fields[1].type_params == "10,2"
    assert record.fields[2].type_params == "50"


def test_parse_dml_date_with_format_and_delimiter():
    # Real Ab Initio form from the public DML/XFR deck:
    # date("DD-MM-YY")(",") join_date;
    record = parse_dml(
        "record\n"
        '  decimal(",") id;\n'
        '  date("DD-MM-YY")(",") join_date;\n'
        "  decimal(7,2) salary_per_day;\n"
        '  string(",") first_name;\n'
        '  string("\\n") last_name;\n'
        "end\n"
    )
    assert record.column_names == [
        "id", "join_date", "salary_per_day", "first_name", "last_name",
    ]
    assert record.fields[1].type == "date"
    assert record.fields[1].type_params == "DD-MM-YY"
    assert record.fields[1].delimiter == ","
    assert record.fields[2].type_params == "7,2"
    assert record.fields[4].delimiter == "\n"


def test_parse_dml_unknown_type_rejected():
    with pytest.raises(ValueError, match="Unsupported DML type"):
        parse_dml("record\n vector(\",\") x;\nend\n")


def test_parse_xfr_rules():
    rules = parse_xfr(
        "out.a :: in.a;\n"
        "out.total :: in.qty * in.price;\n"
        "out.name :: upper(in.name);\n"
    )
    assert [r.output_field for r in rules] == ["a", "total", "name"]
    assert rules[1].expression == "in.qty * in.price"
    assert rules[2].expression == "upper(in.name)"


def test_parse_xfr_passthrough_rejected():
    with pytest.raises(ValueError, match="Passthrough"):
        parse_xfr("out.* :: in.*;")


def test_parse_graph_components_and_connections():
    graph = parse_graph(EXAMPLES / "sample.mp")
    assert graph.name == "sample_customer_orders"
    assert len(graph.components) == 7
    assert graph.components["JOIN_ORDERS"].type == "Join"
    assert graph.components["JOIN_ORDERS"].keys == ["customer_id"]
    assert graph.components["FILTER_POSITIVE"].expression == "total_amount > 0"
    rollup = graph.components["ROLLUP_CUSTOMER"]
    assert rollup.keys == ["customer_id", "customer_name", "region"]
    assert [(a.function, a.field) for a in rollup.aggregates] == [
        ("sum", "total_amount"),
        ("count", "order_id"),
    ]
    assert len(graph.connections) == 6
    order = graph.topological_order()
    assert order.index("IN_CUSTOMERS") < order.index("JOIN_ORDERS")
    assert order.index("ROLLUP_CUSTOMER") < order.index("OUT_SUMMARY")


def test_parse_graph_loads_dml():
    graph = parse_graph(EXAMPLES / "sample.mp")
    customers = graph.components["IN_CUSTOMERS"]
    assert customers.dml is not None
    assert customers.dml.column_names == ["customer_id", "name", "region"]
    orders = graph.components["IN_ORDERS"]
    assert [f.type for f in orders.dml.fields] == ["string", "string", "int", "decimal"]


def test_control_file_substitution():
    control = parse_control_file(EXAMPLES / "sample.ctl")
    resolved = resolve_parameters(control)
    assert resolved["INPUT_CUSTOMERS"] == "examples/sample_customer_orders/input/customers.csv"
    assert resolved["OUTPUT_SUMMARY"] == "generated/sample_customer_orders/output/customer_order_summary.csv"


def test_control_file_unresolved_parameter_errors():
    control = parse_control_file(EXAMPLES / "sample.ctl")
    control.parameters.pop("DATA_DIR")
    with pytest.raises(ValueError, match="Unresolved parameter"):
        resolve_parameters(control)


def test_override_file_envs():
    overrides = parse_override_file(EXAMPLES / "sample.ovr")
    assert overrides["dev"]["OUTPUT_DIR"] == "generated/sample_customer_orders/output"
    assert overrides["prod"]["DATA_DIR"] == "/data/prod/input"
    control = parse_control_file(EXAMPLES / "sample.ctl")
    prod = resolve_parameters(control, overrides_for_env(overrides, "prod"))
    assert prod["OUTPUT_SUMMARY"] == "/data/prod/output/customer_order_summary.csv"
    dev = resolve_parameters(control, overrides_for_env(overrides, "dev"))
    assert dev["DATA_DIR"] == "examples/sample_customer_orders/input"
