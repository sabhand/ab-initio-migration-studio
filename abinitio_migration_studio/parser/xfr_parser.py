"""Parser for Ab Initio transform (.xfr) rules.

A transform is a list of rules of the form::

    out.field_name :: expression;

where ``expression`` refers to input fields as ``in.field_name`` (or
``in0.field`` / ``in1.field`` for a Join's two inputs) and may use
arithmetic, the functions ``string_concat``, ``upper``, ``lower``,
``trim``, ``to_date`` and casts such as ``(decimal) in.amount``, plus
``if (cond) a else b``. See ``translator.sql_translator`` for how each
construct is translated to SQL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = ["XfrRule", "parse_xfr"]

_RULE_RE = re.compile(
    r"""out\.(?P<field>[A-Za-z_][A-Za-z0-9_]*)   # out.<field>
        \s*::\s*
        (?P<expr>.+)                            # expression (rest of rule)
    """,
    re.VERBOSE | re.DOTALL,
)


@dataclass
class XfrRule:
    """One ``out.<field> :: <expression>;`` rule."""

    output_field: str
    expression: str  # raw expression text, as written in the .xfr


def parse_xfr(text: str) -> list[XfrRule]:
    """Parse transform text into a list of :class:`XfrRule`.

    Raises:
        ValueError: if a rule is not of the form ``out.<field> :: <expr>;``.
            ``out.* :: in.*;`` passthrough is not supported in v1 and is
            reported as an error with a clear message.
    """
    # Strip //-style comments, keep everything else.
    lines = []
    for line in text.splitlines():
        if "//" in line:
            line = line[: line.index("//")]
        lines.append(line)
    cleaned = "\n".join(lines)

    rules: list[XfrRule] = []
    for chunk in cleaned.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if chunk.startswith("out.*"):
            raise ValueError(
                "Passthrough rule 'out.* :: in.*;' is not supported in v1. "
                "List each output field explicitly, e.g. 'out.id :: in.id;'."
            )
        m = _RULE_RE.fullmatch(chunk)
        if not m:
            raise ValueError(
                "Cannot parse transform rule (expected "
                "'out.<field> :: <expression>;'): " + chunk[:120]
            )
        rules.append(
            XfrRule(
                output_field=m.group("field"),
                expression=" ".join(m.group("expr").split()),
            )
        )
    if not rules:
        raise ValueError("Transform text contains no rules.")
    return rules
