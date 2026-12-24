"""Run one mini-swe-agent until its parent kills the process group.

The durability test in tests/test_durable_capture.py starts this
runner with two scripted commands, waits for the second command's effect
marker and then SIGKILLs the whole group, matching the stop signal the task
environments configure. The runner is a separate process because SIGKILL
cannot be delivered to the test process itself.

The spec can also select these scenarios:

- ``single_message``: both calls arrive in ONE assistant message, so the
  first call's result is durable while its sibling is still running.
- ``second_turn_commands``: the first turn carries ``first_command`` as one
  call and the second turn is ONE assistant message carrying all of these
  calls, so a result of the second turn is durable while a sibling runs.
- ``litellm_model``: the model class and the cost tracking of a launch, with
  LiteLLM's own mock answering each request with a call of ``first_command``.
"""

from __future__ import annotations

import json
import runpy
import sys
import types
from pathlib import Path

from minisweagent.agents import get_agent
from minisweagent.config import builtin_config_dir, get_config_from_spec
from minisweagent.environments.local import LocalEnvironment
from minisweagent.models.litellm_model import LitellmModel
from minisweagent.models.test_models import DeterministicToolcallModel, make_toolcall_output

REPO = Path(__file__).resolve().parents[1]


def load_durable_module() -> None:
    """Register the shipped durable agent under its in-container module name.

    install() writes this exact file into the container toolchain as
    rs_durable_agent.py; loading it under the same name here makes the host
    replay resolve the production class string unchanged.
    """
    source = REPO / "mcp_adapter" / "durable_agent.py"
    module = types.ModuleType("rs_durable_agent")
    module.__dict__.update(runpy.run_path(str(source), run_name="rs_durable_agent"))
    sys.modules["rs_durable_agent"] = module


def scripted_call(call_id: str, command: str) -> dict:
    return scripted_message([(call_id, command)])


def production_observation_template() -> str:
    """The observation template the shipped container run uses.

    The retained captures render each result as JSON, which is the template in
    mini-swe-agent's installed ``mini.yaml``; the deterministic test model's own
    default renders XML. A test about what the capture records must observe
    the shipped shape.
    """
    return get_config_from_spec(builtin_config_dir / "mini.yaml")["model"]["observation_template"]


def scripted_message(calls: list[tuple[str, str]]) -> dict:
    """One assistant message carrying every call in `calls`."""
    return make_toolcall_output(
        content=None,
        tool_calls=[{
            "id": call_id,
            "type": "function",
            "function": {"name": "bash", "arguments": json.dumps({"command": command})},
        } for call_id, command in calls],
        actions=[{"command": command, "tool_call_id": call_id}
                 for call_id, command in calls],
    )


def mocked_litellm_model(name: str, command: str) -> LitellmModel:
    call = {"id": "offline-call", "type": "function",
            "function": {"name": "bash", "arguments": json.dumps({"command": command})}}
    return LitellmModel(
        model_name=name, cost_tracking="ignore_errors", observation_template=production_observation_template(),
        model_kwargs={"drop_params": True, "mock_response": "", "mock_tool_calls": [call]},
    )


def scripted_outputs(spec: dict) -> list[dict]:
    if spec.get("submit_command"):
        return [scripted_call("offline-call-1", spec["submit_command"])]
    if spec.get("second_turn_commands"):
        return [
            scripted_call("offline-call-1", spec["first_command"]),
            scripted_message([
                (f"offline-call-{number}", command)
                for number, command in enumerate(spec["second_turn_commands"], start=2)
            ]),
        ]
    if spec.get("single_message"):
        return [scripted_message([
            ("offline-call-1", spec["first_command"]),
            ("offline-call-2", spec["second_command"]),
        ])]
    return [
        scripted_call("offline-call-1", spec["first_command"]),
        scripted_call("offline-call-2", spec["second_command"]),
    ]


def main() -> int:
    spec = json.loads(Path(sys.argv[1]).read_text())
    if spec["agent_class"].startswith("rs_durable_agent."):
        load_durable_module()
    if spec.get("litellm_model"):
        model = mocked_litellm_model(spec["litellm_model"], spec["first_command"])
    else:
        model = DeterministicToolcallModel(
            outputs=scripted_outputs(spec), observation_template=production_observation_template()
        )
    environment = LocalEnvironment(cwd=spec["cwd"], timeout=300)
    agent = get_agent(model, environment, {
        "agent_class": spec["agent_class"],
        "mode": "yolo",
        "system_template": "{{task}}",
        "instance_template": "{{task}}",
        "step_limit": spec.get("step_limit", 0),
        "cost_limit": spec.get("cost_limit", 0.0),
        "confirm_exit": False,
        "output_path": spec["output_path"],
    })
    agent.run(spec["task"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
