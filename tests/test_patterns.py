"""Tests for automatic pattern detection.

The sample graph must trigger the patterns its structure actually has
— and must NOT trigger patterns it does not have. A second, synthetic
fixture graph (fan-out + reject flow) proves detection is generic and
not hard-coded to the sample job.
"""

from pathlib import Path

from abinitio_migration_studio.parser import parse_graph
from abinitio_migration_studio.patterns import detect_patterns

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples" / "sample_customer_orders"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _detected_names(graph):
    return {d.name: d for d in detect_patterns(graph) if d.detected}


def test_sample_graph_detected_patterns():
    graph = parse_graph(EXAMPLES / "sample.mp")
    detected = _detected_names(graph)
    for expected in (
        "staging_to_cleanse_to_load",
        "lookup_enrichment",
        "aggregation_summary",
        "type_conversion_and_cleansing",
        "join_then_aggregate",
        "lookup_then_filter",
    ):
        assert expected in detected, f"{expected} should be detected for the sample"
        assert detected[expected].confidence >= 0.6
        assert detected[expected].evidence, f"{expected} needs evidence"
        assert detected[expected].components, f"{expected} needs components"


def test_sample_graph_not_detected_patterns():
    graph = parse_graph(EXAMPLES / "sample.mp")
    detected = _detected_names(graph)
    # The sample Reformat does real maths (qty*price) and upper(), so it
    # is not a rename-only passthrough; there is no dedup, sort, union,
    # reject branch, fan-out, or delta logic.
    for absent in (
        "reformat_only_passthrough",
        "dedup_and_surrogate_key",
        "sort_then_aggregate",
        "union_merge",
        "filter_with_reject_flow",
        "fan_out_split",
        "incremental_delta_load",
    ):
        assert absent not in detected, f"{absent} must NOT be detected for the sample"


def test_sample_graph_detection_carries_ctes():
    from abinitio_migration_studio.parser import parse_control_file, resolve_parameters
    from abinitio_migration_studio.translator import SqlTranslator

    graph = parse_graph(EXAMPLES / "sample.mp")
    control = parse_control_file(EXAMPLES / "sample.ctl")
    result = SqlTranslator(graph, resolve_parameters(control)).translate()
    detections = {d.name: d for d in detect_patterns(graph, result.component_cte)}
    agg = detections["aggregation_summary"]
    assert agg.sql_ctes == ["rollup_customer"]
    assert agg.helper_files == ["helpers/aggregation.py"]


def test_fixture_graph_fan_out_and_reject_flow():
    graph = parse_graph(FIXTURES / "fanout_reject.mp")
    detected = _detected_names(graph)
    assert "fan_out_split" in detected
    assert "filter_with_reject_flow" in detected
    assert detected["filter_with_reject_flow"].confidence >= 0.9
    assert "FILTER_VALID" in detected["fan_out_split"].components
    assert "REJECT_OUT" in detected["filter_with_reject_flow"].components


def test_fixture_graph_reformat_is_passthrough():
    graph = parse_graph(FIXTURES / "fanout_reject.mp")
    detected = _detected_names(graph)
    # CLEANSE_TXN only renames and casts — a pure passthrough reformat.
    assert "reformat_only_passthrough" in detected
    assert "type_conversion_and_cleansing" in detected  # the (decimal) cast
    assert "aggregation_summary" not in detected
    assert "lookup_enrichment" not in detected


def test_detector_reports_all_patterns():
    from abinitio_migration_studio.patterns import ALL_PATTERNS

    graph = parse_graph(EXAMPLES / "sample.mp")
    detections = detect_patterns(graph)
    assert [d.name for d in detections if d.detected]  # at least one
    assert {d.name for d in detections} == set(ALL_PATTERNS)
    assert all(0.0 <= d.confidence <= 1.0 for d in detections)
