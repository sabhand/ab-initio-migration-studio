"""Parser for Ab Initio DML (record layout) files.

A DML file describes the layout of a flat file, e.g.::

    record
      string(",") customer_id;
      string(",") name;
      decimal(",") amount;
      string("\\n") status;
    end

Each field is ``<type>(<arg>) <name>;`` where ``<arg>`` is either a field
delimiter (a quoted string such as ``","`` or ``"\\n"``) or type parameters
such as a length (``string(50)``) or precision/scale (``decimal(10,2)``).
Fields may also be written without parentheses: ``string customer_id;``.
A date field may carry a format mask *and* a delimiter, as in real
Ab Initio DML: ``date("DD-MM-YY")(",") join_date;``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["DmlField", "DmlRecord", "parse_dml", "dml_type_to_sqlite"]

# Ab Initio type name -> normalised type name.
_TYPE_ALIASES = {
    "string": "string",
    "decimal": "decimal",
    "int": "int",
    "integer": "int",
    "long": "int",
    "date": "date",
    "datetime": "datetime",
    "real": "decimal",
    "double": "decimal",
}

_FIELD_RE = re.compile(
    r"""(?P<type>[A-Za-z_][A-Za-z0-9_]*)      # type name
        \s*(?:\((?P<args>[^)]*)\))?           # optional (args)
        \s*(?:\((?P<args2>[^)]*)\))?          # optional second (args):
                                              # e.g. date("DD-MM-YY")(",")
        \s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)   # field name
        \s*;""",
    re.VERBOSE,
)

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def _unescape(text: str) -> str:
    """Unescape a DML quoted literal (handles \\n, \\t, \\r, \\", \\\\)."""
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            out.append(_ESCAPES.get(text[i + 1], text[i + 1]))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


@dataclass
class DmlField:
    """One field of a DML record."""

    name: str
    type: str  # normalised: string | decimal | int | date | datetime
    delimiter: str | None = None  # delimiter *after* this field, if given
    type_params: str | None = None  # e.g. "50" or "10,2" when args are not a delimiter
    raw_type: str = ""  # type name exactly as written in the DML


@dataclass
class DmlRecord:
    """A parsed DML record layout."""

    fields: list[DmlField] = field(default_factory=list)

    @property
    def column_names(self) -> list[str]:
        return [f.name for f in self.fields]

    def field(self, name: str) -> DmlField | None:
        for f in self.fields:
            if f.name == name:
                return f
        return None


def parse_dml(text: str) -> DmlRecord:
    """Parse DML text into a :class:`DmlRecord`.

    Raises:
        ValueError: if the text has no ``record`` block or contains a field
            line that cannot be parsed.
    """
    # Strip //-style comments and normalise curly quotes (some published
    # DML listings use “ ” instead of straight quotes).
    lines = []
    for line in text.splitlines():
        if "//" in line:
            line = line[: line.index("//")]
        lines.append(line)
    cleaned = "\n".join(lines).replace("\u201c", '"').replace("\u201d", '"')

    match = re.search(r"\brecord\b(.*)\bend\b", cleaned, re.DOTALL | re.IGNORECASE)
    if not match:
        raise ValueError(
            "DML text must contain a 'record ... end' block; got: "
            + cleaned.strip()[:120]
        )
    body = match.group(1)

    fields: list[DmlField] = []
    for m in _FIELD_RE.finditer(body):
        raw_type = m.group("type")
        norm = _TYPE_ALIASES.get(raw_type.lower())
        if norm is None:
            raise ValueError(
                f"Unsupported DML type {raw_type!r} for field "
                f"{m.group('name')!r}. Supported types: "
                + ", ".join(sorted(_TYPE_ALIASES))
            )
        args = (m.group("args") or "").strip()
        args2 = (m.group("args2") or "").strip()
        delimiter: str | None = None
        type_params: str | None = None
        if args2:
            # Two groups: the first is a format mask / type parameter
            # (e.g. date("DD-MM-YY")), the second is the delimiter.
            if args.startswith('"') and args.endswith('"'):
                type_params = args[1:-1]
            elif args:
                type_params = args
            if args2.startswith('"') and args2.endswith('"'):
                delimiter = _unescape(args2[1:-1])
        elif args:
            if args.startswith('"') and args.endswith('"'):
                delimiter = _unescape(args[1:-1])
            else:
                type_params = args
        fields.append(
            DmlField(
                name=m.group("name"),
                type=norm,
                delimiter=delimiter,
                type_params=type_params,
                raw_type=raw_type,
            )
        )
    if not fields:
        raise ValueError("DML record block contains no fields.")
    # Anything left over that is not whitespace/semicolons is a parse error.
    leftover = _FIELD_RE.sub("", body)
    leftover = re.sub(r"[\s;]+", "", leftover)
    if leftover:
        raise ValueError(f"Could not parse DML fragment: {leftover[:120]!r}")
    return DmlRecord(fields=fields)


def dml_type_to_sqlite(dml_type: str) -> str:
    """Map a normalised DML type to a SQLite column type."""
    return {
        "string": "TEXT",
        "decimal": "NUMERIC",
        "int": "INTEGER",
        "date": "TEXT",
        "datetime": "TEXT",
    }[dml_type]
