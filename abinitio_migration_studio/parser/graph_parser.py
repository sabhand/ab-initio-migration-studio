"""Parser for the simplified Ab Initio graph format (.mp as XML).

v1 supports a *documented, simplified* XML export of an Ab Initio graph —
not Ab Initio's proprietary binary .mp file. A graph looks like::

    <graph name="sample_customer_orders">
      <components>
        <component name="IN_CUSTOMERS" type="Input File">
          <parameter name="url" value="${INPUT_CUSTOMERS}"/>
          <parameter name="dml" value="customers.dml"/>
        </component>
        <component name="JOIN_ORDERS" type="Join">
          <parameter name="key" value="customer_id"/>
          <parameter name="join_type" value="inner"/>
        </component>
        <component name="REFORMAT_ORDERS" type="Reformat">
          <transform><![CDATA[
            out.customer_id :: in.customer_id;
            out.total_amount :: in.qty * in.price;
          ]]></transform>
        </component>
        <component name="FILTER_POSITIVE" type="Filter by Expression">
          <expression><![CDATA[total_amount > 0]]></expression>
        </component>
        <component name="ROLLUP_CUSTOMER" type="Rollup">
          <key name="customer_id"/>
          <aggregate output="total_amount" function="sum" field="total_amount"/>
          <aggregate output="order_count" function="count" field="order_id"/>
        </component>
        <component name="OUT_SUMMARY" type="Output File">
          <parameter name="url" value="${OUTPUT_SUMMARY}"/>
          <parameter name="dml" value="summary.dml"/>
        </component>
      </components>
      <connections>
        <connection from="IN_CUSTOMERS.out" to="JOIN_ORDERS.in0"/>
        <connection from="IN_ORDERS.out" to="JOIN_ORDERS.in1"/>
        <connection from="JOIN_ORDERS.out" to="REFORMAT_ORDERS.in"/>
      </connections>
    </graph>

Supported component types: Input File, Output File, Reformat, Filter by
Expression (``Filter``), Join, Rollup, Sort, Dedup Sort, Union (Gather),
Replicate, Partition by Expression. DML is referenced with a ``dml``
parameter naming a ``.dml`` file next to the graph (or inline
``<dml>record ... end</dml>`` text). Keys may be given as ``<key
name="..."/>`` children or as a comma-separated ``key`` parameter.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .dml_parser import DmlRecord, parse_dml
from .xfr_parser import XfrRule, parse_xfr

__all__ = [
    "Aggregate",
    "Component",
    "Connection",
    "Graph",
    "Port",
    "SUPPORTED_TYPES",
    "parse_graph",
]

# Canonical type name -> accepted spellings (case-insensitive).
_TYPE_ALIASES = {
    "input file": "Input File",
    "input": "Input File",
    "output file": "Output File",
    "output": "Output File",
    "reformat": "Reformat",
    "filter by expression": "Filter",
    "filter": "Filter",
    "join": "Join",
    "rollup": "Rollup",
    "sort": "Sort",
    "dedup sort": "Dedup Sort",
    "dedup": "Dedup Sort",
    "union": "Union",
    "gather": "Union",
    "concatenate": "Union",
    "replicate": "Replicate",
    "partition by expression": "Partition by Expression",
    "partition": "Partition by Expression",
}

SUPPORTED_TYPES = sorted(set(_TYPE_ALIASES.values()))


@dataclass
class Port:
    name: str
    direction: str  # "input" | "output"


@dataclass
class Aggregate:
    output: str
    function: str  # sum | count | avg | min | max
    field: str  # source field, or "*" for count(*)


@dataclass
class Component:
    name: str
    type: str  # canonical type name
    raw_type: str
    parameters: dict[str, str] = field(default_factory=dict)
    ports: list[Port] = field(default_factory=list)
    transform: str | None = None
    transform_rules: list[XfrRule] = field(default_factory=list)
    expression: str | None = None
    keys: list[str] = field(default_factory=list)
    aggregates: list[Aggregate] = field(default_factory=list)
    dml: DmlRecord | None = None
    dml_path: Path | None = None

    def param(self, name: str, default: str | None = None) -> str | None:
        return self.parameters.get(name, default)


@dataclass
class Connection:
    source_component: str
    source_port: str
    target_component: str
    target_port: str


@dataclass
class Graph:
    name: str
    components: dict[str, Component] = field(default_factory=dict)
    connections: list[Connection] = field(default_factory=list)
    source_path: Path | None = None

    # -- navigation helpers -------------------------------------------------
    def incoming(self, component_name: str) -> list[Connection]:
        return [c for c in self.connections if c.target_component == component_name]

    def outgoing(self, component_name: str) -> list[Connection]:
        return [c for c in self.connections if c.source_component == component_name]

    def upstream(self, component_name: str, port: str = "in") -> Component | None:
        """The component feeding ``port`` of ``component_name`` (or None)."""
        for conn in self.incoming(component_name):
            if conn.target_port == port:
                return self.components[conn.source_component]
        return None

    def upstream_for_port(self, component_name: str, port: str) -> Component | None:
        return self.upstream(component_name, port)

    def downstream(self, component_name: str) -> list[Component]:
        return [self.components[c.target_component] for c in self.outgoing(component_name)]

    def topological_order(self) -> list[str]:
        """Component names in dependency order (Kahn's algorithm).

        Raises ValueError on a cycle or on a connection naming an unknown
        component.
        """
        in_degree = {name: 0 for name in self.components}
        adjacency: dict[str, list[str]] = {name: [] for name in self.components}
        for conn in self.connections:
            if conn.source_component not in self.components:
                raise ValueError(
                    f"Connection names unknown component {conn.source_component!r}."
                )
            if conn.target_component not in self.components:
                raise ValueError(
                    f"Connection names unknown component {conn.target_component!r}."
                )
            adjacency[conn.source_component].append(conn.target_component)
            in_degree[conn.target_component] += 1
        ready = [n for n, d in in_degree.items() if d == 0]
        order: list[str] = []
        while ready:
            node = ready.pop(0)
            order.append(node)
            for nxt in adjacency[node]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    ready.append(nxt)
        if len(order) != len(self.components):
            missing = sorted(set(self.components) - set(order))
            raise ValueError(
                "Graph has a cycle or a disconnected component; could not "
                f"order: {missing}"
            )
        return order

    def components_of_type(self, type_name: str) -> list[Component]:
        return [c for c in self.components.values() if c.type == type_name]


def _normalise_type(raw: str) -> str:
    canonical = _TYPE_ALIASES.get(raw.strip().lower())
    if canonical is None:
        raise ValueError(
            f"Unsupported component type {raw!r}. Supported types in v1: "
            + ", ".join(SUPPORTED_TYPES)
        )
    return canonical


def _split_keys(value: str) -> list[str]:
    return [k.strip() for k in value.split(",") if k.strip()]


def _load_dml(value: str, graph_dir: Path, component_name: str) -> tuple[DmlRecord | None, Path | None]:
    value = value.strip()
    if not value:
        return None, None
    if value.lower().endswith(".dml"):
        dml_path = (graph_dir / value).resolve()
        if not dml_path.exists():
            raise FileNotFoundError(
                f"DML file {value!r} referenced by component "
                f"{component_name!r} not found at {dml_path}."
            )
        return parse_dml(dml_path.read_text(encoding="utf-8")), dml_path
    # Inline DML text.
    return parse_dml(value), None


def parse_graph(path: str | Path) -> Graph:
    """Parse a simplified Ab Initio graph XML file."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Graph file not found: {path}")
    root = ET.parse(path).getroot()
    if root.tag != "graph":
        raise ValueError(
            f"Expected root element <graph> in {path}, found <{root.tag}>."
        )
    graph = Graph(name=root.get("name") or path.stem, source_path=path)
    graph_dir = path.parent

    components_el = root.find("components")
    if components_el is None:
        raise ValueError(f"Graph {path} has no <components> element.")
    for el in components_el.findall("component"):
        name = el.get("name")
        raw_type = el.get("type")
        if not name or not raw_type:
            raise ValueError("Every <component> needs name and type attributes.")
        comp = Component(
            name=name, type=_normalise_type(raw_type), raw_type=raw_type
        )
        for param in el.findall("parameter"):
            comp.parameters[param.get("name", "")] = param.get("value", "")
        for port in el.findall("port"):
            comp.ports.append(
                Port(
                    name=port.get("name", ""),
                    direction=port.get("direction", port.get("type", "")),
                )
            )
        transform_el = el.find("transform")
        if transform_el is not None and (transform_el.text or "").strip():
            comp.transform = transform_el.text.strip()
            comp.transform_rules = parse_xfr(comp.transform)
        expr_el = el.find("expression")
        if expr_el is not None and (expr_el.text or "").strip():
            comp.expression = " ".join(expr_el.text.split())
        for key_el in el.findall("key"):
            if key_el.get("name"):
                comp.keys.append(key_el.get("name"))
        if "key" in comp.parameters and not comp.keys:
            comp.keys = _split_keys(comp.parameters["key"])
        for agg_el in el.findall("aggregate"):
            comp.aggregates.append(
                Aggregate(
                    output=agg_el.get("output", ""),
                    function=(agg_el.get("function") or "").lower(),
                    field=agg_el.get("field", ""),
                )
            )
        dml_el = el.find("dml")
        if dml_el is not None and (dml_el.text or "").strip():
            comp.dml, comp.dml_path = _load_dml(dml_el.text, graph_dir, name)
        elif "dml" in comp.parameters:
            comp.dml, comp.dml_path = _load_dml(
                comp.parameters["dml"], graph_dir, name
            )
        graph.components[name] = comp

    connections_el = root.find("connections")
    if connections_el is not None:
        for el in connections_el.findall("connection"):
            src = el.get("from", "")
            dst = el.get("to", "")
            if "." not in src or "." not in dst:
                raise ValueError(
                    "Connections must be 'Component.port' on both sides; "
                    f"got from={src!r} to={dst!r}."
                )
            src_comp, src_port = src.rsplit(".", 1)
            dst_comp, dst_port = dst.rsplit(".", 1)
            graph.connections.append(
                Connection(src_comp, src_port, dst_comp, dst_port)
            )
    return graph
