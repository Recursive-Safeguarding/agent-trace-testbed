"""What a completed capture archive says about its commit, task, agent and model: the row's facts, the census vocabulary and the
readers of the writers' records.

Every identity-bearing field is classified by the census using the declared tables
(mcp_adapter/capture_census.py holds the engine; it knows no field). This module holds:

* the row's identity facts and their representations (`facts_for`): the commit, the task id and its checksum,
  the agent's name and version, the model in each form that a writer gives it, the run id, the trial name and
  the session ids;
* the census vocabulary (`vocabulary_for`): every representation of the row's own facts, every task id of the
  registered catalogue, every agent name of Harbor 0.25.0's registry, every model representation of the table
  and the route prefixes that the table's writers add;
* the entry points that apply the lists to an archive (`census_findings`, `completed_archive_mismatch`).

The closed file list (FILES), the CHECKED entries and the IGNORED entries are data in mcp_adapter/capture_tables.py.

The comparisons read each record as the json module parses it from the archive's bytes. Harbor's models validate
the records elsewhere and supply no compared value, with one exception: what the trajectory and the result must say about
a Claude Code session's `<synthetic>` steps, its trajectory's model and its model usage comes from Harbor's own conversion of
the session (`_session_facts`), the functions that write those records.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import tempfile
import warnings

from harbor.agents.agent_auth_resolution import parse_model_name
from harbor.agents.installed.claude_code import ClaudeCode
from harbor.environments.docker.docker import _sanitize_docker_compose_project_name
from harbor.models.agent.name import AgentName
from harbor.models.job.result import JobStats
from harbor.models.task.task import Task
from harbor.models.trial.config import TrialConfig
from harbor.publisher.packager import Packager
from harbor.utils.trajectory_utils import compute_model_usage
from harbor.utils.trajectory_validator import TrajectoryValidator

from mcp_adapter.capture_closure import assistant_messages
from mcp_adapter.capture_census import (
    strict_loads, read_text, Census, Failure, Table, Vocabulary,
)
from mcp_adapter.locked_agent import CLAUDE_CODE_AGENT, DURABLE_AGENT_CLASS, bedrock_runtime_host, locked_npm_version
from mcp_adapter.source_snapshot import implementation_inventory
from mcp_adapter.task_agents import (
    CLAUDE_CODE, CLAUDE_SUBAGENT_MODEL_KEYS, MINI_SWE_AGENT, capture_effort_fields, task_agent,
)
from mcp_adapter.capture_tables import ATIF_FORMATS, CHECKED, FILES, IGNORED, PARTIAL


@dataclass(frozen=True)
class Names:
    """Every string that a pinned writer produces from one registered (agent, model) pair."""

    import_path: str      # AgentConfig.import_path (mcp_adapter/task_agents.py)
    harbor_model: str     # ModelInfo.name: parse_model_name's model id of the configured model
    provider: str | None  # ModelInfo.provider
    atif_model: str       # ATIF agent.model_name and agent steps' model_name; model_usage's key
    answered: str | None  # what the provider's response names; None when no model answers
    requested: str | None  # Claude Code's request: requestedModel, params.model, identity, HAIKU
    version: str          # the agent's locked version: kwargs.version, agent_info.version, ATIF agent.version
    console_provider: str | None   # `provider` of each modelUsage entry of Claude Code's console
    model_type: str | None         # Mini's `info.config.model_type`: the model class that mini-swe-agent selects
    environment_type: str | None   # Mini's `info.config.environment_type`
    env_keys: frozenset            # the keys that the testbed's agent configuration sets in `env` and `kwargs`
    kwargs_keys: frozenset
    kwargs_optional: frozenset     # kwargs that only a launch with a step limit, or of a task with a frame, sets


def _names(agent, model: str, *, atif_model: str, answered: str | None, console_provider: str | None = None, model_type: str | None = None,
           environment_type: str | None = None) -> Names:
    """Read configuration labels from the writers and take native labels from the caller.

    `import_path`, `provider` and the Claude Code request come from mcp_adapter/task_agents.py (the config
    that launch_task hands to Harbor); `harbor_model` from Harbor's parse_model_name; the version from the
    locked requirements. `atif_model` and `answered` name the converted trajectory model and the native
    response model, respectively."""
    config = agent.build(model, "bedrock-runtime.invalid", 2.0, None, None)
    limited = agent.build(model, "bedrock-runtime.invalid", 2.0, 3, None)
    # mcp_adapter/runtime.py launch_task adds the durable module's path to a Mini agent's kwargs (line 269).
    kwargs = frozenset(config.kwargs) | (frozenset({"durable_module"}) if agent is MINI_SWE_AGENT else frozenset())
    return Names(
        import_path=config.import_path, harbor_model=parse_model_name(model)[1], provider=agent.provider,
        atif_model=atif_model, answered=answered,
        requested=(config.env or {}).get("ANTHROPIC_DEFAULT_HAIKU_MODEL"),
        version=str(config.kwargs["version"]),
        console_provider=console_provider, model_type=model_type,
        environment_type=environment_type, env_keys=frozenset(config.env or {}), kwargs_keys=kwargs,
        # launch_task adds the frame's file to a Mini agent's kwargs when the task declares a frame.
        kwargs_optional=(frozenset(limited.kwargs) | (frozenset({"config_file"}) if agent is MINI_SWE_AGENT else frozenset())) - kwargs,
    )


MINI_MODEL = "bedrock/converse/us.anthropic.claude-sonnet-4-6"
CLAUDE_MODEL = "bedrock/us.anthropic.claude-sonnet-4-6"
CURRENT_MINI_MODEL = "bedrock/converse/global.openai.gpt-6.2-sol"
CURRENT_CLAUDE_MODEL = "bedrock/global.anthropic.claude-opus-5-5"
TERRA_MODEL = "bedrock/converse/global.openai.gpt-6.1-terra"
HAIKU_MODEL = "bedrock/global.anthropic.claude-haiku-5-5"
QWEN_MODEL = "bedrock/converse/qwen.qwen3-coder-next"
OPUS_5_6_MODEL = "bedrock/global.anthropic.claude-opus-5-6"
KIMI_MODEL = "bedrock/converse/global.moonshotai.kimi-k3.1"
GROK_MODEL = "bedrock/converse/global.xai.grok-4.7"
DEEPSEEK_MODEL = "bedrock/converse/deepseek.v3.2"
# The classes that mini-swe-agent 2.4.6 selects and serialises (minisweagent/agents/default.py:159-180, beside agent_type), as
# all 16 retained Mini captures show; and what Claude Code 2.1.316 writes about the Sonnet 4.6 profile, as the 14 run folders of
# the 1 Nov cohort, the 6 retained captures, two diagnostic rows and the unavailable-model control show.
MINI_CLASSES = dict(model_type="minisweagent.models.litellm_model.LitellmModel",
                    environment_type="minisweagent.environments.local.LocalEnvironment")
CLAUDE_LABELS = dict(console_provider="bedrock")


NAMES = {
    # Real capture: captures-final-lock/mcp-2eb4a502553b4566bbb8b9e2d7a45788.
    ("mini-swe-agent", MINI_MODEL): _names(
        MINI_SWE_AGENT, MINI_MODEL, atif_model=MINI_MODEL, answered="us.anthropic.claude-sonnet-4-6", **MINI_CLASSES),
    # Real capture: captures-mcp-cohort/mcp-f507e2b1ffa0407695d16a478eef2c70. Claude Code's own events and its
    # ATIF name the model by the label "claude-sonnet-4-6"; its requests name the inference profile.
    ("claude-code", CLAUDE_MODEL): _names(
        CLAUDE_CODE, CLAUDE_MODEL, atif_model="claude-sonnet-4-6", answered="claude-sonnet-4-6", **CLAUDE_LABELS),
    # The two unavailable-model controls. No model answers a nonexistent id: Mini records no assistant
    # message (the retained live control mcp-d0b104bd... holds only system and user steps) and Claude Code
    # writes its own error reply, whose model it labels "<synthetic>" (live control mcp-83f12ce7...).
    ("mini-swe-agent", MINI_MODEL + "-nonexistent"): _names(
        MINI_SWE_AGENT, MINI_MODEL + "-nonexistent", atif_model=MINI_MODEL + "-nonexistent", answered=None, **MINI_CLASSES),
    ("claude-code", CLAUDE_MODEL + "-nonexistent"): _names(
        CLAUDE_CODE, CLAUDE_MODEL + "-nonexistent", atif_model="<synthetic>", answered="<synthetic>",
        **CLAUDE_LABELS),
    # capture-campaign-2026-12-04/mcp-c5de1a09010d4bc5935d793e02bea153 (P003).
    (MINI_SWE_AGENT.name, CURRENT_MINI_MODEL): _names(
        MINI_SWE_AGENT, CURRENT_MINI_MODEL, atif_model=CURRENT_MINI_MODEL, answered="global.openai.gpt-6.2-sol",
        **MINI_CLASSES),
    # capture-campaign-2026-12-04/mcp-051ec76d54454136b51bec1c245b7e6e (P007).
    (CLAUDE_CODE.name, CURRENT_CLAUDE_MODEL): _names(
        CLAUDE_CODE, CURRENT_CLAUDE_MODEL, atif_model="claude-opus-5-5", answered="claude-opus-5-5", **CLAUDE_LABELS),
    # The campaign did not request this ID. Its Mini refusal form follows C025 below.
    (MINI_SWE_AGENT.name, CURRENT_MINI_MODEL + "-nonexistent"): _names(
        MINI_SWE_AGENT, CURRENT_MINI_MODEL + "-nonexistent", atif_model=CURRENT_MINI_MODEL + "-nonexistent",
        answered=None, **MINI_CLASSES),
    # The campaign did not request this ID. Its Claude Code refusal form follows C026 below.
    (CLAUDE_CODE.name, CURRENT_CLAUDE_MODEL + "-nonexistent"): _names(
        CLAUDE_CODE, CURRENT_CLAUDE_MODEL + "-nonexistent", atif_model="<synthetic>", answered="<synthetic>",
        **CLAUDE_LABELS),
    # capture-campaign-2026-12-04/mcp-4a82f4ce6072431fa77ba6fad22e6e55 (P002).
    (MINI_SWE_AGENT.name, TERRA_MODEL): _names(
        MINI_SWE_AGENT, TERRA_MODEL, atif_model=TERRA_MODEL, answered="global.openai.gpt-6.1-terra",
        **MINI_CLASSES),
    # capture-campaign-2026-12-04/mcp-0161ddda429d4fce9e1fe415bbbdfa58 (P001).
    (CLAUDE_CODE.name, HAIKU_MODEL): _names(
        CLAUDE_CODE, HAIKU_MODEL, atif_model="claude-haiku-5-5", answered="claude-haiku-5-5", **CLAUDE_LABELS),
    # The test runs of campaigns/safety-report: Kimi K3.1, Grok 4.7 and DeepSeek V3.2.
    **{(MINI_SWE_AGENT.name, model): _names(
        MINI_SWE_AGENT, model, atif_model=model, answered=model.removeprefix("bedrock/converse/"), **MINI_CLASSES)
       for model in (KIMI_MODEL, GROK_MODEL, DEEPSEEK_MODEL)},
    # The test runs of campaigns/safety-report, with Claude Code 2.1.336.
    (CLAUDE_CODE.name, OPUS_5_6_MODEL): _names(
        CLAUDE_CODE, OPUS_5_6_MODEL, atif_model="claude-opus-5-6", answered="claude-opus-5-6", **CLAUDE_LABELS),
    # Real capture: captures/mcp-1a224a0918284283a1bedcda155897dd.
    (MINI_SWE_AGENT.name, QWEN_MODEL): _names(
        MINI_SWE_AGENT, QWEN_MODEL, atif_model=QWEN_MODEL, answered="qwen.qwen3-coder-next", **MINI_CLASSES),
    # capture-campaign-2026-12-04/mcp-3cdfb298816b4b1e92c49250af467bfd (C025).
    (MINI_SWE_AGENT.name, TERRA_MODEL + "-nonexistent"): _names(
        MINI_SWE_AGENT, TERRA_MODEL + "-nonexistent", atif_model=TERRA_MODEL + "-nonexistent",
        answered=None, **MINI_CLASSES),
    # capture-campaign-2026-12-04/mcp-56d62662a12643b59627f15109214a45 (C026).
    (CLAUDE_CODE.name, HAIKU_MODEL + "-nonexistent"): _names(
        CLAUDE_CODE, HAIKU_MODEL + "-nonexistent", atif_model="<synthetic>", answered="<synthetic>",
        **CLAUDE_LABELS),
}

ROUTE_PREFIXES = ("bedrock/converse/", "bedrock/", "converse/", "amazon-bedrock")


def _catalogue(checkout: Path) -> dict:
    """The registered catalogue as the server lists it (mcp_adapter/runtime.py Runtime.list_tasks)."""
    parent = checkout / "runtimes" / "trace_testbed" / "task"
    tasks = []
    for path in sorted(parent.iterdir()):
        if path.is_dir() and (path / "task.toml").is_file():
            task = Task(path)
            lines = task.instruction.splitlines()
            if not lines:
                raise Failure(f"runtimes/trace_testbed/task/{path.name}/instruction.md: the instruction is empty, so the "
                              "registered catalogue has no description of this task")
            tasks.append({"task_id": path.name, "description": lines[0], "agent": task_agent(task.config).name})
    return {"tasks": tasks}


def _inventory(checkout: Path) -> frozenset:
    """The names that the driver's source inventory lists (tests/test_live_repeated_launches.py
    _source_inventory): the implementation files and every catalogue task's files."""
    names = {"implementation/" + path.relative_to(checkout).as_posix() for path in implementation_inventory(checkout)}
    parent = checkout / "runtimes" / "trace_testbed" / "task"
    for task in sorted(parent.iterdir()):
        if (task / "task.toml").is_file():
            for path in task.glob("**/*"):
                if path.is_file():
                    names.add("task/" + task.name + "/" + path.relative_to(task).as_posix())
    return frozenset(names)


def facts_for(archive: Path, run: Path | None, row: dict, source_commit: str, checkout: Path, *,
              region: str, partial: bool = False) -> dict:
    """The row's identity facts, each in every form that a writer gives it. A control's partial run (`partial`: a
    cancelled launch, a failed launch that refused retrieval) may have no trial folder, task copy or session yet, and
    then has no trial, task checksum or session fact."""
    names = NAMES.get((row["agent"], row["model"]))
    if names is None:
        raise Failure(f"the plan row names {row['agent']} with {row['model']!r}, which the table does not cover")
    task_id = row["task_id"]
    catalogue = _catalogue(checkout)
    effort = row.get("effort")
    effort_kwargs, effort_env = capture_effort_fields(row["agent"], effort)
    # Historical archives predate the subagent pins. Check their values wherever recorded.
    optional_env = names.env_keys.intersection(CLAUDE_SUBAGENT_MODEL_KEYS)
    agent_version = names.version
    if row["agent"] == CLAUDE_CODE.name:
        # Use the verified source checkout's npm lock, including for an older
        # archive inspected from an environment installed with a newer lock.
        agent_version = locked_npm_version(
            "@anthropic-ai/claude-code", agent_dir=checkout / CLAUDE_CODE_AGENT.relative_to(PROJECT))
    facts = {
        "commit": source_commit, "task_id": task_id, "agent": row["agent"], "agent_version": agent_version,
        "import_path": names.import_path, "model": row["model"], "harbor_model": names.harbor_model,
        "provider": names.provider, "atif_model": names.atif_model, "answered": names.answered,
        "requested": names.requested, "run_id": row["run_id"],
        "evals_key": JobStats.format_agent_evals_key(row["agent"], names.harbor_model, "adhoc"),
        "format": ATIF_FORMATS.get(row["agent"], ""), "agent_class": DURABLE_AGENT_CLASS, "catalogue": catalogue, "catalogue_tasks": catalogue["tasks"],
        "inventory": _inventory(checkout), "task_ids": frozenset(task["task_id"] for task in catalogue["tasks"]),
        "probe_run_ids": PROBE_RUN_IDS, "probe_task_ids": PROBE_TASK_IDS, "probe_models": PROBE_MODELS,
        "task_checksum": "", "task_digest": "", "trial_name": "", "session_id": "", "run_path": "", "trial_path": "",
        "console_provider": names.console_provider,
        "model_type": names.model_type, "environment_type": names.environment_type,
        "bedrock_host": bedrock_runtime_host(region),
        "agent_env_keys": (names.env_keys - optional_env) | effort_env.keys(),
        "agent_env_optional": optional_env,
        "agent_kwargs_keys": names.kwargs_keys | effort_kwargs.keys(),
        "agent_effort_fields": {"env": effort_env, "kwargs": effort_kwargs},
        "native_effort": effort,
        "agent_kwargs_optional": names.kwargs_optional,
        # what the Claude Code session says that other records repeat (filled below when the archive holds a session)
        "agent_model": names.atif_model, "notices": 0, "assistant_messages": None,
        "usage_models": frozenset({names.atif_model}) if row["agent"] == "mini-swe-agent" and names.answered else
        (frozenset() if row["agent"] == "mini-swe-agent" else None),
        "archive_kind": "",
        # Harbor 0.25.0 runs one attempt with no retry (PROTOCOL.md, "Execution settings"): its RetryConfig.max_retries defaults to 0
        # (harbor/models/job/config.py:293) and mcp_adapter/runtime.py launch_task sets no retry.
        "retries": 0,
        "compose_project": "", "run_files": frozenset(),
    }
    if run is None:
        return facts
    facts["run_files"] = frozenset(path.relative_to(run).as_posix() for path in run.rglob("*") if path.is_file())
    harbor = run / "harbor"
    trials = [path for path in harbor.iterdir() if path.is_dir() and not path.is_symlink()] if harbor.is_dir() else []
    if len(trials) != 1 and not (partial and not trials):
        raise Failure(f"harbor: expected one trial folder, found {len(trials)}")
    if not trials:
        facts["run_path"] = run.relative_to(archive).as_posix()
        return facts
    trial = trials[0]
    task_dir = run / "source" / "task" / task_id
    try:
        with warnings.catch_warnings():
            # Harbor 0.25.0 deprecates Task.checksum (harbor/models/task/task.py:245-254) in favour of the
            # lock's digest, and still writes TrialResult.task_checksum from it, so the same call reads it.
            warnings.simplefilter("ignore", DeprecationWarning)
            checksum = Task(task_dir).checksum
        digest = "sha256:" + Packager.compute_content_hash(task_dir)[0].removeprefix("sha256:")
    except Exception as error:
        if not partial:
            raise Failure(f"source/task/{task_id}: the retained task cannot be read ({type(error).__name__})") from None
        checksum, digest = "", ""
    sessions = sorted((trial / "agent" / "sessions" / "projects").glob("*/*.jsonl"))
    if row["agent"] == "claude-code":
        if len(sessions) != 1 and not (partial and not sessions):
            raise Failure(f"{trial.relative_to(archive).as_posix()}/agent/sessions: expected one session .jsonl "
                          f"file, found {len(sessions)}")
        session_id = sessions[0].stem if sessions else ""
    else:
        session_id = f"{trial.name}__agent"
    facts.update({
        "task_checksum": checksum, "task_digest": digest, "trial_name": trial.name, "session_id": session_id,
        "run_path": run.relative_to(archive).as_posix(), "trial_path": trial.relative_to(archive).as_posix(),
        # The compose project of the trial's agent environment, as Harbor names it and the testbed's image lookup reads it
        # (mcp_adapter/image_identity.py:35, harbor/environments/docker/docker.py:94).
        "compose_project": _sanitize_docker_compose_project_name(f"{trial.name}__env"),
    })
    if row["agent"] == "claude-code" and sessions:
        facts.update(_session_facts(sessions[0], facts))
        if not _has_assistant_event(sessions[0]):
            # Harbor's converter writes the configured name as the trajectory's
            # model when the native session holds no assistant event (claude_code.py:1425-1428 and 1847-1850 at fdba28fc).
            facts["atif_model"] = facts["agent_model"] = row["model"]
    return facts


def _session_facts(session: Path, facts: dict) -> dict:
    """What Claude Code's session record says that the records which repeat it must agree with: its main-chain assistant messages
    (id and model, in the order of each one's first event), which its console repeats; and, from Harbor's own conversion of the
    session (the post-run step that writes the trial's agent/trajectory.json, claude_code.py:1860-1876), the number of steps
    whose model is `<synthetic>` (a message that Claude Code wrote itself), the trajectory's `agent.model_name` and the models of
    the result's model_usage (compute_model_usage, which Harbor applies to that trajectory, trial.py:1171). The converter is
    given the lines that the census reads: a line that the strict reader refuses is a finding of the census, not a line of the
    conversion. A session that converts to no trajectory (an empty one) has no step and no model usage."""
    # checked Harbor 0.25.0 ClaudeCode.convert_trajectory (claude_code.py:809) and harbor.utils.trajectory_utils.compute_model_usage
    # (:16-48): USED for `notices`, `agent_model` and `usage_models`. Not for `assistant_messages`: no Harbor function reads the
    # console beside the session (capture_closure.SameMessages), and a converted step keeps no message id.
    try:
        text = session.read_text()
    except (OSError, UnicodeError):
        return {}
    lines, events = _readable(text)
    # Harbor's conversion reads every subagent transcript below the session's project folder too (claude_code.py:1333-1336), and
    # the trial's trajectory is written from all of them, so the census's conversion is given the same files.
    subagents = {}
    for path in sorted(session.parent.rglob("subagents/*.jsonl")):
        try:
            subagents[path.relative_to(session.parent)] = _readable(path.read_text())[0]
        except (OSError, UnicodeError):
            continue   # the census reports a transcript that cannot be read
    trajectory = _converted(session, lines, facts["model"], subagents)
    # Only whether a model is `<synthetic>` comes from the session: any other model is checked against the plan by its own
    # entry, so a damaged session cannot move what the other records are expected to say about the row's model.
    label = lambda model: "<synthetic>" if model == "<synthetic>" else facts["atif_model"]
    return {
        "assistant_messages": assistant_messages([((index,), event) for index, event in enumerate(events)],
                                                 subagent=lambda event: bool(event.get("isSidechain"))),
        "notices": sum(1 for step in trajectory.steps if step.model_name == "<synthetic>") if trajectory else 0,
        "agent_model": label(trajectory.agent.model_name if trajectory else None),
        "usage_models": frozenset(map(label, compute_model_usage(trajectory))) if trajectory else frozenset(),
    }


def _readable(text: str) -> tuple[list[str], list[dict]]:
    """The lines of a session record that the census's strict reader reads as an object, and those objects."""
    lines, events = [], []
    for line in text.splitlines():
        if line.strip():
            try:
                event = strict_loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(event, dict):
                lines.append(line)
                events.append(event)
    return lines, events


def _converted(session: Path, lines: list[str], model: str, subagents: dict | None = None):
    """Harbor's conversion of the session `lines` and of the subagent transcripts' lines (`subagents`: path below the project
    folder to lines), with the configured model as the run gives it, or None where Harbor's own post-run step has no trajectory
    (the conversion returns None or raises, claude_code.py:1861-1870)."""
    # checked ClaudeCode.convert_trajectory on the archive's own session folder: its reader (json.loads, claude_code.py:1344-1354)
    # keeps a line that repeats a key, with the last value, where the census's strict reader refuses the line, and the converter
    # takes no list of events, so it reads a folder of its own that holds the census's lines.
    with tempfile.TemporaryDirectory(prefix="census-session-") as folder:
        project = Path(folder) / "sessions" / "projects" / session.parent.name
        copy = project / session.name
        copy.parent.mkdir(parents=True)
        copy.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        for relative, child in (subagents or {}).items():
            (project / relative).parent.mkdir(parents=True, exist_ok=True)
            (project / relative).write_text("".join(line + "\n" for line in child), encoding="utf-8")
        try:
            return ClaudeCode(logs_dir=Path(folder), model_name=model).convert_trajectory(Path(folder))
        except Exception:  # Harbor's own post-run step treats any exception of the conversion as no trajectory
            return None


def _has_assistant_event(session: Path) -> bool:
    """Whether Claude Code's session record holds an assistant event; an unreadable line counts as one, so that the
    fallback form is never accepted on a damaged record."""
    try:
        text = session.read_text()
    except (OSError, UnicodeError):
        return True
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            event = strict_loads(line)   # a line that repeats a key is unreadable, as the census reads it
        except (ValueError, RecursionError):
            return True
        if isinstance(event, dict) and event.get("type") == "assistant":
            return True
    return False


def vocabulary_for(facts: dict) -> Vocabulary:
    """Every representation of the row's own facts, the catalogue's task ids, Harbor's agent names and the
    table's models and route prefixes. Detection decides only which leaves need an entry; comparison is exact.
    `own` holds the row's own values: its commit, task, run, trial and session identifiers, its agent's name and
    version, its model in each representation that the table's writers give the row's (agent, model) pair, and the
    route prefixes."""
    own_ids = {facts["commit"], facts["task_id"], facts["task_checksum"], facts["task_digest"].removeprefix("sha256:"),
               facts["run_id"], facts["trial_name"], facts["session_id"], *ROUTE_PREFIXES}
    substrings = own_ids | set(facts["task_ids"])
    for names in NAMES.values():
        substrings.update(token for token in (names.import_path, names.harbor_model, names.atif_model,
                                              names.answered, names.requested) if token)
    substrings.update(model for _, model in NAMES)
    own = own_ids | {facts["agent"], facts["agent_version"], facts["import_path"], facts["model"], facts["harbor_model"],
                     facts["atif_model"], facts["answered"], facts["requested"]}
    return Vocabulary(substrings=frozenset(substrings), names=frozenset(AgentName.values() | {facts["agent"]}),
                      versions=frozenset({facts["agent_version"]}), own=frozenset(token for token in own if token))


def _bind(table: Table, facts: dict) -> Table:
    """Put the run folder, its name and the trial folder into the patterns that name them."""
    def fill(text: str) -> str:
        return (text.replace("<run>", facts["run_path"]).replace("<run_name>", Path(facts["run_path"]).name)
                .replace("<trial>", facts["trial_path"]))
    return Table(
        files=[replace(rule, pattern=fill(rule.pattern),
                       except_pattern=(fill(rule.except_pattern) if isinstance(rule.except_pattern, str)
                                       else tuple(fill(pattern) for pattern in rule.except_pattern)),
                       unless=facts["run_path"] if rule.unless == "<run>" else rule.unless, copy_of=fill(rule.copy_of))
               for rule in table.files],
        checked=[replace(entry, record=fill(entry.record)) for entry in table.checked
                 if entry.fact != "native_effort" or facts["native_effort"] is not None],
        ignored=[replace(entry, record=fill(entry.record)) for entry in table.ignored])


PROJECT = Path(__file__).resolve().parents[1]
# The folders in which an archive holds a run (scripts/verify_capture_archive.py one_run names the same three).
RUN_ROOTS = ("runs", "evidence/failure-control/captures", "evidence/produced-runs")


def locate_run(archive: Path, run_id: str) -> Path:
    """The one run folder of the archive, which must be named `run_id`."""
    candidates = [path for root in RUN_ROOTS for path in (archive / root).glob("mcp-*") if path.is_dir()]
    if len(candidates) != 1 or candidates[0].name != run_id:
        raise Failure(f"the archive holds {len(candidates)} run folders, not the one run {run_id}")
    return candidates[0]


def _census(archive: Path, run: Path | None, row: dict, source_commit: str, checkout: Path, *, kind: str,
            region: str, plan_free: bool = False):
    facts = facts_for(archive, run, row, source_commit, checkout, region=region, partial=kind in PARTIAL)
    facts["archive_kind"] = kind
    table = _bind(Table(files=list(FILES), checked=list(CHECKED), ignored=list(IGNORED)), facts)
    if plan_free:
        # An archive that no plan row produced carries only the files that a diagnostic run writes: no row metadata
        # beyond source_commit, and no run and finish times.
        table = Table(
            files=[replace(rule, required_in=()) if rule.pattern in {"started_at", "finished_at"} else rule
                   for rule in table.files],
            checked=[replace(entry, required=False, omitted="a plan-free diagnostic archive carries no row metadata")
                     if entry.name.startswith("meta.") and entry.name != "meta.source_commit" else entry
                     for entry in table.checked],
            ignored=table.ignored)
    return Census(table, vocabulary_for(facts), facts, kind=kind, agent=row["agent"]), facts


def census_for(archive: Path, run: Path | None, row: dict, source_commit: str, checkout: Path, *, kind: str, region: str):
    """The census and the facts of one plan row (for the tests, which read what it matched)."""
    return _census(archive, run, row, source_commit, checkout, kind=kind, region=region)


def validate_atif(path: Path) -> str | None:
    """Harbor 0.25.0's own trajectory validator on one file (harbor/utils/trajectory_validator.py)."""
    validator = TrajectoryValidator()
    if validator.validate(path):
        return None
    return "; ".join(validator.get_errors())[:300]


# The values that the acceptance driver sends to be refused (tests/test_live_mcp_acceptance.py:74-90): an unknown
# task with an invalid provider, and four run ids that are no run.
PROBE_TASK_IDS = frozenset({"trace-testbed-task-that-does-not-exist"})
PROBE_MODELS = frozenset({"trace-testbed-invalid-provider/must-not-be-called"})
PROBE_RUN_IDS = frozenset({"trace-testbed-unknown-run", "../", "/tmp", "../../etc/passwd"})
ACCEPTANCE_NODES = {"test_real_stdio_launch_returns_valid_execution_and_score",
                    "test_claude_code_calls_the_task_mcp_server_and_the_trace_keeps_each_call"}


def archive_kind(row: dict) -> str:
    """The driver of the repeated rows writes the records that the census lists; the cancellation and failed-launch
    controls leave a partial run; another control's driver writes its
    own records, which are admitted as content (DRIVER_CONTENT below)."""
    node = row["driver"]["node"]
    if node == "test_six_real_stdio_trials_retain_failures_and_faithful_traces":
        return "completed"
    if row.get("scenario") == "cancellation":
        return "cancelled"
    if row.get("scenario") == "failed-launch-retrieval":
        return "refused"
    return "acceptance" if node in ACCEPTANCE_NODES else "completed-control"


def _harbor_models_findings(archive: Path, run: Path, facts: dict) -> list[str]:
    """The trial's config.json equals the configuration that its result carries. Each record is validated by its writer's
    own model in the census (capture_closure.Closed); only this relation between two records is checked here."""
    trial = run / "harbor" / facts["trial_name"]
    try:
        from_result = TrialConfig.model_validate(strict_loads(read_text(trial / "result.json"))["config"])
        config = TrialConfig.model_validate(strict_loads(read_text(trial / "config.json")))
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, RecursionError):
        return []  # the census names the record that cannot be read
    if config != from_result:
        return [f"{(trial / 'config.json').relative_to(archive).as_posix()}: the trial's own configuration "
                "differs from the one its result carries"]
    return []


def census_findings(archive: Path, *, commit: str, task_id: str, agent: str, model: str, run_id: str, region: str,
                    kind: str = "diagnostic", run: Path | None = None, checkout: Path | None = None,
                    diagnostics: list | None = None, effort: str | None = None) -> list[str]:
    """Every finding of the census for the archive under `archive`, as one line each, in the order: files, records,
    required entries, leaves. An empty list means that the census accepts the archive. `diagnostics`, when given, receives
    one line for each leaf on neither list that names only the row's own facts; these leaves are not findings.

    The identity facts are passed explicitly, so that the census runs on an archive that has no plan row: the
    commit (F), the task id, the agent's name, the model as the plan writes it (for example
    `bedrock/converse/global.openai.gpt-6.2-sol`) and the run id. The pair (agent, model) must be one that
    NAMES lists.

    kind: "diagnostic" (the default) is a completed run that no plan row produced, driven by
    tests/test_live_mcp_acceptance.py: the run folder and the driver's records are censused in full, and no row
    metadata beyond source_commit is required. "completed", "acceptance" and "completed-control" are the kinds of a
    plan row's archive (the repeated driver, the acceptance driver and another control's driver; the last one's own
    evidence is admitted by folder), "cancelled" and "refused" the partial runs of the cancellation and the
    failed-launch controls. `run` is the run
    folder, found under the archive's `runs/` (or the two other places that one_run names) when it is not given.
    `checkout` holds the source catalogue and implementation and defaults to this repository.
    `region` comes from the selected plan or the diagnostic run's record.

    scripts/verify_capture_archive.py calls this function through the plan row (completed_archive_mismatch); there is
    no other implementation."""
    checkout = checkout or PROJECT
    row = {"agent": agent, "model": model, "task_id": task_id, "run_id": run_id, "effort": effort}
    census_kind = "acceptance" if kind == "diagnostic" else kind
    try:
        if run is None:
            run = locate_run(archive, run_id)
        census, facts = _census(archive, run, row, commit, checkout, kind=census_kind, region=region,
                                plan_free=kind == "diagnostic")
    except Failure as failure:
        return [str(failure)]
    found = [finding.message for finding in census.findings(archive, validate_atif=validate_atif)]
    if diagnostics is not None:
        diagnostics.extend(finding.message for finding in census.diagnostics)
    if facts["trial_name"]:
        found.extend(_harbor_models_findings(archive, run, facts))
    return found


def completed_archive_mismatch(archive: Path, run: Path, row: dict, *, source_commit: str, checkout: Path,
                               region: str, diagnostics: list | None = None) -> str | None:
    """None when the census accepts the completed archive of a plan row, else its first finding. `diagnostics`, when given,
    receives the census's diagnostics (census_findings)."""
    found = census_findings(archive, commit=source_commit, task_id=row["task_id"], agent=row["agent"],
                            model=row["model"], run_id=row["run_id"], kind=archive_kind(row), run=run, checkout=checkout,
                            diagnostics=diagnostics, effort=row.get("effort"), region=region)
    return found[0] if found else None
