"""Tests for the stdlib-only browser UI (abinitio_migration_studio.ui).

The server is started in a thread on an ephemeral port (port 0) and
exercised with stdlib urllib / http.client only — no extra test deps.
"""

import http.client
import io
import json
import threading
import urllib.request
import uuid
import zipfile
from pathlib import Path

import pytest

from abinitio_migration_studio.ui.server import create_server

ROOT = Path(__file__).resolve().parent.parent


def _multipart(fields, files):
    """Build a multipart/form-data body.

    ``fields``: dict name -> str. ``files``: list of
    (field, filename, bytes).
    """
    boundary = "----test-boundary-" + uuid.uuid4().hex
    body = io.BytesIO()
    for name, value in fields.items():
        body.write(f"--{boundary}\r\n".encode())
        body.write(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        )
        body.write(value.encode())
        body.write(b"\r\n")
    for field, filename, data in files:
        body.write(f"--{boundary}\r\n".encode())
        body.write(
            f'Content-Disposition: form-data; name="{field}"; '
            f'filename="{filename}"\r\n'.encode()
        )
        body.write(b"Content-Type: application/octet-stream\r\n\r\n")
        body.write(data)
        body.write(b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


@pytest.fixture()
def ui_server():
    server = create_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    yield port
    server.shutdown()
    server.server_close()


def _get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as resp:
        return resp.status, resp.read()


def _post(port, path, body, content_type):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    conn.request("POST", path, body=body,
                 headers={"Content-Type": content_type,
                          "Content-Length": str(len(body))})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data


def test_get_index_returns_ui(ui_server):
    status, body = _get(ui_server, "/")
    assert status == 200
    assert b"Ab Initio" in body
    assert b"Migrate" in body


def test_api_examples_lists_three(ui_server):
    status, body = _get(ui_server, "/api/examples")
    assert status == 200
    payload = json.loads(body)
    names = [e["name"] for e in payload["examples"]]
    assert names == [
        "sample_customer_orders",
        "public_case_study_1",
        "public_dml_xfr",
    ]


def test_load_example_case_study_passes(ui_server):
    body, ctype = _multipart(
        {"example": "public_case_study_1", "env": "dev"}, []
    )
    status, raw = _post(ui_server, "/api/load-example", body, ctype)
    assert status == 200, raw
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["job"] == "public_case_study_1"
    assert "SUM(amount)" in payload["sql"]
    assert any(p["name"] == "aggregation_summary" for p in payload["patterns"])
    test = payload["test"]
    assert test["passed"] is True
    assert test["result"] == "PASS"
    assert test["expected_rows"] == 2
    assert test["actual_rows"] == 2


def test_migrate_with_uploaded_sample_files(ui_server, tmp_path):
    src = ROOT / "examples" / "sample_customer_orders"
    job = "ui-test-migrate"
    try:
        dml_files = [
            ("dml", p.name, p.read_bytes()) for p in sorted(src.glob("*.dml"))
        ]
        body, ctype = _multipart(
            {"env": "dev", "job_name": job},
            [
                ("graph", "sample.mp", (src / "sample.mp").read_bytes()),
                ("control", "sample.ctl", (src / "sample.ctl").read_bytes()),
                ("override", "sample.ovr", (src / "sample.ovr").read_bytes()),
            ] + dml_files,
        )
        status, raw = _post(ui_server, "/api/migrate", body, ctype)
        assert status == 200, raw
        payload = json.loads(raw)
        assert payload["ok"] is True
        assert payload["job"] == job
        assert "JOIN" in payload["sql"]
        assert any(p["name"] == "aggregation_summary" for p in payload["patterns"])
        # The SQL file is named after the graph's job name, not the
        # user-supplied output directory name (existing CLI behaviour).
        assert "sample_customer_orders.sql" in payload["files"]
        assert (ROOT / "generated" / job / "sample_customer_orders.sql").exists()
    finally:
        import shutil

        shutil.rmtree(ROOT / "generated" / job, ignore_errors=True)


def test_migrate_missing_control_is_rejected(ui_server):
    src = ROOT / "examples" / "sample_customer_orders"
    body, ctype = _multipart(
        {"env": "dev", "job_name": "ui-test-bad"},
        [("graph", "sample.mp", (src / "sample.mp").read_bytes())],
    )
    status, raw = _post(ui_server, "/api/migrate", body, ctype)
    assert status == 400
    assert "control" in json.loads(raw)["error"].lower()


def test_test_endpoint_passes_for_loaded_example(ui_server):
    src = ROOT / "examples" / "public_case_study_1"
    load_body, load_ctype = _multipart(
        {"example": "public_case_study_1", "env": "dev"}, []
    )
    status, _ = _post(ui_server, "/api/load-example", load_body, load_ctype)
    assert status == 200
    body, ctype = _multipart(
        {"job_name": "public_case_study_1"},
        [
            ("inputs", "customer_amounts.csv",
             (src / "input" / "customer_amounts.csv").read_bytes()),
            ("expected", "expected_output.csv",
             (src / "expected_output.csv").read_bytes()),
        ],
    )
    status, raw = _post(ui_server, "/api/test", body, ctype)
    assert status == 200, raw
    payload = json.loads(raw)
    assert payload["passed"] is True
    assert payload["expected_rows"] == 2
    assert payload["actual_rows"] == 2
    assert payload["diff"] == []


def test_download_zip_is_valid_zip(ui_server):
    load_body, load_ctype = _multipart(
        {"example": "public_case_study_1", "env": "dev"}, []
    )
    status, _ = _post(ui_server, "/api/load-example", load_body, load_ctype)
    assert status == 200
    status, body = _get(
        ui_server, "/api/download-zip?job=public_case_study_1"
    )
    assert status == 200
    zf = zipfile.ZipFile(io.BytesIO(body))
    names = zf.namelist()
    assert "public_case_study_1.sql" in names
    assert "patterns_detected.json" in names
    assert not any("/output/" in n or n.startswith("output/") for n in names)


def test_download_traversal_is_rejected(ui_server):
    conn = http.client.HTTPConnection("127.0.0.1", ui_server, timeout=30)
    conn.request(
        "GET",
        "/api/download?job=public_case_study_1&path=../README.md",
    )
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    assert resp.status == 400
    assert "escapes" in json.loads(data)["error"]


def test_sanitise_job_name():
    from abinitio_migration_studio.ui.server import sanitise_job_name

    assert sanitise_job_name("My Job! 2026") == "my_job_2026"
    assert sanitise_job_name("../../etc") == "etc"
    assert sanitise_job_name("") == "job"
    assert sanitise_job_name("  sample_customer_orders ") == "sample_customer_orders"
