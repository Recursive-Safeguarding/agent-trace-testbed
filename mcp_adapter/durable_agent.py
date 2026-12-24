"""A Mini SWE-Agent whose calls persist before they run and results after.

The capture guarantee this testbed advertises is that a command which began
having effects stays in the trajectory after an interruption. The stock agent
appends the model's call to memory before executing it but saves its
trajectory only when the whole step completes, so a kill between the two
drops the call from the record. This agent replaces the trajectory
checkpoint atomically before dispatching a step's commands and again each
time a command returns; an interrupted call therefore remains in the
checkpoint with no result, and no invented result is ever written. The
run loop's per-step and terminal saves replace the same file atomically, so
a crash inside a save cannot truncate the retained record either.
"""

from __future__ import annotations

import json
import os

# mini-swe-agent 2.4.6 prices each reply through `litellm.cost_calculator`, which LiteLLM 1.115.0 no longer loads with
# the package. Harbor has the agent ignore cost errors, so without this import a run records a cost of 0 and its cost
# limit never stops it. mini-swe-agent 2.4.7 calls `litellm.completion_cost` instead.
import litellm.cost_calculator  # noqa: F401
from minisweagent.agents.interactive import InteractiveAgent
from minisweagent.exceptions import Submitted


class DurableInteractiveAgent(InteractiveAgent):
    def _replace_checkpoint(self, *pending_observations: dict) -> None:
        """Atomically replace the trajectory checkpoint.

        `pending_observations` are observation messages for commands that
        returned but whose turn has not finished; they are appended to the
        serialized record without entering the conversation, so the running
        dialogue is never shaped by the durability writes.
        """
        self.save(self.config.output_path,
                  {"messages": [*self.messages, *pending_observations]})

    def save(self, path, *extra_dicts) -> dict:
        """Atomically replace the checkpoint the run loop saves each step, and
        every checkpoint this class takes (`_replace_checkpoint` saves through it).

        The stock agent truncates the retained file in place, so a crash
        inside that write destroys the record. This override keeps the
        serialized data, the merged `extra_dicts` and the return value of
        the stock method and moves the in-place truncation to a temporary
        file that a rename swaps in.
        """
        data = self.serialize(*extra_dicts)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(path.name + ".tmp")
            temp.write_text(json.dumps(data, indent=2))
            os.replace(temp, path)
        return data

    def _projected_observations(
        self, message: dict, outputs: list[dict], formatted: dict[int, list[dict]]
    ) -> list[dict]:
        """Observations for the calls that returned, matched one-to-one.

        Actions execute in order, so the first `len(outputs)` actions of the
        message are the completed ones. The model formatter pads missing
        outputs with a not-executed placeholder; passing it only the
        completed actions keeps an unfinished call in the checkpoint with no
        observation at all instead of an invented one.

        The pinned formatter stamps each call with the time of formatting, so
        re-formatting an already-recorded observation rewrites its timestamp,
        and a command's observation would then differ between its durable
        checkpoint and the final record. Each output is therefore
        formatted once per message: `formatted`, which the caller creates for
        this one message and shares across its checkpoints, holds the
        observation of output `index` once it exists. The formatter gets the
        first `index + 1` actions and outputs, and only its LAST message - the
        observation of output `index` - is kept. The
        cache belongs to the message: a cache that outlives its turn hands the
        next turn the previous turn's result, which Bedrock refuses.
        """
        collected: list[dict] = []
        for index in range(len(outputs)):
            if index not in formatted:
                actions = message.get("extra", {}).get("actions", [])
                projected = {**message,
                             "extra": {**message.get("extra", {}),
                                       "actions": actions[:index + 1]}}
                messages = self.model.format_observation_messages(
                    projected, list(outputs[:index + 1]), self.get_template_vars())
                formatted[index] = messages[-1:]
            collected.extend(formatted[index])
        return collected

    def _submitted_result(self, submission: dict) -> dict:
        """The result of the command that submitted.

        mini-swe-agent raises `Submitted` from inside `execute()`, after the
        command has completed with returncode 0 and its output has carried the
        submission sentinel. The exception carries the text the environment
        reported after the sentinel, so the result is that text with the
        command's exit status; the sentinel line itself was consumed by the
        environment's check and cannot be recovered from the exception.
        """
        text = submission.get("content") or ""
        return {
            "output": text,
            "returncode": 0,
            "exception_info": "",
            "extra": {"exit_status": "Submitted", "submission": text},
        }

    def execute_actions(self, message: dict) -> list[dict]:
        actions = message.get("extra", {}).get("actions", [])
        commands = [action["command"] for action in actions]
        outputs: list[dict] = []
        # One formatting cache per message: see `_projected_observations`.
        formatted: dict[int, list[dict]] = {}
        # The call is durable before any of its commands run.
        self._replace_checkpoint()
        try:
            self._ask_confirmation_or_interrupt(commands)
            for action in actions:
                outputs.append(self.env.execute(action))
                # Each result is durable as soon as its command returned.
                self._replace_checkpoint(
                    *self._projected_observations(message, outputs, formatted))
        except Submitted as e:
            # The command that submitted ran: the environment raises Submitted
            # only after a command completed with returncode 0 whose output
            # carried the submission sentinel. Record that result, so the
            # capture does not claim a nonexecution that did not happen.
            outputs.append(self._submitted_result(e.messages[0] if e.messages else {}))
            self._check_for_new_task_or_submit(e)
        finally:
            # Only the calls that returned get an observation. The upstream
            # formatter pads a missing result with an "action was not executed"
            # placeholder, which asserts a nonexecution the capture cannot
            # establish; a call without a result keeps no observation at all.
            result = self.add_messages(
                *self._projected_observations(message, outputs, formatted)
            )
            self._replace_checkpoint()
        return result
