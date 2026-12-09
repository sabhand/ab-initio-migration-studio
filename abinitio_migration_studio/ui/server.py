"""Stdlib-only local web UI for Ab Initio Migration Studio.

Run with ``python -m abinitio_migration_studio.ui`` (default
http://127.0.0.1:8000) or ``python -m abinitio_migration_studio.cli ui``.

Design notes:

* Only the Python standard library + PyYAML (already required by the
  CLI) are used — no Streamlit, Flask, FastAPI or npm.
* The server binds to 127.0.0.1 by default: it is a local tool, never
  exposed on the network unless the user explicitly passes ``--host``.
* All migration/test work reuses the existing pipeline in-process
  (``cli.main`` for migrate, ``validator.test_harness`` for test) — no
  logic is duplicated here.
* Uploaded content is treated as data only: it is parsed as a graph /
  CSV, never executed. Uploads are capped at 5 MB per file / 20 MB
  total, job names are sanitised, and downloads are confined to
  ``generated/<job>/`` (``..`` traversal is rejected).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import tempfile
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

__all__ = [
    "ROOT",
    "EXAMPLES",
    "create_server",
    "main",
    "parse_multipart",
    "sanitise_job_name",
]

ROOT = Path(__file__).resolve().parents[2]
GENERATED_DIR = ROOT / "generated"
INDEX_HTML = Path(__file__).resolve().parent / "index.html"

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
ENVS = ("dev", "test", "prod")

EXAMPLES = [
    {
        "name": "sample_customer_orders",
        "title": "Customer orders — Join + Reformat + Filter + Rollup",
        "description": (
            "Synthetic example: join orders to customers, compute "
            "total_amount = qty * price, filter out non-positive totals, "
            "roll up per customer. 5 output rows."
        ),
        "source": "Synthetic — invented for this repo.",
    },
    {
        "name": "public_case_study_1",
        "title": "Case Study 1 — Sort + Rollup",
        "description": (
            "Sort customer amounts by cust_id and roll up the total per "
            "customer. 2 output rows: 215657 -> 8000, 462310 -> 9000."
        ),
        "source": "Public Scribd training deck, 'Ab Initio Basics', Case Study 1.",
    },
    {
        "name": "public_dml_xfr",
        "title": "DML / XFR — Reformat + Filter",
        "description": (
            "Reformat employees (id + 1000000, full name via string_concat) "
            "and filter to salary_per_day > 900. 3 output rows."
        ),
        "source": "Public Scribd deck, 'Ab Initio DML and XFR Overview'.",
    },
]

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".sql": "text/plain; charset=utf-8",
    ".py": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".yaml": "text/plain; charset=utf-8",
    ".yml": "text/plain; charset=utf-8",
    ".json": "application/json",
    ".csv": "text/csv; charset=utf-8",
    ".ctl": "text/plain; charset=utf-8",
    ".ovr": "text/plain; charset=utf-8",
    ".mp": "text/plain; charset=utf-8",
    ".dml": "text/plain; charset=utf-8",
}


def sanitise_job_name(raw: str | None) -> str:
    """Turn user input into a safe directory name: [a-z0-9_-] only."""
    name = (raw or "").strip().lower()
    name = re.sub(r"[^a-z0-9_-]+", "_", name).strip("_-")
    return name[:64] or "job"


# ---------------------------------------------------------------------------
# Multipart parsing (stdlib only; ``cgi`` was removed in Python 3.13)
# ---------------------------------------------------------------------------


def parse_multipart(body: bytes, content_type: str):
    """Parse a multipart/form-data body.

    Returns ``(fields, files)`` where ``fields`` maps a field name to its
    text value and ``files`` maps a field name to a list of
    ``(filename, bytes)`` tuples (a field may repeat, e.g. ``inputs``).
    Raises ``ValueError`` on a malformed body.
    """
    match = re.search(r"boundary=([^;]+)", content_type or "")
    if not match:
        raise ValueError("multipart body without a boundary")
    boundary = match.group(1).strip().strip('"').encode("ascii")
    delimiter = b"--" + boundary
    fields: dict[str, str] = {}
    files: dict[str, list[tuple[str, bytes]]] = {}
    for segment in body.split(delimiter)[1:]:
        if segment.startswith(b"--"):
            break  # closing delimiter
        if segment.startswith(b"\r\n"):
            segment = segment[2:]
        header_end = segment.find(b"\r\n\r\n")
        if header_end < 0:
            continue
        headers = segment[:header_end].decode("utf-8", "replace")
        content = segment[header_end + 4:]
        if content.endswith(b"\r\n"):
            content = content[:-2]
        disp = re.search(
            r'Content-Disposition:\s*form-data;\s*name="([^"]+)"'
            r'(?:;\s*filename="([^"]*)")?',
            headers,
            re.IGNORECASE,
        )
        if not disp:
            continue
        name, filename = disp.group(1), disp.group(2)
        if filename:
            files.setdefault(name, []).append((filename, content))
        else:
            fields[name] = content.decode("utf-8", "replace")
    return fields, files


# ---------------------------------------------------------------------------
# Pipeline reuse (migrate + test, in-process)
# ---------------------------------------------------------------------------


def _generated_files(job_dir: Path) -> list[str]:
    """Relative paths of generated files, excluding test output files."""
    if not job_dir.exists():
        return []
    out = []
    for path in sorted(job_dir.rglob("*")):
        if path.is_file() and "output" not in path.relative_to(job_dir).parts:
            out.append(str(path.relative_to(job_dir)))
    return out


def _read_patterns(job_dir: Path) -> list[dict]:
    payload_path = job_dir / "patterns_detected.json"
    if not payload_path.exists():
        return []
    try:
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    return [
        p for p in payload.get("patterns", []) if p.get("detected")
    ]


def _read_sql(job_dir: Path) -> str:
    sql_files = sorted(job_dir.glob("*.sql"))
    if not sql_files:
        return ""
    return sql_files[0].read_text(encoding="utf-8")


def migrate_from_bytes(
    graph_bytes: bytes,
    control_bytes: bytes,
    override_bytes: bytes | None,
    env: str,
    job_name: str,
    dml_files: list[tuple[str, bytes]] | None = None,
) -> dict:
    """Run the existing migrate pipeline on uploaded bytes.

    ``dml_files`` are (filename, bytes) pairs for any ``.dml`` files the
    graph references — the parser looks for them next to the graph, so
    they must be supplied alongside it (built-in examples ship theirs).

    Returns a dict with ``job``, ``files``, ``sql`` and ``patterns``.
    Raises ``ValueError`` / ``FileNotFoundError`` with a clear message
    on bad input.
    """
    from ..cli import main as cli_main

    job_name = sanitise_job_name(job_name)
    out_dir = GENERATED_DIR / job_name
    with tempfile.TemporaryDirectory(prefix="abinitio-ui-") as tmp:
        tmp_path = Path(tmp)
        graph_path = tmp_path / "sample.mp"
        control_path = tmp_path / "sample.ctl"
        graph_path.write_bytes(graph_bytes)
        control_path.write_bytes(control_bytes)
        for filename, data in dml_files or []:
            (tmp_path / Path(filename).name).write_bytes(data)
        args = [
            "migrate",
            "--graph", str(graph_path),
            "--control", str(control_path),
            "--env", env,
            "--out", str(out_dir),
        ]
        if override_bytes is not None:
            override_path = tmp_path / "sample.ovr"
            override_path.write_bytes(override_bytes)
            args += ["--override", str(override_path)]
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            rc = cli_main(args)
        if rc != 0:
            raise ValueError(
                "Migration failed. " + buf.getvalue().strip().splitlines()[-1]
                if buf.getvalue().strip()
                else "Migration failed for an unknown reason."
            )
    return {
        "job": job_name,
        "files": _generated_files(out_dir),
        "sql": _read_sql(out_dir),
        "patterns": _read_patterns(out_dir),
    }


def test_job(
    job_name: str,
    input_files: list[tuple[str, bytes]],
    expected_bytes: bytes,
) -> dict:
    """Run the existing test harness for a generated job.

    ``input_files`` are (filename, bytes) CSVs; the expected output is
    a CSV. Returns PASS/FAIL, row counts and the first differing rows.
    """
    from ..validator.test_harness import compare_csvs, run_harness

    job_name = sanitise_job_name(job_name)
    job_dir = GENERATED_DIR / job_name
    if not (job_dir / "config" / "job.yaml").exists():
        raise FileNotFoundError(
            f"No generated job {job_name!r} found — migrate it first."
        )
    with tempfile.TemporaryDirectory(prefix="abinitio-ui-test-") as tmp:
        tmp_path = Path(tmp)
        input_dir = tmp_path / "input"
        input_dir.mkdir()
        for filename, data in input_files:
            safe = Path(filename).name
            (input_dir / safe).write_bytes(data)
        expected_path = tmp_path / "expected_output.csv"
        expected_path.write_bytes(expected_bytes)
        actual_path = tmp_path / "actual.csv"
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            rc = run_harness(
                job_dir, input_dir, expected_path, actual_path, env="dev"
            )
        result = compare_csvs(expected_path, actual_path)
        diff = []
        for i, row in enumerate(result.missing[:20]):
            diff.append({"row": i + 1, "kind": "missing", "values": list(row)})
        for i, row in enumerate(result.extra[:20]):
            diff.append({"row": i + 1, "kind": "extra", "values": list(row)})
        return {
            "job": job_name,
            "passed": bool(result.passed),
            "result": "PASS" if result.passed else "FAIL",
            "expected_rows": result.expected_rows,
            "actual_rows": result.actual_rows,
            "columns": result.columns,
            "message": result.message,
            "diff": diff,
            "log": buf.getvalue(),
            "exit_code": rc,
        }


def llm_status() -> dict:
    """Report whether the optional LLM explain layer is configured.

    Never includes the API key — only whether one is set.
    """
    from ..llm.provider import LlmNotConfiguredError, load_config_from_env

    try:
        config = load_config_from_env()
    except LlmNotConfiguredError as exc:
        return {"configured": False, "error": str(exc)}
    except ValueError as exc:
        return {"configured": False, "error": str(exc)}
    return {"configured": True, **config.describe()}


def explain_job_ui(
    job_name: str,
    mode: str = "graph",
    question: str | None = None,
    expression: str | None = None,
    component: str | None = None,
    allow_data: bool = False,
) -> dict:
    """Explain a generated job via the LLM layer (explicit click only).

    Called only from the Explain tab's button — nothing is sent to an
    LLM automatically. Returns the answer plus its provenance.
    """
    from ..llm.explain import explain_job

    job_name = sanitise_job_name(job_name)
    job_dir = GENERATED_DIR / job_name
    if not (job_dir / "config" / "job.yaml").exists():
        raise FileNotFoundError(
            f"No generated job {job_name!r} found — migrate it first."
        )
    result = explain_job(
        job_dir,
        mode=mode,
        question=question,
        expression=expression,
        component=component,
        allow_data=allow_data,
    )
    return {
        "job": job_name,
        "mode": result.mode,
        "provider": result.provider,
        "model": result.model,
        "answer": result.answer,
        "disclaimer": result.disclaimer,
        "sent": result.sent,
        "applied": False,
    }


def load_example(name: str, env: str = "dev") -> dict:
    """Migrate + test one built-in example; returns migrate + test results."""
    if name not in {e["name"] for e in EXAMPLES}:
        raise ValueError(f"Unknown example: {name!r}")
    src = ROOT / "examples" / name
    result = migrate_from_bytes(
        (src / "sample.mp").read_bytes(),
        (src / "sample.ctl").read_bytes(),
        (src / "sample.ovr").read_bytes(),
        env,
        name,
        dml_files=[
            (p.name, p.read_bytes()) for p in sorted(src.glob("*.dml"))
        ],
    )
    input_files = [
        (p.name, p.read_bytes()) for p in sorted((src / "input").glob("*.csv"))
    ]
    test_result = test_job(name, input_files, (src / "expected_output.csv").read_bytes())
    result["test"] = test_result
    return result


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep the console readable
        sys.stderr.write(f"[ui] {self.address_string()} {fmt % args}\n")

    # -- helpers ------------------------------------------------------------
    def _send_json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_bytes(self, status: int, data: bytes, content_type: str,
                    filename: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{filename}"'
            )
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_TOTAL_BYTES:
            raise ValueError(
                f"Upload too large ({length} bytes); limit is {MAX_TOTAL_BYTES}."
            )
        return self.rfile.read(length) if length else b""

    def _parse_form(self):
        body = self._read_body()
        fields, files = parse_multipart(body, self.headers.get("Content-Type", ""))
        for uploads in files.values():
            for _name, data in uploads:
                if len(data) > MAX_FILE_BYTES:
                    raise ValueError(
                        f"A file exceeds the 5 MB limit ({len(data)} bytes)."
                    )
        return fields, files

    def _job_dir(self, job_name: str) -> Path:
        job = sanitise_job_name(job_name)
        if not job or job in (".", ".."):
            raise ValueError("Invalid job name.")
        return GENERATED_DIR / job

    # -- GET ----------------------------------------------------------------
    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                self._send_bytes(
                    200, INDEX_HTML.read_bytes(), "text/html; charset=utf-8"
                )
            elif parsed.path == "/api/examples":
                self._send_json(200, {"examples": EXAMPLES})
            elif parsed.path == "/api/llm-status":
                self._send_json(200, llm_status())
            elif parsed.path == "/api/download":
                self._handle_download(parse_qs(parsed.query))
            elif parsed.path == "/api/download-zip":
                self._handle_download_zip(parse_qs(parsed.query))
            else:
                self._send_json(404, {"error": f"Not found: {parsed.path}"})
        except (ValueError, FileNotFoundError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001 — report, don't crash the server
            self._send_json(500, {"error": f"Server error: {exc}"})

    def _handle_download(self, query: dict) -> None:
        job = (query.get("job") or [""])[0]
        rel = (query.get("path") or [""])[0]
        if not job or not rel:
            raise ValueError("Provide ?job=<name>&path=<relative path>.")
        job_dir = self._job_dir(job)
        target = (job_dir / rel).resolve()
        if not target.is_relative_to(job_dir.resolve()):
            raise ValueError("Path escapes the job directory — rejected.")
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {rel}")
        self._send_bytes(
            200,
            target.read_bytes(),
            _CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream"),
            filename=target.name,
        )

    def _handle_download_zip(self, query: dict) -> None:
        job = (query.get("job") or [""])[0]
        if not job:
            raise ValueError("Provide ?job=<name>.")
        job_dir = self._job_dir(job)
        if not job_dir.is_dir():
            raise FileNotFoundError(f"No generated job {job!r} found.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(job_dir.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(job_dir)
                if "output" in rel.parts:
                    continue  # test output files are not part of the deliverable
                zf.write(path, rel.as_posix())
        self._send_bytes(
            200, buf.getvalue(), "application/zip",
            filename=f"{sanitise_job_name(job)}.zip",
        )

    # -- POST ---------------------------------------------------------------
    def do_POST(self):
        try:
            parsed = urlparse(self.path)
            if parsed.path == "/api/migrate":
                self._handle_migrate()
            elif parsed.path == "/api/test":
                self._handle_test()
            elif parsed.path == "/api/load-example":
                self._handle_load_example()
            elif parsed.path == "/api/explain":
                self._handle_explain()
            else:
                self._send_json(404, {"error": f"Not found: {parsed.path}"})
        except (ValueError, FileNotFoundError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001 — report, don't crash the server
            self._send_json(500, {"error": f"Server error: {exc}"})

    def _handle_migrate(self) -> None:
        fields, files = self._parse_form()
        graph = files.get("graph")
        control = files.get("control")
        if not graph:
            raise ValueError("Upload a graph file (.mp) in the 'graph' field.")
        if not control:
            raise ValueError("Upload a control file (.ctl) in the 'control' field.")
        env = fields.get("env", "dev")
        if env not in ENVS:
            raise ValueError(f"env must be one of {', '.join(ENVS)}.")
        override = files.get("override")
        result = migrate_from_bytes(
            graph[0][1],
            control[0][1],
            override[0][1] if override else None,
            env,
            fields.get("job_name") or "job",
            dml_files=files.get("dml") or [],
        )
        self._send_json(200, {"ok": True, **result})

    def _handle_test(self) -> None:
        fields, files = self._parse_form()
        job = fields.get("job_name") or fields.get("job") or "job"
        expected = files.get("expected")
        if not expected:
            raise ValueError("Upload the expected output CSV in the 'expected' field.")
        inputs = files.get("inputs") or files.get("input") or []
        if not inputs:
            raise ValueError("Upload at least one input CSV in the 'inputs' field.")
        result = test_job(job, inputs, expected[0][1])
        self._send_json(200, {"ok": True, **result})

    def _handle_explain(self) -> None:
        from ..llm.provider import LlmNotConfiguredError

        body = self._read_body()
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except ValueError as exc:
            raise ValueError(f"Explain request must be JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError("Explain request must be a JSON object.")
        mode = payload.get("mode") or "graph"
        if mode not in ("graph", "failure", "suggest"):
            raise ValueError(f"Unknown explain mode {mode!r}.")
        if mode == "failure":
            raise ValueError(
                "Failure explanations are available from the CLI "
                "(`explain --mode failure --expected ... --actual ...`); "
                "the UI Explain tab covers graph and suggest modes."
            )
        try:
            result = explain_job_ui(
                payload.get("job") or payload.get("job_name") or "job",
                mode=mode,
                question=payload.get("question") or None,
                expression=payload.get("expression") or None,
                component=payload.get("component") or None,
                allow_data=bool(payload.get("allow_data")),
            )
        except LlmNotConfiguredError as exc:
            raise ValueError(str(exc)) from exc
        self._send_json(200, {"ok": True, **result})

    def _handle_load_example(self) -> None:
        fields, _files = self._parse_form()
        name = fields.get("example") or fields.get("name") or ""
        env = fields.get("env", "dev")
        if env not in ENVS:
            raise ValueError(f"env must be one of {', '.join(ENVS)}.")
        result = load_example(name, env)
        self._send_json(200, {"ok": True, **result})


def create_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    """Build (but do not start) the UI server."""
    return ThreadingHTTPServer((host, port), Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="abinitio-migration-studio-ui",
        description=(
            "Serve the Ab Initio Migration Studio browser UI "
            "(local only, http://127.0.0.1:8000 by default)."
        ),
    )
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind address (default 127.0.0.1; local only).")
    parser.add_argument("--port", type=int, default=8000,
                        help="Port (default 8000; use 0 for an ephemeral port).")
    args = parser.parse_args(argv)
    server = create_server(args.host, args.port)
    actual_port = server.server_address[1]
    print(f"Ab Initio Migration Studio UI: http://{args.host}:{actual_port}")
    print("Local only — press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
