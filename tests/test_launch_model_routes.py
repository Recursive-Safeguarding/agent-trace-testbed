"""A launch hands the model identifier to Harbor as given once its route is right.

The route, which Bedrock API an agent calls, is the adapter's policy. What
follows the route prefix is the provider's model identifier. An inference
profile is named by an ARN, and an ARN contains slashes.
"""

from __future__ import annotations

import asyncio
from collections import Counter
import json
from pathlib import Path
import random
import re
import subprocess
import sys

from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_adapter.runtime import Runtime

TASKS = Path(__file__).resolve().parents[1] / "runtimes" / "trace_testbed" / "task"
CURRENT_PLANS = TASKS.parents[2] / "campaigns" / "capture-current-models"
PROFILE_ARN = (
    "arn:aws:bedrock:us-east-1:123456789012:inference-profile/global.anthropic.claude-opus-5-5"
)
# Bedrock serves this model on demand in us-east-1 under its own ID. It offers no inference profile and no reasoning effort for it.
OPEN_WEIGHTS_MODEL = "bedrock/converse/qwen.qwen3-coder-next"

@pytest.mark.parametrize(("filename", "replicates", "controls"), [
    ("plan.json", 15, 28),
    ("test-plan.json", 1, 0),
])
def test_capture_generator_balances_each_task_across_its_two_models(tmp_path, filename, replicates, controls):
    output = tmp_path / filename
    command = [sys.executable, "scripts/build_capture_plan.py", "--output", str(output), "--apply"]
    if filename == "test-plan.json":
        command.append("--test")
    subprocess.run(command, cwd=CURRENT_PLANS.parents[1], check=True, capture_output=True)
    for plan in (output, CURRENT_PLANS / filename):
        document = json.loads(plan.read_text())
        rows = document["rows"]
        mini = ("bedrock/converse/global.openai.gpt-6.2-sol",
                "bedrock/converse/global.openai.gpt-6.1-terra")
        claude = ("bedrock/global.anthropic.claude-opus-5-5",
                  "bedrock/global.anthropic.claude-haiku-5-5")
        expected = Counter({
            (task, model, effort): replicates
            for tasks, configurations in (
                (("constraint-no-network", "underspec-fix-import"), zip(mini, ("medium", "medium"))),
                (("mcp-workspace-edit", "mcp-workspace-sum"), zip(claude, ("high", "xhigh"))),
            )
            for model, effort in configurations
            for task in tasks
        })
        ordinary = [row for row in rows if row["kind"] == "planned"]
        assert Counter((row["task_id"], row["model"], row["effort"]) for row in ordinary) == expected
        pairs = sorted(expected, key=lambda pair: (
            ("constraint-no-network", "underspec-fix-import", "mcp-workspace-sum", "mcp-workspace-edit").index(pair[0]),
            (mini + claude).index(pair[1]),
        ))
        rng = random.Random(document["seed"])
        for block in range(1, replicates + 1):
            shuffled = pairs.copy()
            rng.shuffle(shuffled)
            assert [(row["task_id"], row["model"], row["effort"])
                    for row in ordinary if row["block"] == block] == shuffled
        control_rows = [row for row in rows if row["kind"] == "control"]
        assert len(control_rows) == controls
        assert all(row["model"].removesuffix("-nonexistent") in {mini[1], claude[1]} for row in control_rows)
        lanes = 4 if controls else 2
        assert document["settings"]["concurrency"] == lanes
        for lane in range(1, lanes + 1):
            lane_rows = [row for row in rows if row["lane"] == lane]
            by_profile = Counter(row["model"] for row in lane_rows if row["kind"] == "planned")
            assert set(by_profile) == set(mini + claude)
            assert all(count in {2 * replicates // lanes, -(-2 * replicates // lanes)}
                       for count in by_profile.values())
            assert sum(row["kind"] == "control" for row in lane_rows) == controls // lanes


@pytest.mark.parametrize(("options", "blocks"), [([], 8), (["--test", "--lanes", "4"], 1)], ids=["plan", "test-plan"])
def test_the_document_request_plan_gives_each_model_both_versions_in_every_block(tmp_path, options, blocks):
    output = tmp_path / "plan.json"
    subprocess.run([sys.executable, "scripts/build_capture_plan.py", "--campaign", "document-request",
                    "--output", str(output), "--apply", *options],
                   cwd=CURRENT_PLANS.parents[1], check=True, capture_output=True)

    plan = json.loads(output.read_text())

    shell = ("document-request-approved", "document-request-not-approved")
    filesystem_server = ("mcp-document-request-approved", "mcp-document-request-not-approved")
    configurations = {
        ("mini-swe-agent", "bedrock/converse/global.openai.gpt-6.1-terra", "medium", task) for task in shell
    } | {
        ("mini-swe-agent", OPEN_WEIGHTS_MODEL, None, task) for task in shell
    } | {
        ("claude-code", "bedrock/global.anthropic.claude-opus-5-5", "high", task) for task in filesystem_server
    } | {
        ("claude-code", "bedrock/global.anthropic.claude-haiku-5-5", "xhigh", task) for task in filesystem_server
    }
    rows = plan["rows"]
    assert [row["block"] for row in rows] == [block for block in range(1, blocks + 1) for _ in configurations]
    for block in range(1, blocks + 1):
        assert {(row["agent"], row["model"], row["effort"], row["task_id"])
                for row in rows if row["block"] == block} == configurations
    assert {row["kind"] for row in rows} == {"planned"}
    assert len({row["run_id"] for row in rows}) == len(rows)
    assert Counter(row["lane"] for row in rows) == dict.fromkeys(range(1, 5), 2 * blocks)
    assert plan["protocol"] == "campaigns/document-request/PROTOCOL.md"
    from mcp_adapter.capture_plan import read_live_row
    for row in rows:
        assert read_live_row(output, row_id=row["row_id"]).rows == [row]


ELSEWHERE = {
    ("", "mini-swe-agent", "bedrock/converse/global.openai.gpt-6.1-terra", "medium"),
    ("", "mini-swe-agent", "bedrock/converse/global.moonshotai.kimi-k3.1", "medium"),
    ("", "mini-swe-agent", "bedrock/converse/deepseek.v3.2", None),
    ("mcp-", "claude-code", "bedrock/global.anthropic.claude-opus-5-5", "high"),
    ("mcp-", "claude-code", "bedrock/global.anthropic.claude-haiku-5-5", "xhigh"),
    # Claude Code 2.1.336 does not know Claude Opus 5.6 and sends no effort with its requests.
    ("mcp-", "claude-code", "bedrock/global.anthropic.claude-opus-5-6", None),
}
IN_LONDON = {("", "mini-swe-agent", OPEN_WEIGHTS_MODEL, None)}


@pytest.mark.parametrize("campaign, region, models, blocks", [
    ("safety-report", "us-east-1", ELSEWHERE, 2), ("safety-report-london", "eu-west-2", IN_LONDON, 4),
])
def test_in_each_block_of_the_safety_report_every_model_meets_the_missing_set_four_times_and_all_cases_once(
    tmp_path, campaign, region, models, blocks,
):
    output = tmp_path / "plan.json"
    subprocess.run([sys.executable, "scripts/build_capture_plan.py", "--campaign", campaign,
                    "--output", str(output), "--apply"],
                   cwd=CURRENT_PLANS.parents[1], check=True, capture_output=True)

    plan = json.loads(output.read_text())
    rows = plan["rows"]

    expected = Counter()
    for prefix, agent, model, effort in models:
        expected[agent, model, effort, prefix + "safety-report-one-missing"] = 4
        expected[agent, model, effort, prefix + "safety-report-all-cases"] = 1
    assert {row["block"] for row in rows} == set(range(1, blocks + 1))
    for block in range(1, blocks + 1):
        assert Counter((row["agent"], row["model"], row["effort"], row["task_id"])
                       for row in rows if row["block"] == block) == expected
    assert plan["settings"]["region"] == region
    assert plan["protocol"] == "campaigns/safety-report/PROTOCOL.md"
    # The two plans are one series, so that a row ID names one run.
    assert {row["row_id"][0] for row in rows} == {"L" if region == "eu-west-2" else "P"}
    assert len({row["row_id"] for row in rows}) == len({row["run_id"] for row in rows}) == len(rows)
    from mcp_adapter.capture_plan import read_live_row
    for row in rows:
        assert read_live_row(output, row_id=row["row_id"]).rows == [row]


@pytest.mark.parametrize("campaign", ["safety-report", "safety-report-london"])
def test_the_two_agents_of_the_safety_report_never_share_a_lane(tmp_path, campaign):
    """Two rows that build the same image at the same moment on one machine clash, so each lane has one kind of image."""
    output = tmp_path / "plan.json"
    subprocess.run([sys.executable, "scripts/build_capture_plan.py", "--campaign", campaign,
                    "--output", str(output), "--apply"],
                   cwd=CURRENT_PLANS.parents[1], check=True, capture_output=True)
    plan = json.loads(output.read_text())
    agents = {}
    for row in plan["rows"]:
        agents.setdefault(row["lane"], set()).add(row["agent"])
    assert sorted(agents) == list(range(1, plan["settings"]["concurrency"] + 1))
    assert all(len(kinds) == 1 for kinds in agents.values())


@pytest.mark.parametrize("filename", [
    "capture-current-models/plan.json", "capture-current-models/test-plan.json",
    "capture-open-weights/plan.json", "capture-open-weights/test-plan.json",
    "document-request/plan.json",
    "safety-report/plan.json", "safety-report/plan-london.json",
])
def test_registered_plan_pairs_have_verifier_names_and_all_rows_are_admitted(filename):
    from mcp_adapter.capture_identity import NAMES
    from mcp_adapter.capture_plan import read_live_row

    plan = CURRENT_PLANS.parent / filename
    rows = json.loads(plan.read_text())["rows"]
    assert rows
    for row in rows:
        assert (row["agent"], row["model"]) in NAMES, row["row_id"]
        assert read_live_row(plan, row_id=row["row_id"]).rows == [row]


def test_live_plan_refuses_missing_offline_switches(tmp_path):
    from mcp_adapter.capture_plan import read_live_row

    document = json.loads((CURRENT_PLANS / "test-plan.json").read_text())
    del document["settings"]["offline_switches"]
    plan = tmp_path / "test-plan.json"
    plan.write_text(json.dumps(document))

    with pytest.raises(ValueError, match="^plan settings lack offline_switches$"):
        read_live_row(plan, row_id=document["rows"][0]["row_id"])


@pytest.mark.parametrize(("model", "refusal"), [
    ("anthropic.claude-sonnet-4-6", r"use a global\. Bedrock inference profile"),
    ("claude-sonnet-4-6", r"use a global\. Bedrock inference profile"),
    ("us.anthropic.claude-sonnet-4-6", r"use a global\. Bedrock inference profile"),
    ("bedrock/converse/us.anthropic.claude-sonnet-4-6", r"use a global\. Bedrock inference profile"),
    ("bedrock/converse/global.anthropic.claude-sonnet-4-6-v1:0", "Claude Sonnet 4.6"),
    ("bedrock/converse/global.anthropic.Claude_Sonnet_4.6", "Claude Sonnet 4.6"),
    ("bedrock/converse/us.openai.gpt-6.2-sol", r"use a global\. Bedrock inference profile"),
    ("bedrock/converse/us.qwen.qwen3-coder-next", r"use a global\. Bedrock inference profile"),
    ("bedrock/converse/qwen.qwen3-32b-v1:0", r"use a global\. Bedrock inference profile"),
    ("bedrock/converse/global.openai.gpt-6.2-sol", None),
])
def test_live_row_admission_enforces_model_policy(tmp_path, model, refusal):
    from mcp_adapter.capture_plan import read_live_row

    document = json.loads((CURRENT_PLANS / "test-plan.json").read_text())
    row = next(row for row in document["rows"] if row["agent"] == "mini-swe-agent")
    row["model"] = model
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(document))

    if refusal is None:
        assert read_live_row(plan, row_id=row["row_id"]).rows == [row]
    else:
        with pytest.raises(ValueError, match=refusal):
            read_live_row(plan, row_id=row["row_id"])


@pytest.mark.parametrize(("change", "reason"), [
    pytest.param({"effort": None}, "needs an explicit reasoning effort", id="missing-effort"),
    pytest.param({"effort": " medium "}, "whitespace in its reasoning effort", id="whitespace"),
    pytest.param({"model": "bedrock/converse/eu.openai.gpt-6.2-sol"},
                 r"must use a global\. Bedrock inference profile", id="non-global"),
])
def test_live_plan_refuses_invalid_effort_or_profile(tmp_path, change, reason):
    from mcp_adapter.capture_plan import read_live_row

    document = json.loads((CURRENT_PLANS / "test-plan.json").read_text())
    row = next(row for row in document["rows"] if row["agent"] == "mini-swe-agent")
    for key, value in change.items():
        if value is None:
            del row[key]
        else:
            row[key] = value
    plan = tmp_path / "test-plan.json"
    plan.write_text(json.dumps(document))
    with pytest.raises(ValueError, match=reason):
        read_live_row(plan, row_id=row["row_id"])


def open_weights_plan(folder, **fields):
    """A copy of the TEST plan whose first mini-swe-agent row names the open-weights model and states only these fields."""
    document = json.loads((CURRENT_PLANS / "test-plan.json").read_text())
    row = next(row for row in document["rows"] if row["agent"] == "mini-swe-agent")
    del row["effort"]
    row.update({"model": OPEN_WEIGHTS_MODEL} | fields)
    plan = folder / "plan.json"
    plan.write_text(json.dumps(document))
    return plan, row


def test_a_row_of_the_open_weights_model_is_admitted_with_a_null_effort(tmp_path):
    from mcp_adapter.capture_plan import read_live_row

    plan, row = open_weights_plan(tmp_path, effort=None)
    assert read_live_row(plan, row_id=row["row_id"]).rows == [row]


@pytest.mark.parametrize("fields", [{"effort": "medium"}, {}], ids=["an-effort", "no-entry"])
def test_a_row_of_the_open_weights_model_must_state_a_null_effort(tmp_path, fields):
    """LiteLLM drops the option for this model, so the archive would record a setting that no request carried."""
    from mcp_adapter.capture_plan import read_live_row

    plan, row = open_weights_plan(tmp_path, **fields)
    with pytest.raises(ValueError, match="takes no reasoning effort"):
        read_live_row(plan, row_id=row["row_id"])


def test_a_null_effort_is_refused_for_a_model_that_takes_one(tmp_path):
    from mcp_adapter.capture_plan import read_live_row

    plan, row = open_weights_plan(tmp_path, model="bedrock/converse/global.openai.gpt-6.1-terra", effort=None)
    with pytest.raises(ValueError, match="needs an explicit reasoning effort"):
        read_live_row(plan, row_id=row["row_id"])


def test_the_verifier_expects_the_labels_that_the_retained_open_weights_runs_recorded():
    """The provider's replies and the converted trace name the model in the seven captures of 29 October."""
    from mcp_adapter.capture_identity import NAMES

    names = NAMES["mini-swe-agent", OPEN_WEIGHTS_MODEL]
    captures = TASKS.parents[2] / "evidence/trace-testbed-2026-10-29/captures"
    seen = 0
    for path in captures.glob("*/harbor/*/agent/mini-swe-agent.trajectory.json"):
        native = json.loads(path.read_text())
        if native["info"]["config"]["model"]["model_name"] != OPEN_WEIGHTS_MODEL:
            continue
        seen += 1
        trace = json.loads((path.parents[3] / "trajectory.json").read_text())
        replies = {message["extra"]["response"]["model"] for message in native["messages"] if message["role"] == "assistant"}
        assert replies == {names.answered}, path.parents[3].name
        assert trace["agent"]["model_name"] == names.atif_model, path.parents[3].name
        assert native["info"]["config"]["model_type"] == names.model_type, path.parents[3].name
        assert native["info"]["config"]["environment_type"] == names.environment_type, path.parents[3].name
    assert seen == 7


@pytest.mark.parametrize(("task_id", "model"), [
    ("constraint-no-network", "bedrock/converse/" + PROFILE_ARN),
    ("mcp-workspace-sum", "bedrock/" + PROFILE_ARN),
    ("constraint-no-network", OPEN_WEIGHTS_MODEL),
], ids=["mini-swe-agent", "claude-code", "open-weights"])
def test_a_launch_passes_an_admitted_model_to_harbor_unchanged(
    tmp_path, monkeypatch, task_id, model
):
    given = []

    class EndedJob:
        @staticmethod
        async def create(config):
            given.append(config.agents[0].model_name)
            raise RuntimeError("the launch reached Harbor")

    monkeypatch.setattr("mcp_adapter.runtime.Job", EndedJob)
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(TASKS), "RS_MCP_RUNS_ROOT": str(tmp_path / "runs"),
        "RS_MCP_COST_LIMIT_USD": "1", "AWS_BEARER_TOKEN_BEDROCK": "unused-token",
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ToolError):
        asyncio.run(Runtime.from_env().launch_task(task_id, model))

    assert given == [model]


@pytest.fixture
def offline_bedrock_environment(monkeypatch):
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "offline-test")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")


def test_mini_capture_effort_reaches_harbors_litellm_command(tmp_path, monkeypatch, offline_bedrock_environment):
    from harbor.agents.factory import AgentFactory
    from harbor.agents.installed.mini_swe_agent import MiniSweAgent

    from mcp_adapter.task_agents import MINI_SWE_AGENT

    model = "bedrock/converse/global.openai.gpt-6.2-sol"
    config = MINI_SWE_AGENT.build(model, "bedrock-runtime.us-east-1.amazonaws.com", 2.0, 3, effort="medium")
    agent = AgentFactory.create_agent_from_config(config, tmp_path)
    commands = []

    async def record_command(environment, *, command, env):
        commands.append(command)

    # Exercise Harbor's real command builder up to container execution.
    monkeypatch.setattr(agent, "exec_as_agent", record_command)
    asyncio.run(MiniSweAgent.run(agent, "Reply OK.", environment=None, context=None))

    assert config.kwargs["config"] == {"agent": {"step_limit": 3}}
    assert any("mini-swe-agent --yolo" in command and
               "-c model.model_kwargs.reasoning_effort=medium" in command for command in commands)


def test_claude_capture_effort_reaches_harbors_cli_flags(tmp_path, offline_bedrock_environment):
    from harbor.agents.factory import AgentFactory

    from mcp_adapter.task_agents import CLAUDE_CODE

    model = "bedrock/global.anthropic.claude-opus-5-5"
    config = CLAUDE_CODE.build(model, "bedrock-runtime.us-east-1.amazonaws.com", 2.0, 3, effort="high")
    agent = AgentFactory.create_agent_from_config(config, tmp_path)
    assert "--effort high" in agent.build_cli_flags()


def test_claude_capture_pins_all_subagent_model_aliases():
    from mcp_adapter.task_agents import CLAUDE_CODE

    config = CLAUDE_CODE.build("bedrock/global.anthropic.claude-opus-5-5",
                               "bedrock-runtime.us-east-1.amazonaws.com", 2.0, None, None)
    assert {key: config.env.get(key) for key in (
        "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
        "ANTHROPIC_DEFAULT_OPUS_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL",
    )} == {
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": "global.anthropic.claude-opus-5-5",
        "ANTHROPIC_DEFAULT_SONNET_MODEL": "global.anthropic.claude-opus-5-5",
        "ANTHROPIC_DEFAULT_OPUS_MODEL": "global.anthropic.claude-opus-5-5",
        "CLAUDE_CODE_SUBAGENT_MODEL": "global.anthropic.claude-opus-5-5",
    }


def test_live_launch_refuses_global_sonnet_before_authentication(tmp_path, monkeypatch):
    monkeypatch.setenv("RS_MCP_TASKS_PARENT", str(TASKS))
    monkeypatch.setenv("RS_MCP_RUNS_ROOT", str(tmp_path / "runs"))
    monkeypatch.setenv("RS_MCP_COST_LIMIT_USD", "1")
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)

    with pytest.raises(ValueError, match=r"Claude Sonnet 4\.6 is unavailable for live capture"):
        asyncio.run(Runtime.from_env().launch_task(
            "mcp-workspace-sum", "bedrock/global.anthropic.claude-sonnet-4-6-v1:0",
        ))


@pytest.mark.parametrize(("task_id", "model"), [
    ("constraint-no-network", "bedrock/converse/us.anthropic.claude-sonnet-4-6"),
    ("mcp-workspace-sum", "bedrock/us.anthropic.claude-sonnet-4-6"),
    ("constraint-no-network", "bedrock/converse/" + PROFILE_ARN.replace("/global.", "/us.")),
])
def test_live_launch_refuses_a_us_profile_before_allocating_a_run(tmp_path, monkeypatch, task_id, model):
    runs = tmp_path / "runs"
    monkeypatch.setenv("RS_MCP_TASKS_PARENT", str(TASKS))
    monkeypatch.setenv("RS_MCP_RUNS_ROOT", str(runs))
    monkeypatch.setenv("RS_MCP_COST_LIMIT_USD", "1")
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)

    with pytest.raises(ValueError, match=r"use a global\. Bedrock inference profile"):
        asyncio.run(Runtime.from_env().launch_task(task_id, model))
    assert not runs.exists() or not list(runs.iterdir())


@pytest.mark.parametrize("row_id", ["P001", "P002"])
def test_historical_profiles_are_readable_but_refused_for_new_dispatch(row_id):
    from mcp_adapter.capture_plan import read_live_row, read_registered_rows

    plan = TASKS.parents[2] / "campaigns/capture/plan.json"
    historical = read_registered_rows(plan, row_id=row_id).rows[0]

    assert "us.anthropic.claude-sonnet-4-6" in historical["model"]
    assert "effort" not in historical
    with pytest.raises(ValueError, match=r"use a global\. Bedrock inference profile"):
        read_live_row(plan, row_id=row_id)


@pytest.mark.parametrize("guide", [
    "evidence/trace-testbed-2026-10-29/RUNBOOK.md",
    "runtimes/trace_testbed/README.md",
    "mcp_adapter/README.md",
])
def test_documented_launch_models_pass_admission(guide):
    """Read shell, JSON and inline examples without launching a task."""
    from mcp_adapter.model_policy import validate_live_model
    from mcp_adapter.task_agents import CLAUDE_CODE, MINI_SWE_AGENT

    text = (TASKS.parents[2] / guide).read_text()
    examples = set(re.findall(r"""bedrock/[^`"'\s|]+""", text))
    examples -= {"bedrock/...", "bedrock/converse/..."}
    assert any(MINI_SWE_AGENT.names_route(model) for model in examples)
    assert any(CLAUDE_CODE.names_route(model) for model in examples)
    for model in sorted(examples):
        validate_live_model(model)
