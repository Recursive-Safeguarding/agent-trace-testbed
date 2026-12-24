"""Check the failed-launch control against the registered task variants."""

import json
from pathlib import Path
from uuid import uuid4

from harbor.models.task.task import Task
import pytest
import yaml

from mcp_adapter.capture_plan import read_registered_rows
from mcp_adapter.task_agents import task_agent
from tests.test_failed_launch_retrieval import (
    test_failed_launch_keeps_its_loud_record_and_refuses_invented_retrieval as run_control,
)


ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "runtimes" / "trace_testbed" / "task"
COMPOSE = Path("environment/docker-compose.yaml")
MALFORMATION = b"not-a-compose-file: [\n"


def live_row_for_registered_task(row_id):
    selection = read_registered_rows(ROOT / "campaigns/capture/plan.json", row_id=row_id)
    row = dict(selection.rows[0])
    row["run_id"] = "mcp-" + uuid4().hex
    row["model"], row["effort"] = {
        "mini-swe-agent": ("bedrock/converse/global.openai.gpt-6.2-sol", "medium"),
        "claude-code": ("bedrock/global.anthropic.claude-opus-5-5", "high"),
    }[row["agent"]]
    return row, selection.document["settings"]


def configure_control(monkeypatch, tmp_path, settings):
    evidence = tmp_path / "evidence"
    for key, value in {
        "TRACE_TESTBED_FAILED_LAUNCH_CONTROL": "1",
        "TRACE_TESTBED_EVIDENCE_DIR": str(evidence),
        "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS": str(settings["fresh_retrieval_deadline_seconds"]),
        "RS_MCP_TASKS_PARENT": str(TASKS),
        "RS_MCP_COST_LIMIT_USD": str(settings["cost_limit_usd"]),
        "AWS_REGION": settings["region"],
        "AWS_DEFAULT_REGION": settings["region"],
        **settings["offline_switches"],
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)
    return evidence


def task_files(path):
    return {item.relative_to(path): item.read_bytes()
            for item in path.rglob("*") if item.is_file()}


@pytest.mark.parametrize("row_id", ["C027", "C028"])
def test_failed_launch_prepares_the_registered_task(row_id, tmp_path, monkeypatch):
    row, settings = live_row_for_registered_task(row_id)
    evidence = configure_control(monkeypatch, tmp_path, settings)
    with pytest.raises(FileNotFoundError, match="launch_error.json"):
        run_control(row)

    prepared = evidence / "catalogue" / row["task_id"]
    agent = task_agent(Task(prepared).config)
    assert agent.name == row["agent"]
    assert agent.names_route(row["model"])
    expected = task_files(TASKS / row["task_id"])
    expected[COMPOSE] += MALFORMATION
    assert task_files(prepared) == expected
    with pytest.raises(yaml.parser.ParserError):
        yaml.safe_load((prepared / COMPOSE).read_bytes())

    response = json.loads((evidence / "launch_task.response.json").read_text())
    message = " ".join(part.get("text", "") for part in response["content"])
    assert response["isError"] is True
    assert "Required Bedrock authentication variable AWS_BEARER_TOKEN_BEDROCK is unset" in message
    assert not (evidence / "produced-runs" / row["run_id"]).exists()


def test_failed_launch_control_rejects_an_unrelated_error(tmp_path, monkeypatch):
    row, settings = live_row_for_registered_task("C028")
    configure_control(monkeypatch, tmp_path, settings)
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "synthetic-control-token")
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path / 'no-docker.sock'}")
    with pytest.raises(AssertionError, match="malformed Compose"):
        run_control(row)
