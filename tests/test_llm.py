"""Tests for the optional LLM explain layer (abinitio_migration_studio.llm).

No test here needs a real API key or network: the stub provider
(``AB_INITIO_LLM_PROVIDER=stub``) is the only provider exercised,
plus the unconfigured path. Real-provider HTTP is covered only by
``build_chat_payload`` (payload shape, no key in it).
"""

import hashlib
import http.client
import json
import threading
import urllib.request
from pathlib import Path

import pytest

from abinitio_migration_studio.cli import main as cli_main
from abinitio_migration_studio.ui.server import create_server
from abinitio_migration_studio.llm import explain as explain_mod
from abinitio_migration_studio.llm.provider import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_MODEL,
    ENV_PROVIDER,
    LlmConfig,
    LlmNotConfiguredError,
    build_chat_payload,
    get_client,
    load_config_from_env,
)

ROOT = Path(__file__).resolve().parent.parent
JOB_DIR = ROOT / "generated" / "sample_customer_orders"

ENV_VARS = (ENV_PROVIDER, ENV_MODEL, ENV_BASE_URL, ENV_API_KEY)


@pytest.fixture()
def no_llm_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    yield


@pytest.fixture()
def stub_env(monkeypatch):
    monkeypatch.setenv(ENV_PROVIDER, "stub")
    yield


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


def _post_json(port, path, payload):
    body = json.dumps(payload).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    conn.request(
        "POST", path, body=body,
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        },
    )
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data


def test_unconfigured_raises_with_clear_message(no_llm_env):
    with pytest.raises(LlmNotConfiguredError) as excinfo:
        load_config_from_env()
    message = str(excinfo.value)
    assert "LLM not configured" in message
    for name in ENV_VARS:
        assert name in message


def test_stub_config_needs_no_key(stub_env):
    config = load_config_from_env()
    assert config.provider == "stub"
    assert config.api_key == ""


def test_payload_never_contains_api_key():
    config = LlmConfig(
        provider="openai-compatible",
        model="test-model",
        base_url="https://example.invalid/v1",
        api_key="sk-test-secret-123",
    )
    payload = build_chat_payload(
        config, [{"role": "user", "content": "hello"}]
    )
    dumped = json.dumps(payload)
    assert "sk-test-secret-123" not in dumped
    assert "api_key" not in dumped
    assert payload["model"] == "test-model"


def test_describe_config_never_leaks_key():
    config = LlmConfig(
        provider="openai-compatible",
        model="m",
        base_url="https://example.invalid/v1",
        api_key="sk-test-secret-123",
    )
    described = config.describe()
    assert "sk-test-secret-123" not in json.dumps(described)
    assert described["api_key_set"] is True


def test_explain_unconfigured_raises(no_llm_env):
    with pytest.raises(LlmNotConfiguredError):
        explain_mod.explain_job(JOB_DIR, mode="graph")


def test_explain_cli_unconfigured_returns_2(no_llm_env, capsys):
    rc = cli_main(["explain", "--job", str(JOB_DIR)])
    assert rc == 2
    assert "LLM not configured" in capsys.readouterr().err


def test_explain_graph_stub(stub_env):
    result = explain_mod.explain_job(JOB_DIR, mode="graph")
    assert result.mode == "graph"
    assert result.job_name == "sample_customer_orders"
    assert result.provider == "stub"
    assert result.applied is False
    assert "[stub]" in result.answer
    assert "sample_customer_orders" in result.answer
    assert "unverified" in result.disclaimer.lower()
    assert result.sent["includes_input_data"] is False
    assert result.sent["includes_row_values"] is False


def test_explain_cli_stub(stub_env, capsys):
    rc = cli_main(["explain", "--job", str(JOB_DIR)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "AI-generated explanation" in out
    assert "[stub]" in out
    assert "sample_customer_orders" in out


def test_explain_graph_sends_no_input_data(stub_env):
    ctx = explain_mod.load_job_context(JOB_DIR)
    prompt = ctx.text()
    # Distinctive values from the example's input CSVs — must never
    # be sent to the LLM by default.
    for value in ("Alice Smith", "Eve Patel", "Bob Jones", "O101", "25.50"):
        assert value not in prompt
    # Structure that *should* be there.
    assert "JOIN_ORDERS" in prompt
    assert "ROLLUP_CUSTOMER" in prompt
    assert "total_amount" in prompt
    assert "join_then_aggregate" in prompt
    # No absolute paths in the summary.
    assert str(ROOT) not in prompt
    assert "/home/" not in prompt


def test_explain_suggest_labelled_and_sql_unchanged(stub_env, tmp_path):
    sql_path = JOB_DIR / "sample_customer_orders.sql"
    before = hashlib.sha256(sql_path.read_bytes()).hexdigest()
    result = explain_mod.explain_job(
        JOB_DIR,
        mode="suggest",
        expression="out.x :: is_defined(in.y) ? in.y : 0;",
        component="REFORMAT_ORDERS",
    )
    assert "SUGGESTION — NOT APPLIED" in result.answer
    assert result.applied is False
    after = hashlib.sha256(sql_path.read_bytes()).hexdigest()
    assert before == after
    assert "is_defined" in result.answer or "suggest" in result.answer.lower()


def test_explain_suggest_needs_expression(stub_env):
    with pytest.raises(ValueError, match="expression"):
        explain_mod.explain_job(JOB_DIR, mode="suggest")


def test_explain_failure_counts_only(stub_env, tmp_path):
    expected = tmp_path / "expected.csv"
    actual = tmp_path / "actual.csv"
    expected.write_text("id,amount\n1,10\n2,20\n3,30\n", encoding="utf-8")
    actual.write_text("id,amount\n1,10\n2,99\n4,40\n", encoding="utf-8")
    summary = explain_mod.summarise_failure(expected, actual)
    assert summary.expected_rows == 3
    assert summary.actual_rows == 3
    assert summary.missing_count == 2
    assert summary.extra_count == 2
    assert summary.included_rows == []
    text = summary.text()
    assert "99" not in text  # row values are not in a counts-only summary
    assert "Missing rows" in text

    result = explain_mod.explain_job(
        JOB_DIR, mode="failure", expected=expected, actual=actual
    )
    assert result.mode == "failure"
    assert result.sent["failure"]["missing_count"] == 2
    assert result.sent["failure"]["includes_row_values"] is False


def test_explain_failure_allow_data_opt_in(stub_env, tmp_path):
    expected = tmp_path / "expected.csv"
    actual = tmp_path / "actual.csv"
    expected.write_text("id,amount\n1,10\n2,20\n", encoding="utf-8")
    actual.write_text("id,amount\n1,10\n2,99\n", encoding="utf-8")
    summary = explain_mod.summarise_failure(
        expected, actual, allow_data=True
    )
    assert summary.included_rows  # opt-in: sample rows are included
    result = explain_mod.explain_job(
        JOB_DIR,
        mode="failure",
        expected=expected,
        actual=actual,
        allow_data=True,
    )
    assert result.sent["failure"]["includes_row_values"] is True


def test_explain_unknown_mode(stub_env):
    with pytest.raises(ValueError, match="Unknown explain mode"):
        explain_mod.explain_job(JOB_DIR, mode="nope")


def test_stub_client_is_deterministic():
    client = get_client(LlmConfig(provider="stub", model="stub"))
    messages = [{"role": "user", "content": "Mode: graph\nJob: demo\n"}]
    assert client.complete(messages) == client.complete(messages)


def test_ui_llm_status_unconfigured(no_llm_env, ui_server):
    status, body = _get(ui_server, "/api/llm-status")
    assert status == 200
    data = json.loads(body)
    assert data["configured"] is False
    assert "LLM not configured" in data["error"]
    assert "sk-" not in json.dumps(data)


def test_ui_explain_stub(stub_env, ui_server):
    status, body = _post_json(
        ui_server,
        "/api/explain",
        {"job": "sample_customer_orders", "mode": "graph"},
    )
    assert status == 200
    data = json.loads(body)
    assert data["ok"] is True
    assert "[stub]" in data["answer"]
    assert data["applied"] is False
    assert "unverified" in data["disclaimer"].lower()


def test_ui_explain_unconfigured(no_llm_env, ui_server):
    status, body = _post_json(
        ui_server,
        "/api/explain",
        {"job": "sample_customer_orders", "mode": "graph"},
    )
    assert status == 400
    data = json.loads(body)
    assert "LLM not configured" in data["error"]


def test_load_job_context_from_ir(tmp_path):
    ir = {
        "graph": {"name": "ir_job"},
        "components": [
            {
                "name": "IN_X",
                "type": "Input File",
                "keys": [],
                "transform_rules": [],
                "expression": None,
                "aggregates": [],
                "dml_fields": [{"name": "id", "type": "int"}],
            }
        ],
        "connections": [{"from": "IN_X.out", "to": "OUT_Y.in"}],
    }
    job_dir = tmp_path / "ir_job"
    (job_dir / "config").mkdir(parents=True)
    (job_dir / "ir_job.ir.json").write_text(
        json.dumps(ir), encoding="utf-8"
    )
    (job_dir / "ir_job.sql").write_text(
        "SELECT * FROM x;", encoding="utf-8"
    )
    (job_dir / "config" / "job.yaml").write_text(
        "job_name: ir_job\ninputs:\n- table: x\noutputs:\n- table: y\n",
        encoding="utf-8",
    )
    ctx = explain_mod.load_job_context(job_dir)
    assert ctx.source == "ir"
    assert ctx.graph_name == "ir_job"
    assert ctx.components[0]["name"] == "IN_X"
    assert "IN_X" in ctx.text()
