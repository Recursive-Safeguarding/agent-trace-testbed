"""What the writers of a capture archive's records define, as checks on the parsed records.

The census (mcp_adapter/capture_census.py) finds the leaves that name a fact
of the row; it cannot close a record's structure, because an unknown key that holds no such fact is invisible to a
search for facts. Where a writer defines the structure, the check here uses the writer's own definition:

* `Closed`: a record whose writer serialises it through a pydantic model is re-serialised with that model and the
  writer's own dump options, and the result must equal the record as the json module parsed it. A key that the model
  does not define, a value that it coerces and a representation that it does not produce are findings.
* `Chain`: the sequence rule of a writer's events (a Claude Code event's parentUuid names an event of the same file).
* `Frames`: the recorder's MCP transcript (mcp_adapter/recording.py): every frame is the SDK's JSON-RPC message in the
  recorder's envelope, every request has exactly one response (or none, where the client's own later cancellation names
  it), what the client sent matches what it logged before the send, a tools/call response is the SDK's CallToolResult,
  and the list_tasks response is the registered catalogue.
* `References`: a Claude Code session's request references resolve in its own file.
* `SameMessages`, `NoticeSteps` and `UsageModels`: the records that repeat what Claude Code's session holds agree with it:
  the console's assistant messages, the trajectory's `<synthetic>` steps and the
  result's model usage. What the session holds is read once, in `capture_identity.facts_for`.
* `KeySets`: an agent configuration's `env` and `kwargs` hold the keys that the testbed's agent configuration sets and no
  other.

Each check returns one line per finding: the record (and the line of a JSONL record), then what differs. No check
holds a field list of its own.

checked deepdiff for the comparison (it names the path of each difference, and ignores the order of a list only where
the writer builds the list from a set); pydantic's TypeAdapter for the re-serialisation; jsonschema, which is a
hand-written schema per record where the writer's model is already the schema.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import json
from typing import Any

from deepdiff import DeepDiff
from pydantic import TypeAdapter, ValidationError


def _place(record: str, prefix: tuple) -> str:
    return f"{record} line {prefix[0] + 1}" if prefix else record


def _follow(document: Any, mount: tuple):
    for step in mount:
        if not isinstance(document, dict) or step not in document:
            return None, False
        document = document[step]
    return document, True


@dataclass(frozen=True)
class Closed:
    """A record that its writer serialises through a model. `mount` is where the model's document sits inside
    each parsed document of the record (a JSONL line's `message`); `options` are the keyword arguments that the writer
    passes to the model's dump (exclude_defaults, exclude_none, by_alias, exclude); `unordered` names the keys whose
    list the writer builds from a set, so that its order differs between two processes."""

    model: Any
    writer: str
    options: dict = field(default_factory=dict)
    mount: tuple = ()
    unordered: tuple = ()

    def label(self) -> str:
        return getattr(self.model, "__name__", None) or "message"

    def findings(self, record: str, documents: list, facts: dict) -> list[str]:
        adapter = TypeAdapter(self.model)
        found = []
        for prefix, document in documents:
            subject, present = _follow(document, self.mount)
            if not present:
                continue
            place = _place(record, prefix)
            try:
                rewritten = json.loads(adapter.dump_json(adapter.validate_python(subject), **self.options))
            except (ValidationError, ValueError) as error:
                first = error.errors()[0] if isinstance(error, ValidationError) and error.errors() else None
                detail = f"{'.'.join(str(step) for step in first['loc'])}: {first['msg']}" if first else str(error)[:160]
                found.append(f"{place}: is not a {self.label()} that its writer's model accepts ({self.writer}): {detail}")
                continue
            names = self.unordered
            diff = DeepDiff(subject, rewritten, ignore_order=bool(names),
                            ignore_order_func=(lambda level: any(f"['{name}']" in level.path() for name in names)) if names else None)
            if diff:
                lines = diff.pretty().splitlines()[:3]
                found.append(f"{place}: is not what its writer's model writes ({self.writer}): "
                             + "; ".join(line[:160] for line in lines))
        return found


@dataclass(frozen=True)
class Chain:
    """The sequence rule of a writer's events: an event's `link` names the `key` of an event of the same file.

    The first event that carries a link is the root, whose link may be null. Claude Code writes `uuid` and
    `parentUuid` on the events that belong to the conversation and neither on its bookkeeping events."""

    writer: str
    key: str = "uuid"
    link: str = "parentUuid"

    def findings(self, record: str, documents: list, facts: dict) -> list[str]:
        known: dict = {}
        found, root = [], True
        for prefix, document in documents:
            # Every raw event counts before any reader drops a repeated
            # uuid. A repeat with the same content is allowed; the same uuid with other content is a finding.
            if isinstance(document, dict) and isinstance(document.get(self.key), str):
                first = known.setdefault(document[self.key], (prefix, document))
                if first[1] != document:
                    found.append(f"{_place(record, prefix)}: {self.key} {document[self.key]!r} repeats the event at "
                                 f"{_place(record, first[0])} with other content ({self.writer})")
        for prefix, document in documents:
            if not isinstance(document, dict) or self.link not in document:
                continue
            value = document[self.link]
            if root and value is None:
                root = False
                continue
            root = False
            if not isinstance(value, str) or value not in known:
                found.append(f"{_place(record, prefix)}: {self.link} {value!r} names no {self.key} of this file "
                             f"({self.writer})")
        return found


@dataclass(frozen=True)
class References:
    """A retained reference resolves: each assistant event's `requestRef` and each api-request event's `base` names an
    api-request event of the same file. Every genuine Claude Code session at hand
    keeps the rule: 216 requestRef and 82 base values in 29 session files (the repository's samples, the 1 Nov cohort, the
    retained captures and a diagnostic run's Claude Code controls), each of which names an api-request of its own file."""

    writer: str

    # checked Harbor's ClaudeCode converter (it reads neither field) and Chain above (it closes parentUuid, a field of another
    # writer rule); doesn't fit because no library reads Claude Code's request references.
    def findings(self, record: str, documents: list, facts: dict) -> list[str]:
        requests = {document.get("id") for _, document in documents
                    if isinstance(document, dict) and document.get("type") == "api-request"}
        found = []
        for prefix, document in documents:
            if not isinstance(document, dict):
                continue
            for key, kind in (("requestRef", "assistant"), ("base", "api-request")):
                if document.get("type") == kind and key in document:
                    value = document[key]
                    if not isinstance(value, str) or value not in requests:
                        found.append(f"{_place(record, prefix)}: {key} {value!r} names no api-request of this file ({self.writer})")
        return found


ENVELOPE = {"observed_at", "trial", "direction", "message"}
DIRECTIONS = {"client_to_server", "client_to_server_sent", "client_to_server_error", "server_to_client"}


@dataclass(frozen=True)
class Frames:
    """The recorder's MCP transcript. `results` maps a tool's name to the model of its structuredContent and the
    writer's dump options for it."""

    writer: str
    results: dict = field(default_factory=dict)

    def findings(self, record: str, documents: list, facts: dict) -> list[str]:
        from mcp.types import CallToolResult, JSONRPCMessage

        found = []
        frames = [(prefix, document) for prefix, document in documents]
        wire = dict(by_alias=True, exclude_none=True)
        for prefix, frame in frames:
            place = _place(record, prefix)
            if not isinstance(frame, dict):
                found.append(f"{place}: is not a frame ({self.writer})")
                continue
            allowed = ENVELOPE | ({"error_type"} if frame.get("direction") == "client_to_server_error" else set())
            if set(frame) != allowed or frame.get("direction") not in DIRECTIONS:
                extra = sorted(set(frame) - allowed)
                missing = sorted(allowed - set(frame))
                found.append(f"{place}: is not the recorder's frame ({self.writer}): "
                             f"{'unknown key ' + repr(extra) if extra else 'missing key ' + repr(missing) if missing else 'unknown direction'}")
        valid = [(prefix, frame) for prefix, frame in frames
                 if isinstance(frame, dict) and isinstance(frame.get("message"), dict)
                 and "transport_error_type" not in frame["message"]]
        found.extend(Closed(JSONRPCMessage, self.writer, wire, mount=("message",)).findings(record, valid, facts))
        for prefix, frame in frames:
            message = frame.get("message") if isinstance(frame, dict) else None
            if isinstance(message, dict) and "transport_error_type" in message and set(message) != {"transport_error_type"}:
                found.append(f"{_place(record, prefix)}: is not the recorder's transport error record ({self.writer})")
        found.extend(self._exchanges(record, valid, facts, wire, CallToolResult))
        return found

    def _exchanges(self, record, frames, facts, wire, call_tool_result) -> list[str]:
        found = []
        before = Counter(json.dumps(frame["message"], sort_keys=True)
                         for _, frame in frames if frame.get("direction") == "client_to_server")
        after = Counter(json.dumps(frame["message"], sort_keys=True)
                        for _, frame in frames if frame.get("direction") in {"client_to_server_sent", "client_to_server_error"})
        if before != after:
            found.append(f"{record}: what the client sent differs from what it logged before sending "
                         f"({sum((before - after).values())} logged only before, {sum((after - before).values())} only after) "
                         f"({self.writer})")
        requests: dict = {}
        responses: dict = {}
        cancelled: dict = {}
        for prefix, frame in frames:
            message = frame["message"]
            if frame.get("direction") == "client_to_server_sent" and message.get("method") == "notifications/cancelled":
                params = message.get("params") if isinstance(message.get("params"), dict) else {}
                cancelled.setdefault((frame.get("trial"), params.get("requestId")), []).append(prefix)
            key = (frame.get("trial"), message.get("id"))
            if "id" not in message:
                continue
            if frame.get("direction") == "client_to_server_sent" and "method" in message:
                requests.setdefault(key, []).append((prefix, message))
            elif frame.get("direction") == "server_to_client" and ("result" in message or "error" in message):
                responses.setdefault(key, []).append((prefix, message))
        for key, sent in requests.items():
            got = responses.get(key, [])
            # MCP SDK 2.3.0: the client sends notifications/cancelled, naming the request, when its caller abandons it
            # (mcp/shared/jsonrpc_dispatcher.py:848-856), and a request that the peer cancelled is never answered (:85-89), unless
            # its answer was already on its way. So a request that a later cancellation of the client names has one response or
            # none; every other request has exactly one.
            named = len(sent) == 1 and any(position > sent[0][0] for position in cancelled.get(key, []))
            if len(sent) != 1 or len(got) not in ({0, 1} if named else {1}):
                found.append(f"{record}: request {key[1]!r} of trial {key[0]!r} has {len(got)} responses and was sent "
                             f"{len(sent)} times, not once each ({self.writer})")
        for key, got in responses.items():
            if key not in requests:
                found.append(f"{_place(record, got[0][0])}: a response to request {key[1]!r} of trial {key[0]!r} that "
                             f"no frame sent ({self.writer})")
        for key, sent in requests.items():
            if len(sent) != 1 or len(responses.get(key, [])) != 1:
                continue
            (request_prefix, request), (prefix, response) = sent[0], responses[key][0]
            if request.get("method") != "tools/call" or "result" not in response:
                continue
            tool = (request.get("params") or {}).get("name")
            where = _place(record, prefix)
            document = [(prefix, {"message": response})]
            found.extend(Closed(call_tool_result, self.writer, wire, mount=("message", "result")).findings(record, document, facts))
            structured = (response["result"] or {}).get("structuredContent")
            if tool == "list_tasks" and structured != facts.get("catalogue"):
                found.append(f"{where}: the list_tasks response's structuredContent is not the registered catalogue ({self.writer})")
            model = self.results.get(tool)
            if model is not None and isinstance(structured, dict):
                found.extend(Closed(model[0], self.writer, model[1], mount=("message", "result", "structuredContent"))
                             .findings(record, document, facts))
        return found


# --- The records that repeat Claude Code's session ---------------------------------------------------------------------

def assistant_messages(documents: list, subagent=lambda event: False) -> list:
    """(message id, model) of each main-chain assistant message of a Claude Code record, in the order of its first event.
    `subagent(event)` says whether an event is a subagent's: Claude Code marks one `isSidechain` in a session record and
    gives it a `parent_tool_use_id` in its stream-json console, and a subagent's own transcript is a file of its own
    (harbor/agents/installed/claude_code.py:1335), so a subagent's message is no message of the main chain on either side."""
    seen: dict = {}
    for _, event in documents:
        if isinstance(event, dict) and event.get("type") == "assistant" and not subagent(event):
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            seen.setdefault(message.get("id"), message.get("model"))
    return [[identifier, model] for identifier, model in seen.items()]


@dataclass(frozen=True)
class SameMessages:
    """The console holds the same main-chain assistant messages as the session: the same message ids, in the same order. The
    model of each is compared too, because a `<synthetic>` message must be in both records or in neither,
    and Harbor writes each step's model_name from its message's model (claude_code.py:1494).
    `facts["assistant_messages"]` is the session's list. A partial run (a cancelled launch) may end its two records at
    different events, so it is left to the kinds in `kinds`."""

    writer: str
    kinds: tuple = ()

    # checked Harbor's ClaudeCode.convert_trajectory (it reads the session record and never the console) and DeepDiff (it would
    # compare the two lists once they are built); doesn't fit because no library reads the console's assistant events beside the
    # session's, and the ordered list of (id, model) pairs is the whole rule.
    def findings(self, record: str, documents: list, facts: dict) -> list[str]:
        expected = facts.get("assistant_messages")
        if expected is None or facts.get("archive_kind") not in self.kinds:
            return []
        actual = assistant_messages(documents, subagent=lambda event: event.get("parent_tool_use_id") is not None)
        if actual == expected:
            return []
        show = lambda messages: ", ".join(f"{str(identifier)[:8]}:{model}" for identifier, model in messages) or "none"
        return [f"{record}: the console's assistant messages ({show(actual)}) are not the session's ({show(expected)}): "
                f"the same message ids in the same order, each with the same model ({self.writer})"]


@dataclass(frozen=True)
class NoticeSteps:
    """The agent steps of an ATIF trace whose model is `<synthetic>` are those that Harbor's converter writes for the messages
    that Claude Code wrote itself: as many as Harbor's conversion of the session holds (`facts["notices"]`). `mount` is where the
    trace sits."""

    writer: str
    mount: tuple = ()
    kinds: tuple = ()

    # checked Harbor 0.25.0 ClaudeCode.convert_trajectory (claude_code.py:809; a step's model at :1494): USED; `facts["notices"]` is
    # the count of `<synthetic>` steps in Harbor's own conversion of the session (capture_identity._session_facts), the count that
    # this check takes in each retained trace.
    def findings(self, record: str, documents: list, facts: dict) -> list[str]:
        if facts.get("agent") != "claude-code" or facts.get("archive_kind") not in self.kinds:
            return []
        found = []
        for prefix, document in documents:
            trace, present = _follow(document, self.mount)
            steps = trace.get("steps") if present and isinstance(trace, dict) else None
            count = sum(1 for step in steps if isinstance(step, dict) and step.get("model_name") == "<synthetic>") \
                if isinstance(steps, list) else 0
            if count != facts["notices"]:
                found.append(f"{_place(record, prefix)}: holds {count} agent steps whose model is <synthetic>, and the session holds "
                             f"{facts['notices']} messages that Claude Code wrote itself ({self.writer})")
        return found


@dataclass(frozen=True)
class UsageModels:
    """The result's `agent_result.model_usage` is keyed by the model of each step that Harbor sums (harbor/utils/
    trajectory_utils.py compute_model_usage): the models of the run's assistant messages, `<synthetic>` among them where
    Claude Code wrote a message itself. A run that made a model call has a key; an empty map or no map is a finding."""

    writer: str
    kinds: tuple = ()

    # checked Harbor 0.25.0 harbor.utils.trajectory_utils.compute_model_usage (:16-48) and load_model_usage_from_trajectory (:51), the
    # writer's own function (trial.py:1171): USED; `facts["usage_models"]` is compute_model_usage of Harbor's own conversion of the
    # session (capture_identity._session_facts).
    def findings(self, record: str, documents: list, facts: dict) -> list[str]:
        expected = facts.get("usage_models")
        if expected is None or facts.get("archive_kind") not in self.kinds:
            return []
        found = []
        for prefix, document in documents:
            result = document.get("agent_result") if isinstance(document, dict) else None
            usage = result.get("model_usage") if isinstance(result, dict) else None
            keys = set(usage) if isinstance(usage, dict) else set()
            if keys != set(expected):
                found.append(f"{_place(record, prefix)}: agent_result.model_usage names {sorted(keys)}, and the models of the run's "
                             f"steps are {sorted(expected)} ({self.writer})")
        return found


@dataclass(frozen=True)
class KeySets:
    """An agent configuration's `env` and `kwargs` hold the keys that the testbed's agent configuration sets: all of the
    required ones and no key beyond the optional ones. `mount` is where the agent block sits in each parsed document;
    an index counts as a step."""

    writer: str
    mount: tuple = ()

    # checked pydantic (`extra="forbid"` on AgentConfig) and jsonschema (`additionalProperties: false`); doesn't fit because `env`
    # and `kwargs` are dict[str, Any] in Harbor's AgentConfig, and a schema of their keys would be a second hand-kept list: the
    # key sets come from the testbed's own builders (`agent.build`) instead.
    def findings(self, record: str, documents: list, facts: dict) -> list[str]:
        found = []
        for prefix, document in documents:
            agent = document
            for step in self.mount:
                try:
                    agent = agent[step]
                except (KeyError, IndexError, TypeError):
                    agent = None
                    break
            if not isinstance(agent, dict):
                continue   # a missing agent block is a finding of the census
            for field in ("env", "kwargs"):
                block = agent.get(field)
                keys = set(block) if isinstance(block, dict) else set()
                needed = set(facts[f"agent_{field}_keys"])
                allowed = needed | set(facts[f"agent_{field}_optional"])
                if keys - allowed:
                    found.append(f"{_place(record, prefix)}: agent.{field} holds the keys {sorted(keys - allowed)}, which the testbed's "
                                 f"agent configuration does not set ({self.writer})")
                if needed - keys:
                    found.append(f"{_place(record, prefix)}: agent.{field} lacks the keys {sorted(needed - keys)}, which the testbed's "
                                 f"agent configuration sets ({self.writer})")
                for key, expected in facts.get("agent_effort_fields", {}).get(field, {}).items():
                    if key in keys and block[key] != expected:
                        found.append(f"{_place(record, prefix)}: agent.{field}.{key} differs from the plan's effort")
        return found
