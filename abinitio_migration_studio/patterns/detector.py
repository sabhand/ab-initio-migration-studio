"""Automatic pattern detection over a parsed Ab Initio graph.

The detector inspects components, connections, transform text, filter
expressions and join keys — never the job name — and reports which common
migration patterns the graph exhibits, with a confidence (0.0-1.0) and the
evidence (component names) behind each call. A pattern that is not
confidently present is reported as *not detected*, never claimed.

Confidence guide: >= 0.85 is a strong structural match (the components
that define the pattern are present and wired the way the pattern
requires); 0.6-0.84 is a heuristic match (naming or partial structure);
below 0.6 the pattern is reported as not detected.

Supported patterns (see README.md "Pattern detection" for details):

* staging_to_cleanse_to_load
* lookup_enrichment
* dedup_and_surrogate_key
* aggregation_summary
* filter_with_reject_flow
* fan_out_split
* union_merge
* incremental_delta_load
* reformat_only_passthrough
* sort_then_aggregate
* type_conversion_and_cleansing
* join_then_aggregate (composite)
* lookup_then_filter (composite)

To add a pattern: write a ``_detect_<name>`` function returning a
``PatternDetection``, register it in ``ALL_PATTERNS``, add its helper
mapping in ``generator.config_generator`` / ``pattern_helpers.py``,
and document it in README.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..parser.graph_parser import Component, Graph
from ..parser.xfr_parser import XfrRule

__all__ = ["PatternDetection", "detect_patterns", "ALL_PATTERNS", "PATTERN_DESCRIPTIONS"]

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class PatternDetection:
    """One pattern's verdict for a graph."""

    name: str
    detected: bool
    confidence: float  # 0.0-1.0; meaningful only when detected
    evidence: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)
    description: str = ""
    sql_ctes: list[str] = field(default_factory=list)
    helper_files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "detected": self.detected,
            "confidence": round(self.confidence, 2),
            "evidence": self.evidence,
            "components": self.components,
            "description": self.description,
            "sql_ctes": self.sql_ctes,
            "helper_files": self.helper_files,
        }


PATTERN_DESCRIPTIONS = {
    "staging_to_cleanse_to_load": "Raw input is cleansed (Reformat/Filter) and then loaded to an output.",
    "lookup_enrichment": "A stream is joined to a reference/dimension input to add descriptive attributes.",
    "dedup_and_surrogate_key": "Duplicate rows are removed (Dedup Sort / distinct) and/or a surrogate key is generated.",
    "aggregation_summary": "Rows are rolled up into a summary (Rollup / GROUP BY).",
    "filter_with_reject_flow": "A Filter splits off rejected rows to a separate reject/error output.",
    "fan_out_split": "One stream is fanned out to several downstream branches or outputs.",
    "union_merge": "Several inputs are merged into one stream (Union / Gather).",
    "incremental_delta_load": "Only new-or-changed rows are processed, usually by joining against a previous/target dataset.",
    "reformat_only_passthrough": "A Reformat only renames or casts fields — no business logic.",
    "sort_then_aggregate": "Data is sorted immediately before a Rollup.",
    "type_conversion_and_cleansing": "A Reformat casts types or cleanses text (trim/upper/lower/to_date/null handling).",
    "join_then_aggregate": "A Join feeds directly (or via cleansing) into a Rollup.",
    "lookup_then_filter": "A Join's enriched stream is filtered downstream.",
}


def _det(
    name: str,
    detected: bool,
    confidence: float,
    evidence: list[str],
    components: list[str],
) -> PatternDetection:
    return PatternDetection(
        name=name,
        detected=detected,
        confidence=confidence if detected else 0.0,
        evidence=evidence,
        components=components,
        description=PATTERN_DESCRIPTIONS[name],
    )


# ---------------------------------------------------------------------------
# Graph helpers
# ---------------------------------------------------------------------------

_LOOKUP_HINTS = ("lookup", "look_up", "dim", "dimension", "ref", "reference", "master", "code")
_DELTA_HINTS = ("prev", "previous", "prior", "history", "hist", "target", "existing", "delta", "incremental", "last_run", "lastload")
_REJECT_HINTS = ("reject", "error", "bad", "invalid", "quarantine")


def _name_hints(name: str, hints: tuple[str, ...]) -> bool:
    lowered = name.lower()
    return any(h in lowered for h in hints)


def _is_downstream_of(graph: Graph, ancestor: str, descendant: str) -> bool:
    """True if ``descendant`` is reachable from ``ancestor`` via connections."""
    seen = set()
    stack = [ancestor]
    while stack:
        node = stack.pop()
        if node == descendant:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(c.target_component for c in graph.outgoing(node))
    return False


def _downstream_of_type(graph: Graph, start: str, type_name: str) -> list[Component]:
    """All downstream components of a given type reachable from ``start``."""
    found: list[Component] = []
    seen = set()
    stack = [start]
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        for conn in graph.outgoing(node):
            target = graph.components[conn.target_component]
            if target.type == type_name:
                found.append(target)
            stack.append(conn.target_component)
    return found


def _all_transform_text(graph: Graph) -> list[tuple[Component, str]]:
    out = []
    for comp in graph.components.values():
        if comp.transform:
            out.append((comp, comp.transform))
    return out


# ---------------------------------------------------------------------------
# Individual detectors
# ---------------------------------------------------------------------------


def _detect_staging_to_cleanse_to_load(graph: Graph) -> PatternDetection:
    inputs = graph.components_of_type("Input File")
    outputs = graph.components_of_type("Output File")
    cleansers = graph.components_of_type("Reformat") + graph.components_of_type("Filter")
    if not inputs or not outputs or not cleansers:
        return _det("staging_to_cleanse_to_load", False, 0.0,
                    ["Needs an Input File, a Reformat/Filter, and an Output File in one chain."],
                    [])
    # A cleanser must sit between an input and an output.
    for cleanser in cleansers:
        upstream_names = {c.source_component for c in graph.incoming(cleanser.name)}
        downstream = _downstream_of_type(graph, cleanser.name, "Output File")
        reaches_input = any(
            _is_downstream_of(graph, inp.name, cleanser.name) for inp in inputs
        )
        if downstream and reaches_input:
            return _det(
                "staging_to_cleanse_to_load", True, 0.95,
                [f"Input(s) {[i.name for i in inputs]} feed {cleanser.name} ({cleanser.type}) "
                 f"which feeds Output {[o.name for o in downstream]}."],
                [cleanser.name] + [o.name for o in downstream],
            )
    return _det("staging_to_cleanse_to_load", False, 0.0,
                ["No Reformat/Filter sits between an input and an output."], [])


def _detect_lookup_enrichment(graph: Graph) -> PatternDetection:
    for join in graph.components_of_type("Join"):
        left = graph.upstream(join.name, "in0")
        right = graph.upstream(join.name, "in1")
        for side, other in ((left, right), (right, left)):
            if side is None:
                continue
            if _name_hints(side.name, _LOOKUP_HINTS):
                return _det(
                    "lookup_enrichment", True, 0.9,
                    [f"Join {join.name} joins against {side.name}, whose name "
                     "suggests a lookup/dimension/reference dataset."],
                    [join.name, side.name],
                )
        # Fallback heuristic: one join side is a plain, untransformed
        # Input File — the classic "fact joined to a reference file" shape.
        plain_inputs = [
            s for s in (left, right)
            if s is not None and s.type == "Input File"
        ]
        if plain_inputs:
            side = plain_inputs[0]
            return _det(
                "lookup_enrichment", True, 0.7,
                [f"Join {join.name} joins the main stream against {side.name}, "
                 "a direct Input File with no upstream transform (typical "
                 "dimension/lookup shape)."],
                [join.name, side.name],
            )
    return _det("lookup_enrichment", False, 0.0,
                ["No Join component found."], [])


def _detect_dedup_and_surrogate_key(graph: Graph) -> PatternDetection:
    dedups = graph.components_of_type("Dedup Sort")
    if dedups:
        return _det(
            "dedup_and_surrogate_key", True, 0.95,
            [f"Dedup Sort component(s): {[d.name for d in dedups]}."],
            [d.name for d in dedups],
        )
    for comp, text in _all_transform_text(graph):
        lowered = text.lower()
        if "row_number" in lowered or "dense_rank" in lowered or "next_in_sequence" in lowered:
            return _det(
                "dedup_and_surrogate_key", True, 0.85,
                [f"Transform in {comp.name} generates a row number / sequence key."],
                [comp.name],
            )
        if "distinct" in lowered:
            return _det(
                "dedup_and_surrogate_key", True, 0.7,
                [f"Transform in {comp.name} uses DISTINCT."],
                [comp.name],
            )
    return _det("dedup_and_surrogate_key", False, 0.0,
                ["No Dedup Sort, distinct, or row-number/sequence key found."], [])


def _detect_aggregation_summary(graph: Graph) -> PatternDetection:
    rollups = graph.components_of_type("Rollup")
    if rollups:
        evidence = [
            f"Rollup {r.name} groups by {', '.join(r.keys)} with "
            f"{', '.join(f'{a.function}({a.field}) as {a.output}' for a in r.aggregates)}."
            for r in rollups
        ]
        return _det("aggregation_summary", True, 0.95, evidence,
                    [r.name for r in rollups])
    return _det("aggregation_summary", False, 0.0,
                ["No Rollup component found."], [])


def _detect_filter_with_reject_flow(graph: Graph) -> PatternDetection:
    for filt in graph.components_of_type("Filter"):
        downstream = graph.downstream(filt.name)
        reject_targets = [
            d for d in downstream if _name_hints(d.name, _REJECT_HINTS)
        ]
        if reject_targets:
            return _det(
                "filter_with_reject_flow", True, 0.95,
                [f"Filter {filt.name} feeds reject/error branch "
                 f"{[d.name for d in reject_targets]} as well as the main flow."],
                [filt.name] + [d.name for d in reject_targets],
            )
        # A Filter with two or more outgoing branches where one branch ends
        # in an Output File that is not the main output is also a reject flow.
        if len(downstream) >= 2:
            branch_outputs = [
                d for d in downstream if d.type == "Output File"
            ]
            if branch_outputs:
                return _det(
                    "filter_with_reject_flow", True, 0.75,
                    [f"Filter {filt.name} fans out to {len(downstream)} branches, "
                     f"including output(s) {[d.name for d in branch_outputs]}."],
                    [filt.name] + [d.name for d in downstream],
                )
    return _det("filter_with_reject_flow", False, 0.0,
                ["No Filter feeds a reject/error branch."], [])


def _detect_fan_out_split(graph: Graph) -> PatternDetection:
    # Explicit split components.
    for type_name in ("Replicate", "Partition by Expression"):
        comps = graph.components_of_type(type_name)
        if comps:
            return _det(
                "fan_out_split", True, 0.95,
                [f"{type_name} component(s): {[c.name for c in comps]}."],
                [c.name for c in comps],
            )
    # One component feeding two or more distinct downstream components.
    for comp in graph.components.values():
        targets = {c.target_component for c in graph.outgoing(comp.name)}
        if len(targets) >= 2:
            return _det(
                "fan_out_split", True, 0.9,
                [f"{comp.name} ({comp.type}) fans out to {sorted(targets)}."],
                [comp.name] + sorted(targets),
            )
    # Several Output Files fed by the same upstream chain.
    outputs = graph.components_of_type("Output File")
    if len(outputs) >= 2:
        return _det(
            "fan_out_split", True, 0.7,
            [f"Graph has {len(outputs)} Output File components: "
             f"{[o.name for o in outputs]}."],
            [o.name for o in outputs],
        )
    return _det("fan_out_split", False, 0.0,
                ["No component fans out to multiple branches or outputs."], [])


def _detect_union_merge(graph: Graph) -> PatternDetection:
    unions = graph.components_of_type("Union")
    if unions:
        return _det(
            "union_merge", True, 0.95,
            [f"Union component(s): {[u.name for u in unions]}."],
            [u.name for u in unions],
        )
    # A non-Join component with two or more incoming connections from
    # different Input Files is a merge.
    for comp in graph.components.values():
        if comp.type in ("Join", "Union"):
            continue
        sources = {c.source_component for c in graph.incoming(comp.name)}
        input_sources = [
            s for s in sources if graph.components[s].type == "Input File"
        ]
        if len(input_sources) >= 2:
            return _det(
                "union_merge", True, 0.75,
                [f"{comp.name} merges inputs {sorted(input_sources)}."],
                [comp.name] + sorted(input_sources),
            )
    return _det("union_merge", False, 0.0,
                ["No Union component and no multi-input merge found."], [])


def _detect_incremental_delta_load(graph: Graph) -> PatternDetection:
    for comp in graph.components.values():
        if _name_hints(comp.name, _DELTA_HINTS):
            return _det(
                "incremental_delta_load", True, 0.8,
                [f"Component {comp.name} ({comp.type}) is named like a "
                 "previous/target/delta dataset."],
                [comp.name],
            )
    for comp in graph.components.values():
        expr = (comp.expression or "").lower()
        if re.search(r"\b(new|changed|updated|is_new|is_changed)\b", expr):
            return _det(
                "incremental_delta_load", True, 0.75,
                [f"Filter {comp.name} selects new-or-changed rows: "
                 f"{comp.expression!r}."],
                [comp.name],
            )
    for join in graph.components_of_type("Join"):
        for port in ("in0", "in1"):
            side = graph.upstream(join.name, port)
            if side is not None and _name_hints(side.name, _DELTA_HINTS):
                return _det(
                    "incremental_delta_load", True, 0.8,
                    [f"Join {join.name} compares against {side.name}, a "
                     "previous/target dataset."],
                    [join.name, side.name],
                )
    return _det("incremental_delta_load", False, 0.0,
                ["No previous/target dataset, delta naming, or new-or-changed filter found."], [])


_SIMPLE_RULE_RE = re.compile(
    r"^\s*out\.\w+\s*::\s*(?:\(\s*(?:decimal|int|integer|string|date)\s*\)\s*)?"
    r"in\d*\.\w+\s*$"
)


def _detect_reformat_only_passthrough(graph: Graph) -> PatternDetection:
    reformats = graph.components_of_type("Reformat")
    if not reformats:
        return _det("reformat_only_passthrough", False, 0.0,
                    ["No Reformat component found."], [])
    pure = []
    for comp in reformats:
        if not comp.transform_rules:
            continue
        if all(_SIMPLE_RULE_RE.match(f"out.{r.output_field} :: {r.expression}")
               for r in comp.transform_rules):
            pure.append(comp)
    if pure:
        return _det(
            "reformat_only_passthrough", True, 0.9,
            [f"Reformat {c.name} only renames/casts fields "
             f"({len(c.transform_rules)} rule(s), no arithmetic or functions)."
             for c in pure],
            [c.name for c in pure],
        )
    return _det("reformat_only_passthrough", False, 0.0,
                ["Every Reformat contains business logic (arithmetic, functions, or conditions)."], [])


def _detect_sort_then_aggregate(graph: Graph) -> PatternDetection:
    for rollup in graph.components_of_type("Rollup"):
        up = graph.upstream(rollup.name)
        if up is not None and up.type == "Sort":
            return _det(
                "sort_then_aggregate", True, 0.95,
                [f"Sort {up.name} feeds directly into Rollup {rollup.name}."],
                [up.name, rollup.name],
            )
    return _det("sort_then_aggregate", False, 0.0,
                ["No Sort immediately upstream of a Rollup."], [])


_CLEANSE_FNS = ("trim(", "upper(", "lower(", "to_date(", "string_concat(",
                "is_null", "nvl(", "if (")


def _detect_type_conversion_and_cleansing(graph: Graph) -> PatternDetection:
    hits: list[str] = []
    comps: list[str] = []
    for comp, text in _all_transform_text(graph):
        lowered = text.lower()
        found = [fn for fn in _CLEANSE_FNS if fn in lowered]
        found += ["cast"] if re.search(r"\(\s*(decimal|int|integer|string|date)\s*\)", lowered) else []
        if found:
            hits.append(f"Reformat {comp.name} uses {', '.join(sorted(set(found)))}.")
            comps.append(comp.name)
    if hits:
        return _det("type_conversion_and_cleansing", True, 0.85, hits, comps)
    return _det("type_conversion_and_cleansing", False, 0.0,
                ["No casts, trim/upper/lower, to_date, or null handling in any Reformat."], [])


def _detect_join_then_aggregate(graph: Graph) -> PatternDetection:
    rollups = graph.components_of_type("Rollup")
    joins = graph.components_of_type("Join")
    if not rollups or not joins:
        return _det("join_then_aggregate", False, 0.0,
                    ["Needs both a Join and a downstream Rollup."], [])
    for join in joins:
        downstream_rollups = _downstream_of_type(graph, join.name, "Rollup")
        if downstream_rollups:
            return _det(
                "join_then_aggregate", True, 0.95,
                [f"Join {join.name} feeds Rollup "
                 f"{[r.name for r in downstream_rollups]}."],
                [join.name] + [r.name for r in downstream_rollups],
            )
    return _det("join_then_aggregate", False, 0.0,
                ["No Rollup is downstream of a Join."], [])


def _detect_lookup_then_filter(graph: Graph) -> PatternDetection:
    joins = graph.components_of_type("Join")
    if not joins:
        return _det("lookup_then_filter", False, 0.0,
                    ["No Join component found."], [])
    for join in joins:
        filters = _downstream_of_type(graph, join.name, "Filter")
        if filters:
            return _det(
                "lookup_then_filter", True, 0.95,
                [f"Join {join.name} is followed by Filter "
                 f"{[f.name for f in filters]}."],
                [join.name] + [f.name for f in filters],
            )
    return _det("lookup_then_filter", False, 0.0,
                ["No Filter is downstream of a Join."], [])


_DETECTORS = {
    "staging_to_cleanse_to_load": _detect_staging_to_cleanse_to_load,
    "lookup_enrichment": _detect_lookup_enrichment,
    "dedup_and_surrogate_key": _detect_dedup_and_surrogate_key,
    "aggregation_summary": _detect_aggregation_summary,
    "filter_with_reject_flow": _detect_filter_with_reject_flow,
    "fan_out_split": _detect_fan_out_split,
    "union_merge": _detect_union_merge,
    "incremental_delta_load": _detect_incremental_delta_load,
    "reformat_only_passthrough": _detect_reformat_only_passthrough,
    "sort_then_aggregate": _detect_sort_then_aggregate,
    "type_conversion_and_cleansing": _detect_type_conversion_and_cleansing,
    "join_then_aggregate": _detect_join_then_aggregate,
    "lookup_then_filter": _detect_lookup_then_filter,
}

ALL_PATTERNS = list(_DETECTORS)

# Pattern -> helper modules (shared library + copied into generated/helpers/).
PATTERN_HELPERS: dict[str, list[str]] = {
    "lookup_enrichment": ["lookup"],
    "dedup_and_surrogate_key": ["dedup"],
    "aggregation_summary": ["aggregation"],
    "filter_with_reject_flow": ["dq_checks", "reject_handling"],
    "incremental_delta_load": ["delta", "scd"],
    "type_conversion_and_cleansing": ["dq_checks"],
    "join_then_aggregate": ["aggregation"],
    "lookup_then_filter": ["lookup"],
    "fan_out_split": ["split"],
}

ALWAYS_HELPERS = ["config_loader", "io_utils", "logging_utils"]


def detect_patterns(
    graph: Graph, component_cte: dict[str, str] | None = None
) -> list[PatternDetection]:
    """Detect all known patterns in ``graph``.

    Returns one :class:`PatternDetection` per known pattern, detected
    ones first, each in the order of ``ALL_PATTERNS`` within its group.
    ``component_cte`` (from the SQL translator) fills in the ``sql_ctes``
    for each detected pattern when provided.
    """
    results: list[PatternDetection] = []
    for name in ALL_PATTERNS:
        detection = _DETECTORS[name](graph)
        detection.helper_files = (
            [f"helpers/{h}.py" for h in PATTERN_HELPERS.get(name, [])]
            if detection.detected
            else []
        )
        if detection.detected and component_cte:
            detection.sql_ctes = [
                component_cte[c] for c in detection.components if c in component_cte
            ]
        results.append(detection)
    detected = [r for r in results if r.detected]
    not_detected = [r for r in results if not r.detected]
    return detected + not_detected
