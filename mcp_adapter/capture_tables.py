"""The census's lists of a capture archive, as data: the closed file list, the CHECKED entries and the IGNORED entries.

mcp_adapter/capture_census.py holds the engine, which knows no field; mcp_adapter/
capture_identity.py holds the row's identity facts and applies these lists. Each CHECKED entry names its pinned writer, in
Harbor 0.25.0 (commit fdba28fc411e47e8765420a1a063b4918fce3def, the version locked in uv.lock) or in the testbed, and says whether
its writer always writes it. Each IGNORED entry names the CHECKED entries that carry the same fact. The archive kinds, the
file rules and the entries are built here when the module is imported; nothing here reads an archive.
"""

from __future__ import annotations

from dataclasses import replace
import re

from harbor.constants import MAIN_SERVICE_NAME
from harbor.models.job.config import JobConfig
from harbor.models.job.lock import JobLock, TrialLock
from harbor.models.job.result import JobResult
from harbor.models.trajectories import Trajectory
from harbor.models.trial.config import TrialConfig
from harbor.models.trial.result import TrialResult

from mcp_adapter.capture_closure import (
    Chain, Closed, Frames, KeySets, NoticeSteps, References, SameMessages, UsageModels,
)
from mcp_adapter.capture_census import (
    REST, WILDCARD as W, Checked, Either, Eq, FileRule, Ignored, Mirror, Obj, OneOf, Rx, Same, CONSOLE_NOTICE,
    Notice, Synthetic, Tmpl, Whole,
)
from mcp_adapter.trace_report import TraceReport
from mcp_adapter.task_agents import CLAUDE_SUBAGENT_MODEL_KEYS


# ================================================================================================
# The tables. Each is data; the engine reads them and knows no field.
# ================================================================================================

# What the pinned agents write as the format of their native record (mini-swe-agent 2.4.6
# `trajectory_format`), which Harbor's converter copies into the ATIF's `agent.extra.original_format`.
ATIF_FORMATS = {"mini-swe-agent": "mini-swe-agent-1.1"}

BOTH = ("mini-swe-agent", "claude-code")
MINI = ("mini-swe-agent",)
CLAUDE = ("claude-code",)
COMPLETED = ("completed", "completed-control", "acceptance")  # a completed launch of any driver
PARTIAL = ("cancelled", "refused")              # a control's partial run: a cancelled launch, a failed launch that refused retrieval
RUN_KINDS = COMPLETED + PARTIAL
META_KINDS = RUN_KINDS                          # the archive's own metadata files exist in every kind
DRIVER_R = ("completed",)                       # the repeated driver of the ordinary rows
ACCEPTANCE = ("acceptance",)                    # the acceptance driver (tests/test_live_mcp_acceptance.py), and a plan-free diagnostic
FRAME_KINDS = DRIVER_R + ACCEPTANCE + ("cancelled",)  # the drivers whose MCP transcript the census reads

FILES = [
    # --- The archive's own metadata (scripts/run_capture_row.py main: `fields` and `metadata`) ----------
    *[FileRule(name, "text", "one value that scripts/run_capture_row.py writes from the plan row; "
               "scripts/verify_capture_archive.py main compares it with the plan before the verdict", META_KINDS)
      for name in ("source_commit", "run_id", "task_id", "model", "effort", "agent", "replicate", "cost_limit_usd", "region",
                   "plan_sha256", "started_at", "finished_at", "pytest.exit")],
    FileRule("pytest.stdout", "content", "pytest's console output of the driver (run_capture_row.py)", RUN_KINDS,
             carried_by=("meta.task_id", "meta.model")),
    FileRule("pytest.stderr", "content", "pytest's error output of the driver (run_capture_row.py)", RUN_KINDS,
             carried_by=("meta.task_id", "meta.model")),
    FileRule("junit.xml", "junit", "pytest's JUnit report, read by the registered-case reader for the driver's "
             "case (scripts/verify_capture_archive.py main); its message text is content", RUN_KINDS,
             carried_by=("meta.task_id", "meta.model")),
]

# --- The run folder (`<run>`: the one run directory; `<trial>`: its one Harbor trial folder) ----------------
# Harbor's trajectory.to_json_dict() drops the nulls (exclude_none), and a lock's retry lists come from sets, whose
# order differs between two processes.
_ATIF_DUMP = dict(exclude_none=True)
_SET_LISTS = ("exclude_exceptions", "include_exceptions")
_TESTBED = "mcp_adapter/runtime.py launch_task and mcp_adapter/run_evidence.py"
FILES += [
    FileRule("<run>/launch.json", "json", "the launch record (run_evidence.py format_completed_launch)", COMPLETED),
    FileRule("<run>/launch_error.json", "json", "the record of a launch that did not complete (run_evidence.py:288 for a "
             "cancellation; the failure record for a failed launch)", PARTIAL),
    FileRule("<run>/score.json", "json", "the trace report (run_evidence.py _retain_trace)", RUN_KINDS,
             checks=(Closed(TraceReport, "mcp_adapter/run_evidence.py:391 score_atif(...).model_dump(mode=\"json\")"),
                     NoticeSteps("harbor/agents/installed/claude_code.py:1494 (a step's model_name is its message's model)", ("trace",), COMPLETED)),),
    FileRule("<run>/trajectory.json", "atif", "the retained trace (run_evidence.py _retain_trace)", RUN_KINDS,
             checks=(Closed(Trajectory, "mcp_adapter/run_evidence.py:388 trajectory.model_dump(mode=\"json\")"),
                     NoticeSteps("harbor/agents/installed/claude_code.py:1494 (a step's model_name is its message's model)", (), COMPLETED)),),
    FileRule("<run>/images.json", "json", "image identities (mcp_adapter/runtime.py _register_image_hook); "
             "no fact of the row", RUN_KINDS),
    FileRule("<run>/source_identity.json", "json", "the snapshot's hashes (source_snapshot.py _snapshot_source)", RUN_KINDS),
    FileRule("<run>/scoring-task.toml", "content", "the task configuration that a retained export adds "
             "(evidence/trace-testbed-2026-10-29/INDEX.md); the campaign's own task bytes are bound below", RUN_KINDS),
    FileRule("<run>/source/task/**", "bound", "task bytes: scripts/verify_capture_archive.py producer_identity_result "
             "compares each file with F's Git objects and the recorded inventory", RUN_KINDS),
    FileRule("<run>/source/implementation/**", "bound", "implementation bytes: producer_identity_result compares "
             "each file with F's Git objects", RUN_KINDS),
    FileRule("<run>/harbor/config.json", "json", "JobConfig (harbor/job.py:1104)", RUN_KINDS,
             checks=(Closed(JobConfig, "harbor/job.py:1104", dict(exclude_defaults=True)),
                     KeySets("mcp_adapter/task_agents.py agent_config and claude_code_agent_config; mcp_adapter/runtime.py launch_task", ("agents", 0))),),
    FileRule("<run>/harbor/lock.json", "json", "JobLock (harbor/job.py:979)", RUN_KINDS,
             checks=(Closed(JobLock, "harbor/job.py:979", dict(exclude_none=True), unordered=_SET_LISTS),
                     KeySets("mcp_adapter/task_agents.py agent_config and claude_code_agent_config; mcp_adapter/runtime.py launch_task", ("trials", 0, "agent"))),),
    FileRule("<run>/harbor/result.json", "json", "JobResult (harbor/job.py:799)", RUN_KINDS,
             checks=(Closed(JobResult, "harbor/job.py:799", dict(exclude={"trial_results"})),)),
    FileRule("<run>/harbor/job.log", "content", "Harbor's job log (harbor/job.py, logger)", RUN_KINDS),
    FileRule("<trial>/config.json", "json", "TrialConfig (harbor/trial/trial.py:1182)", RUN_KINDS,
             checks=(Closed(TrialConfig, "harbor/trial/trial.py:1182", dict(exclude_defaults=True)),
                     KeySets("mcp_adapter/task_agents.py agent_config and claude_code_agent_config; mcp_adapter/runtime.py launch_task", ("agent",))),),
    FileRule("<trial>/lock.json", "json", "TrialLock (harbor/trial/trial.py:1209)", RUN_KINDS,
             checks=(Closed(TrialLock, "harbor/trial/trial.py:1209", dict(exclude_none=True), unordered=_SET_LISTS),
                     KeySets("mcp_adapter/task_agents.py agent_config and claude_code_agent_config; mcp_adapter/runtime.py launch_task", ("agent",))),),
    FileRule("<trial>/result.json", "json", "TrialResult (harbor/trial/trial.py:666 _finalize)", RUN_KINDS,
             checks=(Closed(TrialResult, "harbor/trial/trial.py:666"),
                     KeySets("mcp_adapter/task_agents.py agent_config and claude_code_agent_config; mcp_adapter/runtime.py launch_task", ("config", "agent")),
                     UsageModels("harbor/trial/trial.py:1170; harbor/utils/trajectory_utils.py:16-48 compute_model_usage", COMPLETED))),
    FileRule("<trial>/trial.log", "content", "Harbor's trial log (harbor/trial/trial.py)", RUN_KINDS),
    FileRule("<trial>/exception.txt", "content", "the recorded exception's traceback (harbor/trial/trial.py)", RUN_KINDS),
    FileRule("<trial>/artifacts/manifest.json", "json", "Harbor's record of each artifact copy "
             "(harbor/trial/trial.py artifacts); no fact of the row", RUN_KINDS),
    FileRule("<trial>/artifacts/*/**", "content", "files that Harbor copied out of the task container: task content", RUN_KINDS,
             binary=True),
    FileRule("<trial>/verifier/**", "content", "the task verifier's own output: reward.txt, reward.json, "
             "test-stdout.txt (harbor/verifier/verifier.py)", RUN_KINDS),
    FileRule("<trial>/agent/trajectory.json", "atif", "the ATIF that Harbor converts from the native record", RUN_KINDS,
             checks=(Closed(Trajectory, "harbor/models/trajectories/trajectory.py:109 to_json_dict", _ATIF_DUMP),
                     NoticeSteps("harbor/agents/installed/claude_code.py:1494 (a step's model_name is its message's model)", (), COMPLETED)),),
    FileRule("<trial>/agent/imds-guard.json", "json", "the network preflight run in the agent container "
             "(mcp_adapter/locked_agent.py)", RUN_KINDS),
    FileRule("<trial>/agent/setup/**", "content", "the agent installation's command output "
             "(harbor/agents/installed/base.py setup)", RUN_KINDS),
    FileRule("<trial>/agent/command-*/**", "content", "each agent command's output (harbor/agents/installed/base.py _exec)", RUN_KINDS),
    # Mini SWE-Agent
    FileRule("<trial>/agent/trajectory.harbor.json", "atif", "Harbor's stock ATIF conversion before the hook "
             "restores each result's source_call_id (mcp_adapter/locked_agent.py:358)", RUN_KINDS, MINI,
             checks=(Closed(Trajectory, "harbor/models/trajectories/trajectory.py:109 to_json_dict", _ATIF_DUMP),)),
    FileRule("<trial>/agent/mini-swe-agent.trajectory.json", "json", "mini-swe-agent's own record", RUN_KINDS, MINI),
    FileRule("<trial>/agent/mini-swe-agent.txt", "content", "mini-swe-agent's console log", RUN_KINDS, MINI),
    # Claude Code
    # Harbor 0.25.0 runs Claude Code with --output-format=stream-json and tees it to this file
    # (harbor/agents/installed/claude_code.py:2205-2219): one JSON event per line, with Claude Code's stderr interleaved.
    FileRule("<trial>/agent/claude-code.txt", "stream", "Claude Code's console stream "
             "(harbor/agents/installed/claude_code.py:2205-2219)", RUN_KINDS, CLAUDE,
             checks=(SameMessages("Claude Code writes each assistant message to its console and to its session record", COMPLETED),)),
    FileRule("<trial>/agent/sessions/projects/*/*.jsonl", "jsonl", "Claude Code's own session record "
             "(CLAUDE_CONFIG_DIR, harbor/agents/installed/claude_code.py:701)", RUN_KINDS, CLAUDE,
             checks=(Chain("Claude Code writes uuid and parentUuid on each conversation event"),
                     References("Claude Code names, on each answer, the request that it answers and, on each request, the request "
                                "that it extends"))),
    # A subagent's transcript, in the folder of the session that started it: <project>/<session id>/subagents/agent-<agent id>.jsonl
    # (harbor/agents/installed/claude_code.py:1331-1336, which reads it into the trial's trajectory), beside Claude Code's metadata
    # of the subagent (constructed from Claude Code 2.1.322 on macOS; the pinned 2.1.316's own file has not been read).
    FileRule("<trial>/agent/sessions/projects/*/*/subagents/agent-*.jsonl", "jsonl", "a Claude Code subagent transcript "
             "(harbor/agents/installed/claude_code.py:1331-1336)", RUN_KINDS, CLAUDE,
             checks=(Chain("Claude Code writes uuid and parentUuid on each conversation event"),)),
    FileRule("<trial>/agent/sessions/projects/*/*/subagents/agent-*.meta.json", "json", "Claude Code's metadata of one subagent, "
             "beside its transcript", RUN_KINDS, CLAUDE),
    # Claude Code's configuration and state folder is admitted only at the paths that its writers produce:
    # Claude Code's own state (the genuine 1 Nov spike holds .claude.json, .last-cleanup, backups/,
    # plugins/store) and the folders that harbor/agents/installed/claude_code.py:731, 1915, 2152-2159 create.
    *[FileRule(f"<trial>/agent/sessions/{path}", "content", f"{what} ({writer})", RUN_KINDS, CLAUDE,
               binary=path == "skills/**")
      for path, what, writer in (
          (".claude.json", "Claude Code's state file", "claude_code.py:1953 and Claude Code"),
          (".last-cleanup", "Claude Code's last-cleanup stamp", "Claude Code"),
          ("settings.json", "the settings file that Harbor writes", "harbor/agents/installed/claude_code.py:731"),
          ("backups/.claude.json.backup.*", "a backup of the state file", "Claude Code"),
          ("plugins/store/*.json", "the built-in plugin store", "Claude Code"),
          ("debug/*.txt", "Claude Code's debug log", "claude_code.py:2155"),
          ("shell-snapshots/*.sh", "a shell snapshot", "claude_code.py:2156"),
          ("statsig/*", "Claude Code's feature-flag cache", "claude_code.py:2156"),
          ("todos/*.json", "Claude Code's todo list", "claude_code.py:2157"),
          ("skills/**", "the skills that Harbor copies in", "claude_code.py:1895 and 2159"),  # binary: see below
          ("projects/*/memory/**", "the memory files that Harbor copies in", "claude_code.py:1915"))],
    # While its process runs, Claude Code 2.1.316
    # keeps in sessions/sessions/ the process's record, <pid>.json (pid, sessionId, cwd, startedAt, procStart, version, peerProtocol,
    # peerFeatures, kind, entrypoint, pidDomain, asksForConvertedSkills, messagingSocketPath, name, nameSource, nameSince, status,
    # updatedAt, statusUpdatedAt), and the key of its messaging socket, <pid>.<sha256>.key. A clean exit removes both: the folder is
    # empty in every completed Claude Code sample of tests/data/genuine. A killed process leaves them, as the first three Claude Code
    # cancellations show. Only the cancelled kind lists them: a completed run that left them did not exit cleanly, so there they stay
    # a finding. The record is read as a record (registry.sessionId below); the key is a dead local socket's key from a destroyed
    # container, whose content nobody reads. Claude Code ships as a closed bundle, so the line of its writer is UNCHECKED.
    FileRule("<trial>/agent/sessions/sessions/*.json", "json", "the record of Claude Code's live process (CLAUDE_CONFIG_DIR, "
             "harbor/agents/installed/claude_code.py:701), which a killed process leaves", ("cancelled",), CLAUDE),
    FileRule("<trial>/agent/sessions/sessions/*.*.key", "content", "the key of the messaging socket of Claude Code's live process, "
             "which a killed process leaves; the census reads none of its bytes", ("cancelled",), CLAUDE, binary=True),
]

# --- The repeated driver's evidence (tests/test_live_repeated_launches.py) -------------------------------------
FILES += [
    FileRule("evidence/plan.json", "json", "the driver's plan (test_live_repeated_launches.py:101)", DRIVER_R),
    FileRule("evidence/trial-*.json", "json", "one trial's record (test_live_repeated_launches.py:111)", DRIVER_R),
    FileRule("evidence/results.json", "json", "every trial's record (test_live_repeated_launches.py:197)", DRIVER_R),
    FileRule("evidence/verdict.json", "json", "the driver's verdict (test_live_repeated_launches.py:207)", DRIVER_R),
    FileRule("evidence/mcp-stdio.jsonl", "jsonl", "the driver's MCP transcript (mcp_adapter/recording.py)", FRAME_KINDS,
             checks=(Frames("mcp_adapter/recording.py:23 (the SDK's JSON-RPC message, dumped by alias without nulls)",
                            results={"get_trace": (Trajectory, {}), "score_trace": (TraceReport, {})}),)),
    FileRule("evidence/trial-*.stderr.log", "content", "the server's error output for one trial", DRIVER_R),
    # The acceptance driver (tests/test_live_mcp_acceptance.py:44-131, tests/test_mcp_agent_live.py:41-79).
    FileRule("evidence/acceptance.json", "json", "the acceptance driver's record (test_live_mcp_acceptance.py:131)", ACCEPTANCE),
    FileRule("evidence/*.stderr.log", "content", "the server's error output (test_live_mcp_acceptance.py:55; "
             "test_mcp_agent_live.py:47 and 62)", ACCEPTANCE),
]
# Another control's driver writes its own records (tests/test_live_mcp_acceptance.py, test_mcp_agent_live.py,
# test_runtime_exception_control.py, test_live_verifier_failure.py). They are outside the bound (PROTOCOL.md: the 28
# controls remain separate), and no retained archive of them exists to classify their leaves from. They are admitted
# by folder as content; the control's run folder above is censused in full.
DRIVER_CONTENT = ("evidence", "evidence-step-limit", "evidence-claude-turn-limit", "evidence-claude-invalid-model")
FILES += [
    FileRule(f"{folder}/**", "content", "another control's driver evidence: outside the bound, admitted by folder",
             ("completed-control",), unless="<run>") for folder in DRIVER_CONTENT
]
# The verifier-failure driver runs its server on a runs root of its own below the row's runs/ (tests/test_live_verifier_failure.py:
# 106-113), so Harbor writes the run at runs/trace-testbed-failure-control-<uuid>/<run name>/, and once the launch has returned the
# driver copies each run folder of that root, whole, into evidence/failure-control/captures/ (retain_runs, :140-147, shutil.copytree),
# the run that the census reads. The server writes into a run folder only while it launches it, and get_trace and score_trace only
# read it (mcp_adapter/runtime.py:182-191), so the live tree is the retained run, byte for byte.
FILES += [
    FileRule("runs/trace-testbed-failure-control-*/<run_name>/**", "copy", "the verifier-failure driver's live run tree, which "
             "its retain_runs copies whole (tests/test_live_verifier_failure.py:140-147)", ("completed-control",), copy_of="<run>"),
]

# The cancellation and failed-launch controls (tests/test_live_interruption.py, tests/test_failed_launch_retrieval.py)
# keep their identity-bearing evidence in the records parsed below; the rest of their evidence folder is content
# (UNCHECKED: no retained archive of these drivers exists, and the writers' other files are classified from their code).
FILES += [
    FileRule("evidence/native-before-cancel.json", "json", "the native record at the checkpoint "
             "(tests/test_live_interruption.py:170-182)", ("cancelled",), MINI),
    FileRule("evidence/native-after-cancel.json", "json", "the native record after the cancellation "
             "(tests/test_live_interruption.py:264)", ("cancelled",), MINI),
    FileRule("evidence/cancellation.json", "json", "the Claude Code cancellation driver's checkpoint "
             "(the Claude cancellation driver's `_write(evidence / \"cancellation.json\", row)`)", ("cancelled",), CLAUDE),
    FileRule("evidence/retrieval.json", "json", "the failed-launch driver's record of its two refused retrievals "
             "(tests/test_failed_launch_retrieval.py:85)", ("refused",)),
    FileRule("evidence/**", "content", "the rest of a cancellation or failed-launch control's evidence: the transcript's "
             "stderr, the producer's output and the verdict (outside the bound; UNCHECKED beyond the records above)",
             PARTIAL, unless="<run>",
             except_pattern=("evidence/native-before-cancel.json", "evidence/native-after-cancel.json",
                             "evidence/cancellation.json", "evidence/retrieval.json", "evidence/mcp-stdio.jsonl")),
]

_RUN_CONTENT = ("result.task_name", "result.agent_info.name", "result.agent_info.model_info.name")
_BOUND = ("source_identity.sha256-key", "source_identity.repository.commit")
_DRIVER_CONTENT = ("launch.task_id", "launch.model", "launch.agent")


def _with_carriers(rule: FileRule) -> FileRule:
    if rule.carried_by or rule.disposition not in {"content", "bound"}:
        return rule
    if rule.disposition == "bound":
        return replace(rule, carried_by=_BOUND)
    if rule.pattern.split("/")[0] in DRIVER_CONTENT:
        return replace(rule, carried_by=_DRIVER_CONTENT)
    return replace(rule, carried_by=_RUN_CONTENT)


FILES[:] = [_with_carriers(rule) for rule in FILES]

# The files that a writer always writes into the archive of a row that was dispatched, and into that of a completed launch.
# scripts/run_capture_row.py opens pytest.stdout and pytest.stderr for the driver of every row that it dispatches (:228), empty or not.
_ALWAYS_ROW = {"started_at", "finished_at", "pytest.exit", "junit.xml", "pytest.stdout", "pytest.stderr"}
_ALWAYS = {
    "<run>/launch.json", "<run>/score.json",
    "<run>/trajectory.json", "<run>/source_identity.json", "<run>/harbor/config.json", "<run>/harbor/lock.json",
    "<run>/harbor/result.json", "<trial>/config.json", "<trial>/lock.json", "<trial>/result.json",
    "<trial>/agent/trajectory.json", "<trial>/agent/trajectory.harbor.json",
    "<trial>/agent/mini-swe-agent.trajectory.json", "<trial>/agent/sessions/projects/*/*.jsonl",
    "<trial>/agent/claude-code.txt",
}
_ALWAYS_DRIVER = {"evidence/plan.json", "evidence/trial-*.json", "evidence/results.json", "evidence/verdict.json"}
_REQUIRED_IN = {**{pattern: RUN_KINDS for pattern in _ALWAYS_ROW}, **{pattern: COMPLETED for pattern in _ALWAYS},
                **{pattern: DRIVER_R for pattern in _ALWAYS_DRIVER},
                "evidence/mcp-stdio.jsonl": DRIVER_R + ACCEPTANCE, "evidence/acceptance.json": ACCEPTANCE,
                # what a cancelled launch leaves, and what a failed launch records
                "<run>/launch_error.json": PARTIAL, "evidence/native-before-cancel.json": ("cancelled",),
                "evidence/cancellation.json": ("cancelled",), "evidence/retrieval.json": ("refused",)}
_REQUIRED_IN["<trial>/agent/mini-swe-agent.trajectory.json"] = COMPLETED + ("cancelled",)
_REQUIRED_IN["<trial>/agent/sessions/projects/*/*.jsonl"] = COMPLETED + ("cancelled",)
# Harbor 0.25.0 runs each agent's command through `tee` into its console (harbor/agents/installed/mini_swe_agent.py:1016,
# claude_code.py:2216-2217), which creates the file when the command starts: in every launch whose agent ran.
_REQUIRED_IN["<trial>/agent/mini-swe-agent.txt"] = COMPLETED + ("cancelled",)
_REQUIRED_IN["<trial>/agent/claude-code.txt"] = COMPLETED + ("cancelled",)
FILES[:] = [replace(rule, required_in=_REQUIRED_IN[rule.pattern]) if rule.pattern in _REQUIRED_IN else rule
            for rule in FILES]

# --- The entries ----------------------------------------------------------------------------------
CHECKED: list = []
IGNORED: list = []


PARTIAL_WHY = "a control's partial run keeps only what its cancellation or failure left"


PRODUCER_ROOT = "the producer's run folder"   # the folder that the producer's records name, in every record that names it


def _c(name, fact, record, path, expect, writer, *, kind="value", required=True, omitted="", kinds=RUN_KINDS,
       agents=None, nullable=False, each=(), exempt=(), when=(), agree="", waived=()):
    """One checked entry. A required entry on a record that a partial run need not hold is two entries of one name:
    required for the kinds that complete a launch, optional (compared wherever it is present) for the partial kinds."""
    def add(kinds, required, omitted):
        CHECKED.append(Checked(name=name, fact=fact, record=record, path=tuple(path), kind=kind, expect=expect,
                               writer=writer, required=required, omitted=omitted, kinds=kinds, agents=agents,
                               nullable=nullable, each=each, exempt=exempt, when=when, agree=agree, waived=waived))
    partial = tuple(k for k in kinds if k in PARTIAL)
    if required and partial:
        add(tuple(k for k in kinds if k not in PARTIAL), True, omitted)
        add(partial, False, PARTIAL_WHY)
    else:
        add(kinds, required, omitted)


def _i(record, path, reason, carried_by, *, kind="any", kinds=RUN_KINDS, agents=None, when=()):
    IGNORED.append(Ignored(record=record, path=tuple(path), kind=kind, reason=reason, carried_by=tuple(carried_by),
                           kinds=kinds, agents=agents, when=when))


# The archive's own metadata files (scripts/run_capture_row.py main, `fields`).
for _fact, _file in (("commit", "source_commit"), ("run_id", "run_id"), ("task_id", "task_id"), ("agent", "agent"),
                     ("model", "model")):
    _c(f"meta.{_file}", _fact, _file, (), Eq(_fact), "scripts/run_capture_row.py main: `fields` (written from the plan row)",
       kinds=META_KINDS)

# The launch record (mcp_adapter/run_evidence.py:314 format_completed_launch).
for _fact in ("run_id", "task_id", "agent", "model"):
    _c(f"launch.{_fact}", _fact, "<run>/launch.json", (_fact,), Eq(_fact), "mcp_adapter/run_evidence.py:314 format_completed_launch")
_i("<run>/launch.json", ("verifier_output",), "the task verifier's console output (task content)", ("launch.task_id", "result.task_name"))
_i("<run>/launch.json", ("exception_info", REST), "Harbor's recorded exception text (content)", ("launch.task_id", "result.task_name"))
_i("<run>/launch.json", ("artifacts", REST), "files that the task container wrote (task content)", ("launch.task_id", "result.task_name"))

# The snapshot's identity (mcp_adapter/source_snapshot.py _snapshot_source).
_c("source_identity.repository.commit", "commit", "<run>/source_identity.json", ("repository", "commit"), Eq("commit"),
   "mcp_adapter/source_snapshot.py repository_state")
_c("source_identity.sha256-key", "task_id", "<run>/source_identity.json", ("sha256", W), Rx(r"(implementation/.+|task/{task_id}/.+)"),
   "mcp_adapter/source_snapshot.py _snapshot_source: one key per snapshotted file", kind="key")

# --- ATIF: the trace, in every place that holds it ------------------------------------------------
_ATIF_WRITER = {"mini-swe-agent": "harbor/agents/installed/mini_swe_agent.py ATIF converter",
                "claude-code": "harbor/agents/installed/claude_code.py ATIF converter"}


def _atif(label, record, mount, *, kinds=RUN_KINDS, required=True):
    """The checked and ignored entries of one ATIF document that sits at `mount` in `record`."""
    def name(suffix):
        return f"{label}.{suffix}"

    def c(suffix, fact, path, expect, **options):
        _c(name(suffix), fact, record, mount + path, expect, "Harbor 0.25.0 ATIF; see the agent's converter",
           kinds=kinds, required=options.pop("required", required), **options)
    c("agent.name", "agent", ("agent", "name"), Eq("agent"))
    c("agent.version", "agent_version", ("agent", "version"), Eq("agent_version"))
    c("agent.model_name", "agent_model", ("agent", "model_name"), Eq("agent_model"))
    c("session_id", "session_id", ("session_id",), Eq("session_id"))
    c("steps.model_name", "atif_model", ("steps", W, "model_name"), Either(Eq("atif_model"), Notice()), nullable=True, required=False,
      omitted="a step that carries no model call (a system or user step) writes no model_name, or null",
      each=(mount + ("steps", W), "source", "agent"))
    c("agent.extra.agent_config.output_path", "agent",
      ("agent", "extra", "agent_config", "output_path"), Tmpl("/logs/agent/{agent}.trajectory.json"), agents=MINI)
    c("agent.extra.original_format", "format", ("agent", "extra", "original_format"), Eq("format"), agents=MINI)
    c("notes", "agent", ("notes",), Tmpl("Converted from {agent} trajectory format to ATIF"), agents=MINI)
    carriers = tuple(name(suffix) for suffix in ("agent.name", "agent.model_name"))
    for content in (("steps", W, "message"), ("steps", W, "reasoning_content"), ("steps", W, "observation", REST),
                    ("steps", W, "tool_calls", REST)):
        _i(record, mount + content, "the agent's own output (message, reasoning, tool calls and observations)", carriers,
           kinds=kinds)


_atif("trajectory", "<run>/trajectory.json", ())
_c("score.trace_id", "run_id", "<run>/score.json", ("trace_id",), Eq("run_id"), "mcp_adapter/run_evidence.py _retain_trace")
_atif("score.trace", "<run>/score.json", ("trace",))
_atif("agent.trajectory", "<trial>/agent/trajectory.json", ())
_atif("agent.trajectory.harbor", "<trial>/agent/trajectory.harbor.json", ())
# trajectory.harbor.json exists only for Mini (mcp_adapter/locked_agent.py:358).
CHECKED[:] = [replace(entry, agents=MINI) if entry.name.startswith("agent.trajectory.harbor.") else entry
              for entry in CHECKED]
IGNORED[:] = [replace(entry, agents=MINI) if entry.record == "<trial>/agent/trajectory.harbor.json" else entry
              for entry in IGNORED]

# --- Harbor's records -----------------------------------------------------------------------------
_TASK_PATH = r"(.+)/{run_id}/source/task/{task_id}"


def _agent_entries(label, record, base, *, lock=False):
    """The agent block of a TrialConfig, a TrialLock, a JobConfig agent or a JobLock trial."""
    writer = {"config": "harbor/trial/trial.py:1182 and harbor/job.py:1104 (AgentConfig, set by mcp_adapter/task_agents.py)",
              "lock": "harbor/trial/trial.py:1203 and harbor/job.py:1108 (build_trial_lock, build_job_lock)"}["lock" if lock else "config"]
    _c(f"{label}.agent.import_path", "import_path", record, base + ("import_path",), Eq("import_path"), writer)
    _c(f"{label}.agent.model_name", "model", record, base + ("model_name",), Eq("model"), writer)
    _c(f"{label}.agent.kwargs.version", "agent_version", record, base + ("kwargs", "version"), Eq("agent_version"), writer)
    _c(f"{label}.agent.kwargs.durable_module", "run_id", record, base + ("kwargs", "durable_module"),
       Rx(r"(.+)/{run_id}/source/implementation/mcp_adapter/durable_agent.py"),
       "mcp_adapter/runtime.py launch_task (Mini only: run_dir/source/implementation/mcp_adapter/durable_agent.py)", agents=MINI,
       agree=PRODUCER_ROOT)
    _c(f"{label}.agent.kwargs.config_file", "run_id", record, base + ("kwargs", "config_file"),
       Rx(r"(.+)/{run_id}/source/implementation/mcp_adapter/[a-z_]+_frame\.yaml"),
       "mcp_adapter/runtime.py launch_task (Mini only: the frame that the task declares, in the run's own source snapshot)", agents=MINI,
       agree=PRODUCER_ROOT, required=False, omitted="a task that declares no frame keeps mini-swe-agent's default configuration")
    _c(f"{label}.agent.env.ANTHROPIC_DEFAULT_HAIKU_MODEL", "requested", record, base + ("env", "ANTHROPIC_DEFAULT_HAIKU_MODEL"),
       Eq("requested"), "mcp_adapter/task_agents.py:84 claude_code_agent_config", agents=CLAUDE)
    for key in CLAUDE_SUBAGENT_MODEL_KEYS:
        _c(f"{label}.agent.env.{key}", "requested", record, base + ("env", key), Eq("requested"),
           "mcp_adapter/task_agents.py claude_code_agent_config", agents=CLAUDE, required=False,
           omitted="Claude Code captures made before subagent pins do not record this key")


def _task_entries(label, record, base, *, lock=False):
    _c(f"{label}.task.path", "task_id", record, base + ("path",), Rx(_TASK_PATH),
       "mcp_adapter/runtime.py:256 and 272 (the task snapshot that launch_task gives Harbor)", agree=PRODUCER_ROOT)
    if lock:
        _c(f"{label}.task.name", "task_id", record, base + ("name",), Eq("task_id"), "harbor/models/job/lock.py _build_lock_trial_task")
        _c(f"{label}.task.digest", "task_digest", record, base + ("digest",), Eq("task_digest"),
           "harbor/models/job/lock.py _build_lock_trial_task; harbor/publisher/packager.py compute_content_hash")


# The job: config.json (harbor/job.py:1104), lock.json (1108) and result.json (1109).
_c("job.config.jobs_dir", "run_id", "<run>/harbor/config.json", ("jobs_dir",), Rx(r"(.+)/{run_id}"),
   "mcp_adapter/runtime.py launch_task: jobs_dir=run_dir", agree=PRODUCER_ROOT)
_agent_entries("job.config", "<run>/harbor/config.json", ("agents", W))
_task_entries("job.config", "<run>/harbor/config.json", ("tasks", W))
_agent_entries("job.lock", "<run>/harbor/lock.json", ("trials", W, "agent"), lock=True)
_task_entries("job.lock", "<run>/harbor/lock.json", ("trials", W, "task"), lock=True)
_c("job.result.evals-key", "evals_key", "<run>/harbor/result.json", ("stats", "evals", W), Eq("evals_key"),
   "harbor/models/job/result.py:60 format_agent_evals_key", kind="key")
# Each group lists its trials' names: reward_stats by reward key and value (dict[str, dict[float | int, list[str]]],
# harbor/models/job/result.py:20-22, filled at :148-150), exception_stats by exception type (dict[str, list[str]], :23-25,
# filled at :152-155), one level shallower.
_c("job.result.reward_stats", "trial_name", "<run>/harbor/result.json", ("stats", "evals", W, "reward_stats", W, W, W),
   Eq("trial_name"), "harbor/models/job/result.py:20-22 and 148-150", required=False,
   omitted="a trial with no verifier reward adds no entry to this group")
_c("job.result.exception_stats", "trial_name", "<run>/harbor/result.json", ("stats", "evals", W, "exception_stats", W, W),
   Eq("trial_name"), "harbor/models/job/result.py:23-25 and 152-155", required=False,
   omitted="a trial that ends without an exception adds no entry to this group")
# One attempt per trial: Harbor deletes an earlier attempt's trial folder before it retries (harbor/trial/queue.py:200-222), so the
# one trial folder of the run is no proof of one attempt; the job's lock records the retry policy (harbor/job.py:979) and its result
# the retries that ran (harbor/models/job/result.py:34).
_c("job.lock.retry.max_retries", "retries", "<run>/harbor/lock.json", ("retry", "max_retries"), Same("retries"),
   "harbor/job.py:979 build_job_lock (the job's RetryConfig, harbor/models/job/config.py:293)")
_c("job.result.n_retries", "retries", "<run>/harbor/result.json", ("stats", "n_retries"), Same("retries"),
   "harbor/job.py:799 (JobStats.n_retries, harbor/models/job/result.py:34)")

# The trial: config.json (harbor/trial/trial.py:1182), lock.json (1203) and result.json (666).
_c("trial.config.trial_name", "trial_name", "<trial>/config.json", ("trial_name",), Eq("trial_name"), "harbor/models/trial/config.py:585")
_c("trial.config.trials_dir", "run_id", "<trial>/config.json", ("trials_dir",), Rx(r"(.+)/{run_id}/harbor"),
   "mcp_adapter/runtime.py launch_task: jobs_dir=run_dir, job_name harbor", agree=PRODUCER_ROOT)
_agent_entries("trial.config", "<trial>/config.json", ("agent",))
_task_entries("trial.config", "<trial>/config.json", ("task",))
_agent_entries("trial.lock", "<trial>/lock.json", ("agent",), lock=True)
_task_entries("trial.lock", "<trial>/lock.json", ("task",), lock=True)
_RESULT = "harbor/trial/trial.py:1182-1193 _init_result"
_c("result.task_name", "task_id", "<trial>/result.json", ("task_name",), Eq("task_id"), _RESULT)
_c("result.task_id.path", "task_id", "<trial>/result.json", ("task_id", "path"), Rx(_TASK_PATH), _RESULT, agree=PRODUCER_ROOT)
_c("result.trial_name", "trial_name", "<trial>/result.json", ("trial_name",), Eq("trial_name"), _RESULT)
_c("result.trial_uri", "trial_name", "<trial>/result.json", ("trial_uri",), Rx(r"file://(.+)/{run_id}/harbor/{trial_name}"),
   "harbor/trial/trial.py:1193 (trial_dir.resolve().as_uri())", agree=PRODUCER_ROOT)
_c("result.task_checksum", "task_checksum", "<trial>/result.json", ("task_checksum",), Eq("task_checksum"),
   "harbor/trial/trial.py:1190 (Task.checksum)")
_c("result.config.trial_name", "trial_name", "<trial>/result.json", ("config", "trial_name"), Eq("trial_name"), _RESULT)
_c("result.config.trials_dir", "run_id", "<trial>/result.json", ("config", "trials_dir"), Rx(r"(.+)/{run_id}/harbor"), _RESULT,
   agree=PRODUCER_ROOT)
_agent_entries("result.config", "<trial>/result.json", ("config", "agent"))
_task_entries("result.config", "<trial>/result.json", ("config", "task"))
_c("result.agent_info.name", "agent", "<trial>/result.json", ("agent_info", "name"), Eq("agent"), "harbor/agents/base.py:634 to_agent_info")
_c("result.agent_info.version", "agent_version", "<trial>/result.json", ("agent_info", "version"), Eq("agent_version"),
   "harbor/agents/base.py:634 to_agent_info")
_c("result.agent_info.model_info.name", "harbor_model", "<trial>/result.json", ("agent_info", "model_info", "name"), Eq("harbor_model"),
   "harbor/agents/base.py:634 to_agent_info; harbor/agents/agent_auth_resolution.py:320 parse_model_name")
_c("result.agent_info.model_info.provider", "provider", "<trial>/result.json", ("agent_info", "model_info", "provider"), Same("provider"),
   "harbor/agents/base.py:634 to_agent_info (null for Claude Code: mcp_adapter/task_agents.py CLAUDE_CODE.provider)")
_c("result.agent_result.model_usage", "atif_model", "<trial>/result.json", ("agent_result", "model_usage", W),
   Either(Eq("atif_model"), Notice()),
   "harbor/trial/trial.py:1170; harbor/utils/trajectory_utils.py:16-48 compute_model_usage", kind="key", required=False,
   omitted="an agent that made no model call has an empty model_usage")
for _group in ("exception_info", "verifier_result", "agent_execution", "verifier", "step_results"):
    _i("<trial>/result.json", (_group, REST), "Harbor's recorded exception, verifier and phase records (content and timing)",
       ("result.task_name", "result.trial_name"))

# The network preflight of the agent container (mcp_adapter/locked_agent.py run_network_guard): the host is that of the region
# that F's plan registers.
_c("imds_guard.bedrock_host", "bedrock_host", "<trial>/agent/imds-guard.json", ("bedrock_host",), Eq("bedrock_host"),
   "mcp_adapter/locked_agent.py run_network_guard: bedrock_runtime_host of the plan's region", required=False,
   omitted="the guard writes the host after it finds the region's endpoint, and a guard that fails before then leaves it out")

# The image lookup of the agent container (mcp_adapter/image_identity.py): where no container of the trial's compose project runs
# (a cancelled trial whose container is gone, a failed launch that never started one), the testbed records its own LookupError
# (:44-48, written at :86), which names the project that Harbor derives from the trial name (:35; harbor/environments/docker/
# docker.py:94) and Harbor's main service (harbor.constants.MAIN_SERVICE_NAME).
_c("images.agent.unavailable", "compose_project", "<run>/images.json", ("agent", "unavailable"),
   Rx(r"LookupError: (?:no container|\d+ containers) of compose project {compose_project} runs the "
      + re.escape(MAIN_SERVICE_NAME) + " service"),
   "mcp_adapter/image_identity.py:44-48 and :86", required=False,
   omitted="the identity of the agent container resolved, so the record names its image")

# Mini SWE-Agent's own record, in the run's trial folder and, for the cancellation control, at the checkpoint.
_MINI_NATIVE = "<trial>/agent/mini-swe-agent.trajectory.json"


def _mini_native(label, record, kinds, *, required=True):
    def c(suffix, fact, path, expect, writer, **options):
        _c(f"{label}.{suffix}", fact, record, path, expect, writer, agents=MINI, kinds=kinds, **options)
    c("trajectory_format", "format", ("trajectory_format",), Eq("format"), "mini-swe-agent 2.4.6 (its record's format)")
    c("mini_version", "agent_version", ("info", "mini_version"), Eq("agent_version"), "mini-swe-agent 2.4.6")
    c("model_name", "model", ("info", "config", "model", "model_name"), Eq("model"),
      "mini-swe-agent 2.4.6 (the model name that Harbor passes)")
    c("reasoning_effort", "native_effort", ("info", "config", "model", "model_kwargs", "reasoning_effort"),
      Eq("native_effort"), "Mini SWE-Agent's saved LiteLLM options")
    # The class that the testbed selects (mcp_adapter/locked_agent.py DURABLE_AGENT_CLASS), as mini-swe-agent 2.4.6
    # serialises it (minisweagent/agents/default.py:159-180; mcp_adapter/durable_agent.py:36-46 keeps that serialisation).
    c("agent_type", "agent_class", ("info", "config", "agent_type"), Eq("agent_class"),
      "mini-swe-agent 2.4.6 minisweagent/agents/default.py:159-180; mcp_adapter/locked_agent.py:49 DURABLE_AGENT_CLASS")
    c("model_type", "model_type", ("info", "config", "model_type"), Eq("model_type"),
      "mini-swe-agent 2.4.6 minisweagent/agents/default.py:159-180 (the model class that it selects), as all 16 retained captures show")
    c("environment_type", "environment_type", ("info", "config", "environment_type"), Eq("environment_type"),
      "mini-swe-agent 2.4.6 minisweagent/agents/default.py:159-180 (the environment class that it selects), as all 16 retained captures show")
    c("session_header", "session_id", ("info", "config", "model", "model_kwargs", "extra_headers", "X-Session-ID"),
      Eq("session_id"), "harbor/agents/installed/mini_swe_agent.py:937-945 (the session id header) and harbor/trial/trial.py:1338")
    c("output_path", "agent", ("info", "config", "agent", "output_path"), Tmpl("/logs/agent/{agent}.trajectory.json"),
      "mini-swe-agent 2.4.6; harbor/agents/installed/mini_swe_agent.py")
    c("response_model", "answered", ("messages", W, "extra", "response", "model"), Eq("answered"),
      "the provider's response, which mini-swe-agent copies", required=False,
      omitted="a model that no provider answers (the unavailable-model control) leaves no assistant message",
      each=(("messages", W), "role", "assistant"))
    _i(record, ("messages", W, "content", REST), "the agent's messages (content)", (f"{label}.model_name",), agents=MINI, kinds=kinds)
    _i(record, ("messages", W, "extra", "actions", REST), "the agent's actions (content)", (f"{label}.model_name",),
       agents=MINI, kinds=kinds)
    # The same words again: the thoughts of a model that shows them, the commands as the provider returned them, and a command's
    # output before mini-swe-agent formats it. LiteLLM keeps the first two in the message and in the provider's response.
    for place in (("messages", W), ("messages", W, "extra", "response", "choices", W, "message")):
        for words in (("reasoning_content",), ("thinking_blocks", REST), ("provider_specific_fields", "reasoningContentBlocks", REST),
                      ("tool_calls", W, "function", "arguments")):
            _i(record, place + words, "the agent's thoughts and commands (content)", (f"{label}.model_name",), agents=MINI, kinds=kinds)
    for words in (("extra", "response", "choices", W, "message", "content"), ("extra", "raw_output")):
        _i(record, ("messages", W) + words, "the agent's text or a command's output (content)", (f"{label}.model_name",),
           agents=MINI, kinds=kinds)
    # The exit message after an uncaught exception holds the exception's own text and traceback (minisweagent/agents/default.py:74-86,
    # handle_uncaught_exception, `exception_str` and `traceback`): the agent's error text, as its `content` is.
    for error in ("exception_str", "traceback"):
        _i(record, ("messages", W, "extra", error), "the agent's own error text after an uncaught exception (content)",
           (f"{label}.model_name",), agents=MINI, kinds=kinds)
    # Bedrock's Converse API names each tool call with a random identifier, which mini-swe-agent copies into the call, its result and
    # the provider's response. No fact of the row is read from it.
    for identifier in (("messages", W, "tool_call_id"), ("messages", W, "tool_calls", W, "id"),
                       ("messages", W, "extra", "response", "choices", W, "message", "tool_calls", W, "id")):
        _i(record, identifier, "the provider's random identifier of a tool call", (f"{label}.model_name",), agents=MINI, kinds=kinds)


_mini_native("mini.native", _MINI_NATIVE, RUN_KINDS)
for _checkpoint in ("native-before-cancel", "native-after-cancel"):
    _mini_native(f"mini.{_checkpoint}", f"evidence/{_checkpoint}.json", ("cancelled",))
# The Claude Code cancellation driver's checkpoint, and the failed-launch driver's retrieval record.
_c("cancellation.run_id", "run_id", "evidence/cancellation.json", ("run_id",), Eq("run_id"),
   "the Claude Code cancellation driver's `_write(evidence / \"cancellation.json\", row)`", agents=CLAUDE, kinds=("cancelled",))
# The driver copies the provider's random tool-call identifiers into this checkpoint: the MCP calls and the checkpoint's lists, and
# the trace and the score's trace, in the call, its result's source and Claude Code's raw tool result. No fact of the row is read
# from them, and a random identifier holds a registry name's letters by chance. The first three Claude Code cancellations'
# checkpoints have zero searched identifiers per draw.
for _path in (("capture", "mcp_calls", W, "call_id"), ("checkpoint_completed_calls", W), ("checkpoint_mcp_calls", W),
              *[mount + ("steps", W) + leaf for mount in (("trace",), ("score", "trace")) for leaf in (
                  ("tool_calls", W, "tool_call_id"), ("observation", "results", W, "source_call_id"),
                  ("observation", "results", W, "extra", "tool_result_metadata", "raw_tool_result", "tool_use_id"))]):
    _i("evidence/cancellation.json", _path, "the provider's random identifier of a tool call, which the cancellation driver copies "
       "from the trace (content)", ("cancellation.run_id",), agents=CLAUDE, kinds=("cancelled",))
_c("retrieval.captured_run_id", "run_id", "evidence/retrieval.json", ("captured_run_id",), Eq("run_id"),
   "tests/test_failed_launch_retrieval.py:85", kinds=("refused",))
# The driver's inventory of the run folder before and after the two retrievals (tests/test_failed_launch_retrieval.py:139-141, recorded
# at :141 and :151): each key is the path of one file below the run folder, so it names a file that the archive's run folder holds.
for _phase in ("source_hashes_before", "source_hashes_after"):
    _c(f"retrieval.{_phase}", "run_files", "evidence/retrieval.json", (_phase, W), OneOf("run_files"),
       "tests/test_failed_launch_retrieval.py:139-141 inventory()", kind="key", kinds=("refused",))
_i("evidence/retrieval.json", ("responses", REST), "the two refusals' error text, which names the run (content)",
   ("retrieval.captured_run_id",), kinds=("refused",))
_i("evidence/retrieval.json", ("requests", REST), "the retrieval requests (content)", ("retrieval.captured_run_id",), kinds=("refused",))

# The launch that did not complete: launch_error.json (mcp_adapter/run_evidence.py:288 for a cancellation; the failure
# record of a failed launch). A cancellation names its task and model; a failed launch's record names the run.
_c("launch_error.run_id", "run_id", "<run>/launch_error.json", ("run_id",), Eq("run_id"), "mcp_adapter/run_evidence.py:288",
   kinds=PARTIAL)
for _fact in ("task_id", "model"):
    _c(f"launch_error.{_fact}", _fact, "<run>/launch_error.json", (_fact,), Eq(_fact), "mcp_adapter/run_evidence.py:288",
       kinds=("cancelled",))
    _c(f"launch_error.{_fact}.refused", _fact, "<run>/launch_error.json", (_fact,), Eq(_fact),
       "the failure record of a failed launch", kinds=("refused",), required=False,
       omitted="a failed launch's record may name only the run")
_i("<run>/launch_error.json", ("exception_info", REST), "Harbor's recorded exception (content)", ("launch_error.run_id",), kinds=PARTIAL)
_i("<run>/launch_error.json", ("sub_exceptions", REST), "the failure's recorded sub-exceptions (content)", ("launch_error.run_id",), kinds=PARTIAL)
_i("<run>/launch_error.json", ("error_type",), "the exception's class name (content)", ("launch_error.run_id",), kinds=PARTIAL)

# Claude Code's console, which Harbor tees from the CLI's stream-json (harbor/agents/installed/claude_code.py:2205-2219):
# the initialisation event names the model that was requested, each assistant event the model that answered, and the
# result event the usage by model with the canonical model of each.
_CONSOLE = "<trial>/agent/claude-code.txt"
_CONSOLE_WRITER = "harbor/agents/installed/claude_code.py:2205-2219 (Claude Code's stream-json events)"
_c("console.init.model", "requested", _CONSOLE, (W, "model"), Eq("requested"), _CONSOLE_WRITER, agents=CLAUDE,
   each=((W,), "subtype", "init"))
_c("console.init.claude_code_version", "agent_version", _CONSOLE, (W, "claude_code_version"), Eq("agent_version"),
   _CONSOLE_WRITER, agents=CLAUDE, each=((W,), "subtype", "init"))
_c("console.session_id", "session_id", _CONSOLE, (W, "session_id"), Eq("session_id"), _CONSOLE_WRITER, agents=CLAUDE)
_c("console.assistant.model", "answered", _CONSOLE, (W, "message", "model"), Synthetic("answered", "requested", CONSOLE_NOTICE),
   _CONSOLE_WRITER, agents=CLAUDE, each=((W,), "type", "assistant"))
# Claude Code 2.1.316 writes `modelUsage: {}` on the result event when no model answered (the unavailable-model control C026,
# claude-code.txt line 3), so for the row whose model id does not exist (its answer is Claude Code's own `<synthetic>` reply) a
# result event need not name a model; a model that it names is still compared.
_c("console.result.modelUsage", "requested", _CONSOLE, (W, "modelUsage", W), Eq("requested"), _CONSOLE_WRITER, agents=CLAUDE,
   kind="key", each=((W,), "type", "result"), waived=("answered", "<synthetic>"))
_c("console.result.canonicalModel", "answered", _CONSOLE, (W, "modelUsage", W, "canonicalModel"), Eq("answered"),
   _CONSOLE_WRITER, agents=CLAUDE, required=False, omitted="a model usage entry that names no canonical model")
_c("console.result.model_usage_since_last_result", "requested", _CONSOLE, (W, "model_usage_since_last_result", W), Eq("requested"),
   _CONSOLE_WRITER, agents=CLAUDE, kind="key", required=False,
   omitted="a result event that reports no usage since the last result")
_c("console.result.model_usage_since_last_result.canonicalModel", "answered", _CONSOLE,
   (W, "model_usage_since_last_result", W, "canonicalModel"), Eq("answered"), _CONSOLE_WRITER, agents=CLAUDE, required=False,
   omitted="a model usage entry that names no canonical model")

# What the console carries besides those facts is agent and task content, or Claude Code's own listing of its tools, skills
# and agents: the agent's messages with their thinking and its signature, the tool results, the final answer, and the
# initialisation event's lists (harbor/agents/installed/claude_code.py:2205-2219; the retained consoles show each). A random
# signature can hold the letters of an agent name, so these leaves are classified, not searched.
_CONSOLE_CARRIERS = ("console.init.model", "console.assistant.model")
for _content, _reason in (
        (("message", "content", REST), "the agent's messages: its text, thinking with the thinking's signature, tool calls and tool results (content)"),
        (("tool_use_result", REST), "the result of a tool call (content)"),
        (("tool_result_meta", REST), "the metadata of a tool result (content)"),
        (("tool_use_meta", REST), "the metadata of a tool call (content)"),
        (("message", "id"), "the provider's random message identifier (no fact of the row is read from it)"),
        (("request_id",), "the provider's random request identifier (same reason)"),
        (("result",), "the agent's final answer on the result event (content)"),
        (("permission_denials", REST), "the tool calls that Claude Code's permission mode refused (content)"),
        (("tools", REST), "the tools that Claude Code offers (its own listing)"),
        (("slash_commands", REST), "Claude Code's slash commands (its own listing)"),
        (("skills", REST), "Claude Code's skills (its own listing)"),
        (("agents", REST), "Claude Code's subagent types (its own listing)"),
        (("plugins", REST), "Claude Code's built-in plugins (its own listing)"),
        (("mcp_servers", REST), "the MCP servers that the task registers (the task's content)"),
        (("memory_paths", REST), "Claude Code's memory folders (its own listing)")):
    _i(_CONSOLE, (W,) + _content, _reason, _CONSOLE_CARRIERS, agents=CLAUDE)

for _key in ("modelUsage", "model_usage_since_last_result"):
    _c(f"console.result.{_key}.provider", "console_provider", _CONSOLE, (W, _key, W, "provider"), Eq("console_provider"),
       _CONSOLE_WRITER + ": Claude Code's provider label of the Bedrock mode, as the retained consoles show", agents=CLAUDE,
       required=False, omitted="a model usage entry that names no provider (an empty usage map has no entry)")

# Claude Code's own session record (CLAUDE_CONFIG_DIR, harbor/agents/installed/claude_code.py:701).
_SESSION = "<trial>/agent/sessions/projects/*/*.jsonl"
_SUBAGENT = "<trial>/agent/sessions/projects/*/*/subagents/agent-*.jsonl"


def _session(label, record, *, required, kinds, why=""):
    def c(suffix, fact, path, expect, writer, **options):
        wanted = options.pop("required", required)
        if not wanted:
            options.setdefault("omitted", why)
        _c(f"{label}.{suffix}", fact, record, (W,) + path, expect, writer, agents=CLAUDE, kinds=kinds,
           required=wanted, **options)
    c("sessionId", "session_id", ("sessionId",), Eq("session_id"), "Claude Code: every event carries the session id")
    c("session_id", "session_id", ("session_id",), Eq("session_id"), "Claude Code: an event that it writes itself (an API error notice) "
      "repeats the session id under this second name", required=False,
      omitted="only an event that Claude Code writes itself (an API error notice) carries it")
    c("version", "agent_version", ("version",), Eq("agent_version"), "Claude Code: the CLI version on an event", required=False,
      omitted="an event type that Claude Code writes without a version (queue operations, the last prompt)")
    c("message.model", "answered", ("message", "model"), Synthetic("answered", "requested"),
      "Claude Code: an assistant event's answering model; <synthetic> on an event that it writes itself",
      each=((W,), "type", "assistant"))
    c("requestedModel", "requested", ("requestedModel",), Eq("requested"), "Claude Code: an assistant event's request", required=False,
      omitted="an assistant event that Claude Code writes itself carries no request",
      each=((W,), "type", "assistant"), exempt=(("message", "model"), "<synthetic>"))
    c("params.model", "requested", ("params", "model"), Eq("requested"),
      "Claude Code: an api-request event (a row holds at least one: its model was asked)", each=((W,), "type", "api-request"),
      **({} if required else {"omitted": why}))
    c("assistant.effort", "native_effort", ("effort",), Eq("native_effort"),
      "Claude Code's effective effort on an assistant event", each=((W,), "type", "assistant"),
      exempt=(("message", "model"), "<synthetic>"))
    c("params.output_config.effort", "native_effort", ("params", "output_config", "effort"),
      Eq("native_effort"), "Claude Code's recorded API request effort", each=((W,), "type", "api-request"))
    c("attachment.identity.modelId", "requested", ("attachment", "identity", "modelId"), Eq("requested"),
      "Claude Code: a model ID recorded in an identity attachment", required=False,
      omitted="the API request records the profile whether or not the CLI writes a model attachment")
    c("modelUsage", "requested", ("modelUsage", W), Eq("requested"), "Claude Code: the cost-state event's modelUsage",
      kind="key", **({} if required else {"omitted": why}))
    carriers = (f"{label}.requestedModel", f"{label}.attachment.identity.modelId", "launch.agent", "result.agent_info.name")
    for content, reason in (
            (("message", "content", REST), "the conversation's messages, tool calls and tool results (content)"),
            (("toolUseResult", REST), "a tool's result (content)"),
            (("shape", REST), "the shape of a request: its system prompt and tools (content)"),
            (("attachment", "pr"), "Claude Code's pull-request attribution line (content)"),
            (("attachment", "systemPrompt", REST), "Claude Code's system prompt (content)"),
            (("params", "betas", REST), "the API beta flags that Claude Code sends: named for the product, not for the row's agent"),
            # Random identifiers that Anthropic's API and Claude Code generate. No fact of the row is read from them.
            (("message", "id"), "the provider's random message identifier"),
            (("requestId",), "the provider's random request identifier"),
            (("requestRef",), "the reference to a request's random identifier"),
            (("id",), "an api-request event's random identifier")):
        _i(record, (W,) + content, reason, carriers, agents=CLAUDE, kinds=kinds)
    _i(record, (W, "rendered", REST), "the rendered prompts and attachments (content)", carriers,
       agents=CLAUDE, kinds=kinds)
    _i(record, (W, "attachment", "text"), "the text of prompt attachments (content)", carriers,
       agents=CLAUDE, kinds=kinds)


_session("session", _SESSION, required=True, kinds=FRAME_KINDS)
_session("session.control", _SESSION, required=False, kinds=("completed-control",),
         why="a control that Claude Code ends with its own error reply (the unavailable-model control) may write no such event")
_session("subagent", _SUBAGENT, required=False, kinds=RUN_KINDS,
         why="Claude Code writes a subagent transcript only when its agent starts a subagent")

# Claude Code's live-session registry record names the session of its process, which is the row's session.
_c("registry.sessionId", "session_id", "<trial>/agent/sessions/sessions/*.json", ("sessionId",), Eq("session_id"),
   "Claude Code: the live-session registry record of the row's process (a closed bundle: the line of its writer is UNCHECKED)",
   agents=CLAUDE, kinds=("cancelled",), required=False,
   omitted="a clean exit removes the registry record, and only a killed process leaves it")

# --- The repeated driver's evidence (tests/test_live_repeated_launches.py) --------------------------------
_D = "tests/test_live_repeated_launches.py"
_c("driver.plan.model", "model", "evidence/plan.json", ("model",), Eq("model"), f"{_D}:101", kinds=DRIVER_R)
_c("driver.plan.task_id", "task_id", "evidence/plan.json", ("trials", W, "task_id"), Eq("task_id"), f"{_D}:101", kinds=DRIVER_R)


def _row(label, record, row):
    """The entries of one trial record, whose row sits at `row` in `record` (trial-NN.json: (); results.json:
    ("trials", 0), because the plan gives each row one trial)."""
    def c(suffix, fact, path, expect, writer, **options):
        _c(f"{label}.{suffix}", fact, record, row + path, expect, writer, kinds=DRIVER_R, **options)
    c("task_id", "task_id", ("task_id",), Eq("task_id"), f"{_D}:111")
    c("model", "model", ("model",), Eq("model"), f"{_D}:111")
    c("run_id", "run_id", ("run_id",), Eq("run_id"), f"{_D}:111")
    c("new_run_directories", "run_id", ("new_run_directories", W), Eq("run_id"), f"{_D}:131-134")
    c("source_identity_path", "run_id", ("source_identity_path",), Rx(r"(.+)/{run_id}/source_identity.json"), f"{_D}:171",
      agree=PRODUCER_ROOT)
    c("native_comparison.agent", "agent", ("native_comparison", "agent"), Eq("agent"), "mcp_adapter/capture_validation.py validate_capture")
    _i(record, row + ("native_comparison", "mcp_calls", W, "call_id"), "the provider's random identifier of a tool call, which the "
       "native comparison copies (mcp_adapter/capture_validation.py); no fact of the row is read from it",
       (f"{label}.native_comparison.agent",), kinds=DRIVER_R)
    for phase in ("source_before", "source_after"):
        c(phase, "inventory", (phase, W), OneOf("inventory"), f"{_D}:60-71 _source_inventory", kind="key")
    # The server's responses, which the driver stores: each is an MCP result, and its text is its JSON rendering.
    for response, structured in (("catalogue_response", None), ("launch_response", None), ("get_trace_response", None),
                                 ("score_trace_response", None)):
        base = row + (response,)
        _c(f"{label}.{response}.text", "task_id", record, base + ("content", W, "text"), Mirror(base + ("structuredContent",)),
           "the MCP server renders structuredContent as the text content", kinds=DRIVER_R)
    c("catalogue_response.tasks", "catalogue", ("catalogue_response", "structuredContent", "tasks"), Whole("catalogue_tasks"),
      "mcp_adapter/runtime.py:154 list_tasks")
    for fact in ("run_id", "task_id", "model"):
        c(f"launch_response.{fact}", fact, ("launch_response", "structuredContent", fact), Eq(fact), "mcp_adapter/run_evidence.py:314")
    c("launch_response.agent", "agent", ("launch_response", "structuredContent", "agent"), Eq("agent"), "mcp_adapter/run_evidence.py:314")
    for suffix, mount in (("retrieval.trace", ("retrieval", "trace")), ("retrieval.score.trace", ("retrieval", "score", "trace")),
                          ("saved_score.trace", ("saved_score", "trace")),
                          ("get_trace_response", ("get_trace_response", "structuredContent")),
                          ("score_trace_response.trace", ("score_trace_response", "structuredContent", "trace"))):
        _atif(f"{label}.{suffix}", record, row + mount, kinds=DRIVER_R)
    for suffix, path in (("retrieval.score.trace_id", ("retrieval", "score", "trace_id")), ("saved_score.trace_id", ("saved_score", "trace_id")),
                         ("score_trace_response.trace_id", ("score_trace_response", "structuredContent", "trace_id"))):
        c(suffix, "run_id", path, Eq("run_id"), "mcp_adapter/run_evidence.py _retain_trace")
    for content in (("launch_response", "structuredContent", "verifier_output"),
                    ("launch_response", "structuredContent", "exception_info", REST),
                    ("launch_response", "structuredContent", "artifacts", REST),
                    ("errors", REST)):
        _i(record, row + content, "the trial's error text and the task verifier's output (content)",
           (f"{label}.task_id", f"{label}.launch_response.task_id"), kinds=DRIVER_R)


_row("trial", "evidence/trial-*.json", ())
_row("results", "evidence/results.json", ("trials", 0))
_i("evidence/verdict.json", ("failures", REST), "the failures that the driver lists for a failed case (content)",
   ("trial.task_id",), kinds=DRIVER_R)

# The driver's MCP transcript (mcp_adapter/recording.py): every frame is {direction, message, observed_at, trial}.
_FRAMES = "evidence/mcp-stdio.jsonl"
for _fact in ("run_id", "task_id", "model"):
    _c(f"frames.request.{_fact}", _fact, _FRAMES, (W, "message", "params", "arguments", _fact), Eq(_fact),
       "tests/test_live_repeated_launches.py:117-131 (the arguments of launch_task, get_trace and score_trace)",
       kinds=DRIVER_R, required=True)
    _c(f"frames.request.{_fact}.acceptance", _fact, _FRAMES, (W, "message", "params", "arguments", _fact),
       Either(Eq(_fact), OneOf(f"probe_{_fact}s")),
       "tests/test_live_mcp_acceptance.py:74-90 and tests/test_mcp_agent_live.py:50-62 (the arguments of launch_task, "
       "get_trace and score_trace; the driver also sends fixed values to be refused)", kinds=ACCEPTANCE + ("cancelled",), required=True)
_c("frames.catalogue", "catalogue", _FRAMES, (W, "message", "result", "structuredContent", "tasks"), Whole("catalogue_tasks"),
   "mcp_adapter/runtime.py:154 list_tasks", kinds=FRAME_KINDS)
_c("frames.result.text", "task_id", _FRAMES, (W, "message", "result", "content", W, "text"),
   Mirror(("message", "result", "structuredContent"), error=("message", "result", "isError")), "the MCP server renders structuredContent as the text content", kinds=FRAME_KINDS)
for _fact in ("run_id", "task_id", "model"):
    _c(f"frames.launch.{_fact}", _fact, _FRAMES, (W, "message", "result", "structuredContent", _fact), Eq(_fact),
       "mcp_adapter/run_evidence.py:314 format_completed_launch", kinds=FRAME_KINDS)
_c("frames.launch.agent", "agent", _FRAMES, (W, "message", "result", "structuredContent", "agent"), Either(Eq("agent"), Obj()),
   "mcp_adapter/run_evidence.py:314 (launch_task: the agent's name); get_trace: the ATIF's agent object", kinds=FRAME_KINDS)
_c("frames.score.trace_id", "run_id", _FRAMES, (W, "message", "result", "structuredContent", "trace_id"), Eq("run_id"),
   "mcp_adapter/run_evidence.py _retain_trace", kinds=FRAME_KINDS)
_atif("frames.get_trace", _FRAMES, (W, "message", "result", "structuredContent"), kinds=FRAME_KINDS)
_atif("frames.score_trace", _FRAMES, (W, "message", "result", "structuredContent", "trace"), kinds=FRAME_KINDS)
for _content in (("message", "result", "structuredContent", "verifier_output"),
                 ("message", "result", "structuredContent", "exception_info", REST),
                 ("message", "result", "structuredContent", "artifacts", REST),
                 ("message", "result", "structuredContent", "task_verifier", REST)):
    _i(_FRAMES, (W,) + _content, "the task verifier's output and the exception text (content)", ("frames.launch.task_id",), kinds=FRAME_KINDS)


# The acceptance driver's own record (tests/test_live_mcp_acceptance.py:131, tests/test_mcp_agent_live.py:79).
_ACC = "evidence/acceptance.json"
_ACC_WRITER = "tests/test_live_mcp_acceptance.py:131 and tests/test_mcp_agent_live.py:79"
for _fact in ("run_id", "task_id", "model"):
    _c(f"acceptance.{_fact}", _fact, _ACC, (_fact,), Eq(_fact), _ACC_WRITER, kinds=ACCEPTANCE)
for _fact in ("run_id", "task_id", "agent", "model"):
    _c(f"acceptance.launch.{_fact}", _fact, _ACC, ("launch", _fact), Eq(_fact), "mcp_adapter/run_evidence.py:314 format_completed_launch",
       kinds=ACCEPTANCE)
_c("acceptance.capture.agent", "agent", _ACC, ("capture", "agent"), Eq("agent"), "mcp_adapter/capture_validation.py validate_capture",
   kinds=ACCEPTANCE, required=False, omitted="only the Claude Code driver records its capture report")
_c("acceptance.score.trace_id", "run_id", _ACC, ("score", "trace_id"), Eq("run_id"), "mcp_adapter/run_evidence.py _retain_trace",
   kinds=ACCEPTANCE)
_atif("acceptance.score.trace", _ACC, ("score", "trace"), kinds=ACCEPTANCE)
for _content in (("launch", "verifier_output"), ("launch", "exception_info", REST), ("launch", "artifacts", REST),
                 ("score", "task_verifier", REST), ("capture", "mcp_calls", REST), ("capture", "unpaired_results", REST)):
    _i(_ACC, _content, "the task verifier's output and the agent's tool calls (content)", ("acceptance.task_id", "acceptance.launch.task_id"),
       kinds=ACCEPTANCE)
