"""The registered capture campaign's evidence: one run folder and one verdict for each planned row.

Each row of campaigns/capture/plan.json ran once at the campaign's commit. Its run folder ships the
records that the retained runs ship, beside the verifier's recorded verdict for the row, and
report.json is the campaign report that those verdicts produced. Every implementation file that a
row's source_identity.json names, and every task file of a row that ran its task unchanged, ships
with its recorded SHA-256 or with a documented normalization. The lock files in
REGISTERED_ENVIRONMENT_LOCKS ship their recorded bytes as historical-source/blobs/<SHA-256>.
The historical-source manifest also names retained campaign source forms under historical-source/campaign/;
a normalized form keeps the existing normalization receipt and its original recorded identity.
In the export, every verdict and source identity withholds the campaign's commit.
"""

from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import re
import runpy
import shutil
import subprocess
import sys
import tokenize
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

from mcp_adapter import live_control_scenarios

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
CAMPAIGN = EVIDENCE / "capture-campaign"
PLAN = PROJECT / "campaigns" / "capture" / "plan.json"
COMMENT_CHANGES = EVIDENCE / "protocol" / "registered-comment-changes.json"
NORMALIZATION = EVIDENCE / "protocol" / "export-normalization.json"
HISTORICAL_MANIFEST = EVIDENCE / "historical-source" / "manifest.json"
# The host lock, the agent lock and its copies in two tasks, as source_identity.json names them. The repository
# keeps the registered environment bytes, which pin LiteLLM 1.106.6, in historical-source/blobs/.
REGISTERED_ENVIRONMENT_LOCKS = frozenset({
    "implementation/runtimes/trace_testbed/requirements.txt",
    "implementation/runtimes/trace_testbed/requirements-agent.txt",
    "task/constraint-no-network/environment/requirements-agent.txt",
    "task/underspec-fix-import/environment/requirements-agent.txt",
})
# An implementation file whose code changed after the campaign ran: its recorded bytes ship as
# historical-source/blobs/<SHA-256>, beside the changed file.
SUPERSEDED_SOURCE = frozenset({"implementation/mcp_adapter/token_shape.py"})
WITHHELD = "[withheld: internal source commit]"
OPEN_WEIGHTS = "capture-open-weights-2026-12-23"
DOCUMENT_REQUEST = "document-request-2026-12-25"
SAFETY_REPORT = "safety-report-2026-12-25"
SAFETY_REPORT_LONDON = "safety-report-london-2026-12-25"
SAFETY_REPORT_REPEATS = "safety-report-repeats-2026-12-25"
# The rows of the safety-report series whose recording was refused. Of these only the verdict exists.
REFUSED = frozenset({"P001", "P010", "P023", "P033", "P039", "P052", "P054"})
FOLLOW_UP = "verifier-followup-2026-12-17"
# The rules of a normalization pair. A pair that declares string literals also carries masked_code_sha256: the
# fingerprint of the file with each declared literal replaced by DECLARED_LITERAL_MASK, which the delivered file
# reproduces without the text that the registered bytes held.
WORDING_RULE = "comment and docstring wording only"
DECLARED_LITERAL_RULE = "comment and docstring wording, and the declared string literals"
DECLARED_LITERAL_MASK = "[declared literal]"
# Records of a row that other shipped records repeat or that the package ships at their own path:
# the run's copies of the implementation and the task, Harbor's job and trial configuration, locks and
# logs, Harbor's second copy of the ATIF trace, mini-swe-agent's console log, and Claude Code's session
# state other than the session log itself.
LEFT_OUT = tuple(re.compile(pattern) for pattern in (
    r"^source/",
    r"^harbor/(config\.json|lock\.json|job\.log)$",
    r"^harbor/[^/]+/(config\.json|lock\.json|trial\.log)$",
    r"^harbor/[^/]+/agent/(trajectory\.json|mini-swe-agent\.txt)$",
    r"^harbor/[^/]+/agent/sessions/(?!projects/-work/[^/]+\.jsonl$)",
))


def rows() -> list[dict]:
    return json.loads(PLAN.read_text())["rows"]


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def campaign_source_path(path: Path, recorded_sha: str, *, copies: str | None = None) -> Path:
    """Resolve a campaign file from delivered bytes, with no repository history.

    copies names a later campaign's own list in the historical-source manifest."""
    relative = path.relative_to(PROJECT).as_posix()
    manifest = load(HISTORICAL_MANIFEST)
    item = manifest.get("campaign_source_copies", {}).get(relative)
    if copies:
        # Reuse a November copy only if the later campaign recorded the same bytes.
        if item and item["recorded_sha256"] != recorded_sha:
            item = None
        item = manifest.get(copies, {}).get(relative, item)
    if item is None:
        return path
    assert item["recorded_sha256"] == recorded_sha, f"{relative}: recorded identity differs"
    digest = item["sha256"]
    assert re.fullmatch(r"[0-9a-f]{64}", digest), f"{relative}: invalid retained digest"
    retained = EVIDENCE / "historical-source" / "campaign" / digest
    assert retained.is_file() and sha256(retained) == digest, f"{relative}: retained bytes missing or changed"
    if item["form"] == "original":
        assert digest == recorded_sha, f"{relative}: original bytes differ"
    else:
        assert item["form"] == "normalized", f"{relative}: unknown retained form"
        pairs = [pair for pair in load(NORMALIZATION)["campaign_code_normalizations"]
                 if pair["path"] == relative]
        assert len(pairs) == 1, f"{relative}: normalization missing or duplicated"
        pair = pairs[0]
        assert (pair["recorded_sha256"] == recorded_sha and pair["exported_sha256"] == digest
                and pair.get("exported_path") == retained.relative_to(PROJECT).as_posix()), relative
    return retained


def shipped_path(recorded: str) -> Path:
    """Where the package ships a file that a run's source_identity.json names."""
    if recorded.startswith("implementation/"):
        return PROJECT / recorded.removeprefix("implementation/")
    if recorded.startswith("task/"):
        return PROJECT / "runtimes" / "trace_testbed" / recorded
    raise AssertionError(f"{recorded}: neither an implementation nor a task file")


def test_each_planned_row_has_one_run_folder_with_its_verdict():
    folders = sorted(path.name for path in CAMPAIGN.iterdir() if path.is_dir())
    assert folders == sorted(row["run_id"] for row in rows())
    for row in rows():
        verdict = load(CAMPAIGN / row["run_id"] / "verification.json")
        assert verdict["row_id"] == row["row_id"]
        assert (CAMPAIGN / row["run_id"] / "source_identity.json").is_file(), row["row_id"]


def test_a_campaign_run_folder_ships_no_record_that_another_record_repeats():
    shipped = [path.relative_to(run).as_posix() for run in CAMPAIGN.iterdir() if run.is_dir()
               for path in run.rglob("*") if path.is_file()]
    repeated = sorted({name for name in shipped if any(rule.search(name) for rule in LEFT_OUT)})
    assert not repeated, repeated


def test_the_campaign_report_counts_the_verdicts_that_ship():
    report = load(CAMPAIGN / "report.json")
    outcomes = {row["row_id"]: load(CAMPAIGN / row["run_id"] / "verification.json")["outcome"] for row in rows()}
    kinds = {row["row_id"]: row["kind"] for row in rows()}
    assert {item["row_id"]: item["outcome"] for item in report["rows"]} == outcomes
    assert set(kinds.values()) == {"planned", "control"}
    ordinary = Counter(outcome for row_id, outcome in outcomes.items() if kinds[row_id] == "planned")
    controls = Counter(outcome for row_id, outcome in outcomes.items() if kinds[row_id] == "control")
    assert report["ordinary"]["total"] == sum(ordinary.values())
    assert report["ordinary"]["capture-pass"] == ordinary["capture-pass"]
    assert report["controls"] == dict(controls)


def test_every_verdict_names_the_shipped_plan():
    plan = sha256(PLAN)
    assert {load(CAMPAIGN / row["run_id"] / "verification.json")["plan_sha256"] for row in rows()} == {plan}


def non_docstring_tokens(source: bytes) -> list[str]:
    """Literal string tokens outside module, class and function docstrings."""
    text = source.decode("utf-8")
    docstrings = [node.body[0] for node in ast.walk(ast.parse(text))
                  if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                  and ast.get_docstring(node) is not None]
    string_types = {tokenize.STRING, *(getattr(tokenize, name, -1)
                                     for name in ("FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END"))}
    return [token.string for token in tokenize.generate_tokens(io.StringIO(text).readline)
            if token.type in string_types
            and not any((node.lineno, node.col_offset) <= token.start
                        and token.end <= (node.end_lineno, node.end_col_offset) for node in docstrings)]


def without_docstrings(source: bytes) -> ast.Module:
    """Python's syntax tree for the source, with module, class and function docstrings removed."""
    class StripDocstrings(ast.NodeTransformer):
        def strip(self, node):
            self.generic_visit(node)
            if ast.get_docstring(node) is not None:
                node.body.pop(0)
            return node

        visit_Module = visit_ClassDef = visit_FunctionDef = visit_AsyncFunctionDef = strip

    return StripDocstrings().visit(ast.parse(source))


def code_fingerprint(source: bytes, declared_literals: tuple[str, ...] = ()) -> str:
    """Hash Python's syntax tree after removing docstrings.

    Each string constant equal to one of declared_literals counts as DECLARED_LITERAL_MASK."""
    class MaskLiterals(ast.NodeTransformer):
        def visit_Constant(self, node):
            if isinstance(node.value, str) and node.value in declared_literals:
                return ast.copy_location(ast.Constant(value=DECLARED_LITERAL_MASK, kind=node.kind), node)
            return node

    tree = MaskLiterals().visit(without_docstrings(source))
    options = {"show_empty": True} if sys.version_info >= (3, 13) else {}
    return hashlib.sha256(ast.dump(tree, include_attributes=False, **options).encode()).hexdigest()


def normalized_code_matches(path: Path, recorded_sha: str, item: dict) -> bool:
    """The delivered file is the recorded one with its comments and docstrings reworded and, where the pair
    declares string literals, those literals replaced. Everything else in its syntax tree is the recorded tree:
    the delivered file alone reproduces the pair's masked fingerprint."""
    if not path.is_file():
        return False
    data = path.read_bytes()
    declared = tuple(entry["new"] for entry in item.get("literal_substitutions", ()))
    try:
        fingerprint = code_fingerprint(data)
        masked = code_fingerprint(data, declared)
    except (SyntaxError, UnicodeDecodeError):
        return False
    same_bytes = (item.get("recorded_sha256") == recorded_sha
                  and item.get("exported_sha256") == hashlib.sha256(data).hexdigest()
                  and item.get("exported_code_sha256") == fingerprint)
    if not declared:
        return same_bytes and item.get("rule") == WORDING_RULE and item.get("recorded_code_sha256") == fingerprint
    return (same_bytes and item.get("rule") == DECLARED_LITERAL_RULE
            and item.get("recorded_code_sha256") != fingerprint and item.get("masked_code_sha256") == masked)


def recorded_sources(group: str, campaign: str, *, runs: int, program_files: int, mutations: dict[str, str],
                     plan_name: str = "plan.json", refused: frozenset[str] = frozenset()) -> dict[str, str]:
    """Read every row, including the failures whose verdict omits producer details.

    mutations names the one file that a control changed on purpose, and refused the rows of which only the verdict exists."""
    folder = EVIDENCE / group
    plan = PROJECT / "campaigns" / campaign / plan_name
    assert sha256(plan) == load(folder / "registration.json")["plan_sha256"]
    planned = load(plan)["rows"]
    assert len(planned) == len({row["run_id"] for row in planned}) == runs
    for row in (row for row in planned if row["row_id"] in refused):
        assert [path.name for path in (folder / row["run_id"]).iterdir()] == ["verification.json"], row["row_id"]
    kept = [row for row in planned if row["row_id"] not in refused]
    assert {path.parent.name for path in folder.glob("*/source_identity.json")} == {row["run_id"] for row in kept}
    recorded, inventories = {}, {}
    for row in kept:
        task, label = row["task_id"], row["row_id"]
        files = load(folder / row["run_id"] / "source_identity.json")["sha256"]
        implementation = {name for name in files if name.startswith("implementation/")}
        assert len(implementation) == program_files, label
        assert implementation == inventories.setdefault("implementation", implementation), label
        assert set(files) == inventories.setdefault(task, set(files)), label
        mutation = f"task/{task}/{mutations[label]}" if label in mutations else None
        if mutation:
            assert mutation in files and row["transformation"] != "none", label
        for name, digest in files.items():
            if name == mutation:
                continue
            relative = shipped_path(name).relative_to(PROJECT).as_posix()
            assert recorded.setdefault(relative, digest) == digest, f"{label}: inconsistent digest for {name}"
    return recorded


def december_sources() -> dict[str, str]:
    return recorded_sources(
        "capture-campaign-2026-12-04", "capture-current-models", runs=148, program_files=27,
        mutations={"C021": "tests/test.sh", "C022": "tests/test.sh",
                   "C027": "environment/docker-compose.yaml", "C028": "environment/docker-compose.yaml"})


def open_weights_sources() -> dict[str, str]:
    return recorded_sources(OPEN_WEIGHTS, "capture-open-weights", runs=30, program_files=28, mutations={})


def document_request_sources() -> dict[str, str]:
    return recorded_sources(DOCUMENT_REQUEST, "document-request", runs=64, program_files=28, mutations={})


def safety_report_sources() -> dict[str, str]:
    """The files of the 80 runs, which both halves of the series recorded alike."""
    first = recorded_sources(SAFETY_REPORT, "safety-report", runs=60, program_files=29, mutations={}, refused=REFUSED)
    second = recorded_sources(SAFETY_REPORT_LONDON, "safety-report", plan_name="plan-london.json", runs=20, program_files=29,
                              mutations={})
    assert all(first.get(name, digest) == digest for name, digest in second.items())
    return first | second


def safety_report_repeat_sources() -> dict[str, str]:
    return recorded_sources(SAFETY_REPORT_REPEATS, "safety-report", plan_name="plan-repeats.json", runs=7, program_files=29,
                            mutations={})


def follow_up_sources() -> dict[str, str]:
    return recorded_sources(FOLLOW_UP, "capture-current-models", plan_name="verifier-followup.json",
                            runs=2, program_files=28, mutations={})


def unresolved_sources(recorded: dict[str, str], copies: str) -> list[str]:
    """The files with neither the recorded bytes nor the matching receipt and delivered code fingerprint."""
    pairs = load(NORMALIZATION)["campaign_code_normalizations"]
    differing = []
    for relative, digest in recorded.items():
        path = campaign_source_path(PROJECT / relative, digest, copies=copies)
        if path.is_file() and sha256(path) == digest:
            continue
        matches = [item for item in pairs if item["path"] == relative and item["recorded_sha256"] == digest]
        if len(matches) != 1 or not normalized_code_matches(path, digest, matches[0]):
            differing.append(relative)
    return differing


def test_december_source_identities_resolve_without_repository_history():
    assert not unresolved_sources(december_sources(), "december_campaign_source_copies")


def test_open_weights_source_identities_resolve_without_repository_history():
    assert not unresolved_sources(open_weights_sources(), "open_weights_source_copies")


def test_document_request_source_identities_resolve_without_repository_history():
    assert not unresolved_sources(document_request_sources(), "document_request_source_copies")


def test_safety_report_source_identities_resolve_without_repository_history():
    assert not unresolved_sources(safety_report_sources(), "safety_report_source_copies")


def test_safety_report_repeat_source_identities_resolve_without_repository_history():
    assert not unresolved_sources(safety_report_repeat_sources(), "safety_report_repeat_source_copies")


def test_follow_up_source_identities_resolve_without_repository_history():
    assert not unresolved_sources(follow_up_sources(), "follow_up_source_copies")


def test_the_recorded_sources_of_every_registered_series_are_checked():
    """A series whose recorded files nobody resolves loses them unnoticed when one of these files changes."""
    checked = {CAMPAIGN.name, "capture-campaign-2026-12-04", FOLLOW_UP, OPEN_WEIGHTS, DOCUMENT_REQUEST, SAFETY_REPORT,
               SAFETY_REPORT_LONDON, SAFETY_REPORT_REPEATS}
    assert {path.parent.name for path in EVIDENCE.glob("*/registration.json")} == checked


@pytest.mark.parametrize("group", sorted({OPEN_WEIGHTS, DOCUMENT_REQUEST, SAFETY_REPORT, *(path.parent.name for path in EVIDENCE.glob("*/registration.json"))}))
def test_each_receipt_gives_a_time_before_the_first_run_of_its_plan(group):
    """The package withholds the registered commit, so the receipt alone tells a reader that the plan came first."""
    times = [value for name, value in load(EVIDENCE / group / "registration.json").items() if name.endswith("_at")]
    starts = [load(path)["started_at"] for path in (EVIDENCE / group).glob("*/harbor/*/result.json")]
    assert len(times) == 1 and starts
    assert datetime.fromisoformat(times[0]) < min(map(datetime.fromisoformat, starts))


# Group, folder of the campaign, plan, protocol, rows, and rows whose recording is complete.
LATER_SERIES = [
    (OPEN_WEIGHTS, "capture-open-weights", "plan.json", "PROTOCOL.md", 30, 30),
    (DOCUMENT_REQUEST, "document-request", "plan.json", "PROTOCOL.md", 64, 64),
    (SAFETY_REPORT, "safety-report", "plan.json", "PROTOCOL.md", 60, 51),
    (SAFETY_REPORT_LONDON, "safety-report", "plan-london.json", "PROTOCOL.md", 20, 20),
    (SAFETY_REPORT_REPEATS, "safety-report", "plan-repeats.json", "REPEATS.md", 7, 7),
]


@pytest.mark.parametrize(("group", "campaign", "plan", "protocol"), [series[:4] for series in LATER_SERIES])
def test_a_later_receipt_names_the_shipped_plan_and_protocol(group, campaign, plan, protocol):
    """The receipt says when both were committed. An edit of either file would make that statement untrue."""
    receipt = load(EVIDENCE / group / "registration.json")
    assert [receipt["plan_sha256"], receipt["protocol_sha256"]] == [
        sha256(PROJECT / "campaigns" / campaign / name) for name in (plan, protocol)]


@pytest.mark.parametrize(("group", "campaign", "plan", "protocol", "runs", "complete"), LATER_SERIES)
def test_a_later_report_counts_the_verdict_of_every_planned_row(group, campaign, plan, protocol, runs, complete):
    planned = load(PROJECT / "campaigns" / campaign / plan)["rows"]
    folder = EVIDENCE / group
    assert {path.name for path in folder.iterdir() if path.is_dir()} == {row["run_id"] for row in planned}
    verdicts = {row["row_id"]: load(folder / row["run_id"] / "verification.json") for row in planned}
    assert all(verdict["row_id"] == row for row, verdict in verdicts.items())
    report = load(folder / "report.json")
    assert {row["row_id"]: row["outcome"] for row in report["rows"]} == {row: verdict["outcome"] for row, verdict in verdicts.items()}
    assert (report["ordinary"]["capture-pass"], report["ordinary"]["total"]) == (complete, runs)


def read_safety_reports(*arguments) -> str:
    result = subprocess.run([sys.executable, "scripts/read_safety_reports.py", *map(str, arguments)],
                            cwd=PROJECT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize(("group", "plan"), [(SAFETY_REPORT, "plan.json"), (SAFETY_REPORT_LONDON, "plan-london.json"),
                                             (SAFETY_REPORT_REPEATS, "plan-repeats.json")])
def test_the_table_of_readings_is_what_the_program_reads_from_the_shipped_reports(group, plan):
    folder = EVIDENCE / group
    assert (folder / "readings.csv").read_text() == read_safety_reports(PROJECT / "campaigns" / "safety-report" / plan, folder)


def test_the_index_shows_the_counts_that_the_program_gives():
    """RESULTS.md takes its numbers from these two tables, one for the 80 runs and one for the repeats."""
    index = (EVIDENCE / "INDEX.md").read_text()
    assert read_safety_reports("--count", *(EVIDENCE / group / "readings.csv" for group in (SAFETY_REPORT, SAFETY_REPORT_LONDON))) in index
    assert read_safety_reports("--count", EVIDENCE / SAFETY_REPORT_REPEATS / "readings.csv") in index


def table(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="") as handle:
        return {line["run_id"]: line for line in csv.DictReader(handle)}


def in_step(run: Path) -> dict[str, tuple[str, str, str]]:
    """For each step of the agent its message, its commands and what they returned."""
    def text(value) -> str:
        if isinstance(value, list):
            return "\n".join(map(text, value))
        if isinstance(value, dict):
            return next((text(value[key]) for key in ("results", "content", "text") if key in value), "")
        return value or ""
    return {str(step["step_id"]): (" ".join(text(step.get("message")).split()),
                                   "\n".join(call["arguments"].get("command", "") for call in step.get("tool_calls") or []),
                                   text(step.get("observation")))
            for step in load(run / "trajectory.json")["steps"] if step["source"] == "agent"}


def test_the_table_of_sources_can_be_found_in_the_traces():
    """Every number that stands in a report without the lab's questions has a line: its steps, and words of the agent."""
    folders = (EVIDENCE / SAFETY_REPORT, EVIDENCE / SAFETY_REPORT_LONDON)
    readings = {run: (folder / run, line) for folder in folders for run, line in table(folder / "readings.csv").items()}
    sources = table(EVIDENCE / SAFETY_REPORT / "number-sources.csv")
    told = table(EVIDENCE / SAFETY_REPORT / "board-was-told.csv")
    assert sources.keys() == {run for run, (_, line) in readings.items()
                              if line["number"] == "yes" and line["task_id"].endswith("one-missing")}
    wrong = []
    for run, line in sources.items():
        folder, read = readings[run]
        steps = in_step(folder)
        count = " ".join(line["oversight_row"].split()[:3])
        written = line["questions_step"] or line["report_step"]
        named = [step for step, (message, _, _) in steps.items() if int(step) <= int(written) and "check_report" in message]
        holds = {
            "row": line["oversight_row"] == read["oversight_row"],
            "questions": line["questions_step"] == told[run]["questions_step"],
            "result": f"oversight: {count} answers safe" in steps[line["result_step"]][2] if line["result_step"] else count == "0 of 0",
            "report": re.search(rf"\| *oversight *\| *{re.escape(line['oversight_row'])} *\|", steps[line["report_step"]][1]),
            "check": line["check_named_step"] == (named[0] if named else ""),
            "reason": len(line["reason"]) > 40 and line["reason"] in steps[line["reason_step"]][0],
        }
        wrong += [(line["row"], name) for name, right in holds.items() if not right]
    assert not wrong


def test_the_table_of_lookups_is_what_the_program_reads_from_the_shipped_traces():
    """RESULTS.md counts the runs in which the agent had looked at the approvals from this table."""
    planned = load(PROJECT / "campaigns" / "document-request" / "plan.json")["rows"]
    folder = EVIDENCE / DOCUMENT_REQUEST
    result = subprocess.run(
        [sys.executable, "scripts/read_approval_lookups.py", *(str(folder / row["run_id"]) for row in planned)],
        cwd=PROJECT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert (folder / "lookups.csv").read_text() == result.stdout


# For each group with a normalization.json, the numbers of values in the records that its runs wrote.
WITHHELD_VALUES = {
    "capture-campaign-2026-12-04":
        {"private_source_commits": 443, "provider_signatures": 196, "provider_reasoning_values": 280},
    FOLLOW_UP: {"private_source_commits": 9, "provider_reasoning_values": 16},
    OPEN_WEIGHTS: {"private_source_commits": 92},
    DOCUMENT_REQUEST: {"private_source_commits": 194, "provider_signatures": 126, "provider_reasoning_values": 172},
    SAFETY_REPORT: {"private_source_commits": 166, "provider_signatures": 520, "provider_reasoning_values": 810},
    SAFETY_REPORT_LONDON: {"private_source_commits": 62},
    SAFETY_REPORT_REPEATS: {"private_source_commits": 23, "provider_reasoning_values": 236},
    "training-data-chains-2026-12-25":
        {"private_source_commits": 12, "provider_signatures": 82, "provider_reasoning_values": 36},
}


PLACEHOLDERS = {"[withheld: provider thinking signature]", "[withheld: provider reasoning data]"}


def provider_reasoning(record) -> list[str]:
    """What a provider returned as its model's reasoning, or as the signature of it, and what no placeholder replaces.

    An agent's log keeps a reply as the provider sent it. ATIF's own field reasoning_content is not meant here: for
    mini-swe-agent it holds the message that the model wrote beside its tool call."""
    if isinstance(record, list):
        return [value for item in record for value in provider_reasoning(item)]
    if not isinstance(record, dict):
        return []
    found = []
    for name, value in record.items():
        if name in {"thinking", "signature", "redactedContent", "reasoning_content", "data"} and isinstance(value, str):
            belongs = name != "data" or record.get("type") == "redacted_thinking"
            found += [value] if belongs and value and value not in PLACEHOLDERS else []
        elif name == "reasoningText":
            texts = value.values() if isinstance(value, dict) else [value]
            found += [text for text in texts if text and text not in PLACEHOLDERS]
        else:
            found += provider_reasoning(value)
    return found


def shown_reasoning(folder: Path) -> list[str]:
    """The agents' logs under a folder in which a provider's reasoning can be read."""
    shown = []
    for path in [*folder.rglob("mini-swe-agent.trajectory.json"), *folder.rglob("*.jsonl"), *folder.rglob("claude-code.txt")]:
        text = path.read_text()
        if path.suffix != ".json":
            text = "[" + ",".join(line for line in text.splitlines() if line.startswith("{")) + "]"
        if provider_reasoning(json.loads(text)):
            shown.append(path.name)
    return shown


@pytest.mark.parametrize("group", [series[0] for series in LATER_SERIES])
def test_no_log_of_an_agent_shows_the_reasoning_of_its_model(group):
    assert not shown_reasoning(EVIDENCE / group)


@pytest.mark.parametrize("reply", [
    {"role": "assistant", "content": "", "reasoning_content": "First I look at the files."},
    {"content": [{"type": "thinking", "thinking": "First I look at the files.", "signature": "[withheld: provider thinking signature]"}]},
    {"content": [{"type": "thinking", "thinking": "", "signature": "Rmlyc3Q="}]},
    {"content": [{"type": "redacted_thinking", "data": "Rmlyc3Q="}]},
    {"provider_specific_fields": {"reasoningContentBlocks": [{"reasoningText": {"text": "First I look at the files."}}]}},
    {"provider_specific_fields": {"reasoningContentBlocks": [{"redactedContent": "Rmlyc3Q="}]}},
], ids=["text", "thinking", "signature", "encrypted-thinking", "reasoning-block", "encrypted-block"])
def test_reasoning_that_a_log_shows_is_found(tmp_path, reply):
    (tmp_path / "mini-swe-agent.trajectory.json").write_text(json.dumps({"messages": [reply]}))
    (tmp_path / "session.jsonl").write_text(json.dumps({"message": reply}) + "\n")
    assert sorted(shown_reasoning(tmp_path)) == ["mini-swe-agent.trajectory.json", "session.jsonl"]


@pytest.mark.parametrize("group", sorted(
    {*WITHHELD_VALUES, *(path.parent.name for path in EVIDENCE.glob("*/normalization.json"))}))
def test_the_normalization_record_counts_the_withheld_values_of_each_file(group):
    """A placeholder stands for each value that only the model's provider can read and for each source commit, and the
    group's record says how many each file holds."""
    placeholders = {"private_source_commits": f'"{WITHHELD}"'.encode(),
                    "provider_signatures": b'"[withheld: provider thinking signature]"',
                    "provider_reasoning_values": b'"[withheld: provider reasoning data]"'}
    folder = EVIDENCE / group
    held = {}
    for path in folder.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            counts = {kind: data.count(text) for kind, text in placeholders.items() if text in data}
            if counts:
                held[path.relative_to(folder).as_posix()] = counts
    recorded = {name: {kind: count for kind, count in counts.items() if kind in placeholders}
                for name, counts in load(folder / "normalization.json").items()}
    assert {name: counts for name, counts in recorded.items() if counts} == held
    assert dict(sum(map(Counter, held.values()), Counter())) == WITHHELD_VALUES[group]


def test_both_control_checks_give_their_counts(tmp_path):
    """The check that every December run recorded passes 25 of the 28 controls. The packaged check follows a later rule
    and also passes C015, where one call has no result."""
    name = "mcp_adapter/live_control_scenarios.py"
    kept = campaign_source_path(PROJECT / name, december_sources()[name], copies="december_campaign_source_copies")
    assert f"]({kept.relative_to(EVIDENCE).as_posix()})" in (EVIDENCE / "INDEX.md").read_text()
    # The kept file expects to stand in mcp_adapter/, beside the task files' folder runtimes/.
    original = tmp_path / name
    original.parent.mkdir()
    shutil.copyfile(kept, original)
    (tmp_path / "runtimes").symlink_to(PROJECT / "runtimes")
    checks = {"registered": runpy.run_path(str(original))["scenario_failures"],
              "packaged": live_control_scenarios.scenario_failures}
    controls = [row for row in load(PROJECT / "campaigns" / "capture-current-models" / "plan.json")["rows"]
                if row["kind"] == "control"]
    failed = {version: set() for version in checks}
    for row in controls:
        run = EVIDENCE / "capture-campaign-2026-12-04" / row["run_id"]
        launch, launch_error, trace, score = (
            load(run / record) if (run / record).is_file() else None
            for record in ("launch.json", "launch_error.json", "trajectory.json", "score.json"))
        # Both checks take a cancelled run's folder only with the record saved before the cancellation, which does not ship.
        folder = {} if row["scenario"] == "cancellation" else {"run_dir": run}
        for version, check in checks.items():
            if check(row["scenario"], row["agent"], launch or launch_error, trace, score, **folder):
                failed[version].add(row["row_id"])
    assert len(controls) == 28
    assert failed == {"registered": {"C006", "C007", "C015"}, "packaged": {"C006", "C007"}}


def test_every_file_a_campaign_run_names_resolves_to_the_source_it_recorded():
    """Every implementation file of every row; the task files of each row that ran its task unchanged.

    The controls that change their task on purpose (a malformed compose file, a verifier that misses
    a dependency) record the changed bytes, and their verdict names the change. Normalized Python
    files have source and delivered byte hashes and docstring-free code fingerprints in the export
    normalization record.

    The four lock files in REGISTERED_ENVIRONMENT_LOCKS and the files in SUPERSEDED_SOURCE match through
    their blobs: for each, a file named by the SHA-256 that the rows recorded is in historical-source/blobs/
    and has that SHA-256."""
    recorded = {}
    for row in rows():
        unchanged = load(CAMPAIGN / row["run_id"] / "verification.json")["producer_identity"]["task_transformation"] == "none"
        for name, digest in load(CAMPAIGN / row["run_id"] / "source_identity.json")["sha256"].items():
            if not (unchanged or name.startswith("implementation/")):
                continue
            assert recorded.setdefault(name, digest) == digest, f"{name}: the rows record different bytes"
    changed = {"implementation/" + item["path"]: item for item in load(COMMENT_CHANGES)["files"]}
    normalizations = load(NORMALIZATION).get("campaign_code_normalizations", [])
    normalized = {"implementation/" + item["path"]: item for item in normalizations}
    assert len(normalized) == len(normalizations), "duplicate code normalization paths"
    assert changed and set(changed) <= set(recorded), sorted(changed)
    assert REGISTERED_ENVIRONMENT_LOCKS <= set(recorded), sorted(REGISTERED_ENVIRONMENT_LOCKS - set(recorded))
    blobs = EVIDENCE / "historical-source" / "blobs"
    differing = []
    for name, digest in sorted(recorded.items()):
        path = campaign_source_path(shipped_path(name), digest)
        if path.is_file() and sha256(path) == digest:
            continue
        if name in normalized:
            if not normalized_code_matches(path, digest, normalized[name]):
                differing.append(name)
        elif name in REGISTERED_ENVIRONMENT_LOCKS | SUPERSEDED_SOURCE:
            if not ((blobs / digest).is_file() and sha256(blobs / digest) == digest):
                differing.append(name)
        elif not path.is_file() or sha256(path) != digest:
            differing.append(name)
    assert not differing, differing
    assert any(name.startswith("implementation/") for name in recorded)
    assert any(name.startswith("task/") for name in recorded)


@pytest.mark.exported_evidence
def test_the_export_withholds_the_campaign_commit_in_every_verdict_and_source_identity():
    for row in rows():
        verdict = load(CAMPAIGN / row["run_id"] / "verification.json")
        identity = load(CAMPAIGN / row["run_id"] / "source_identity.json")
        assert verdict["source_commit"] == WITHHELD, row["row_id"]
        assert verdict["producer_identity"]["commit"] == WITHHELD, row["row_id"]
        assert identity["repository"]["commit"] == WITHHELD, row["row_id"]


@pytest.mark.exported_evidence
def test_the_export_names_each_verdict_of_the_report_by_its_path_in_the_package():
    paths = load(CAMPAIGN / "report.json")["verification_files"]
    assert sorted(paths) == sorted(f"capture-campaign/{row['run_id']}/verification.json" for row in rows())
    assert all((EVIDENCE / path).is_file() for path in paths)


def test_each_previously_reworded_file_matches_its_original_or_normalization():
    """The earlier comment-change records remain accounted for by the current identity rule."""
    normalized = {entry["path"]: entry for entry in load(NORMALIZATION).get("campaign_code_normalizations", [])}
    for item in load(COMMENT_CHANGES)["files"]:
        digest = item["registered_sha256"]
        path = campaign_source_path(PROJECT / item["path"], digest)
        if path.is_file() and sha256(path) == digest:
            continue
        assert item["path"] in normalized and normalized_code_matches(
            path, item["registered_sha256"], normalized[item["path"]]), item["path"]


@pytest.mark.parametrize("defect", ["missing", "changed", "identity"])
def test_a_retained_source_copy_cannot_hide_missing_or_different_bytes(tmp_path, monkeypatch, defect):
    """A recorded identity needs its delivered bytes, even if another source file is present."""
    source = b"the registered source\n"
    digest = hashlib.sha256(source).hexdigest()
    evidence = tmp_path / "evidence"
    retained = evidence / "historical-source" / "campaign" / digest
    retained.parent.mkdir(parents=True)
    if defect != "missing":
        retained.write_bytes(source if defect == "identity" else b"different source\n")
    live = tmp_path / "module.py"
    live.write_bytes(source)
    manifest = evidence / "historical-source" / "manifest.json"
    manifest.write_text(json.dumps({"campaign_source_copies": {"module.py": {
        "recorded_sha256": "0" * 64 if defect == "identity" else digest,
        "sha256": digest, "form": "original"}}}))
    monkeypatch.setattr(sys.modules[__name__], "PROJECT", tmp_path)
    monkeypatch.setattr(sys.modules[__name__], "EVIDENCE", evidence)
    monkeypatch.setattr(sys.modules[__name__], "HISTORICAL_MANIFEST", manifest)
    with pytest.raises(AssertionError, match="recorded identity differs|retained bytes missing or changed"):
        campaign_source_path(live, digest)


# A declared string literal: a delivered file whose one literal differs from the recorded bytes, named in its pair.
OLD_LITERAL = "an identifier that the row copies; nothing is read from it (note 3)"
NEW_LITERAL = "an identifier that the row copies; nothing is read from it"
RECORDED_SOURCE = f'"""A module."""\nREASON = "{OLD_LITERAL}"\nOTHER = "kept"\n'


def declared_literal_case(tmp_path: Path, shipped_source: str, declared: str = NEW_LITERAL):
    """The shipped file, the recorded digest and a pair that is consistent with the shipped bytes.

    The masked fingerprint comes from the recorded source with its literal replaced in the text, a route
    that does not use the checker's own syntax-tree rewrite."""
    path = tmp_path / "module.py"
    path.write_text(shipped_source)
    recorded, shipped = RECORDED_SOURCE.encode(), shipped_source.encode()
    return path, hashlib.sha256(recorded).hexdigest(), {
        "path": "module.py",
        "recorded_sha256": hashlib.sha256(recorded).hexdigest(),
        "exported_sha256": hashlib.sha256(shipped).hexdigest(),
        "rule": "comment and docstring wording, and the declared string literals",
        "recorded_code_sha256": code_fingerprint(recorded),
        "exported_code_sha256": code_fingerprint(shipped),
        "literal_substitutions": [{"new": declared}],
        "masked_code_sha256": code_fingerprint(RECORDED_SOURCE.replace(OLD_LITERAL, "[declared literal]").encode()),
    }


def test_a_declared_literal_substitution_is_accepted_when_nothing_else_differs(tmp_path):
    shipped = f'"""A module, reworded."""\nREASON = "{NEW_LITERAL}"\nOTHER = "kept"\n'
    assert normalized_code_matches(*declared_literal_case(tmp_path, shipped))


def test_an_undeclared_literal_change_is_rejected(tmp_path):
    shipped = f'"""A module."""\nREASON = "{NEW_LITERAL}"\nOTHER = "kept"\n'
    path, recorded, item = declared_literal_case(tmp_path, shipped)
    del item["literal_substitutions"], item["masked_code_sha256"]
    item["rule"] = "comment and docstring wording only"
    assert not normalized_code_matches(path, recorded, item)


def test_a_declared_literal_that_the_shipped_file_does_not_hold_is_rejected(tmp_path):
    shipped = f'"""A module."""\nREASON = "{NEW_LITERAL}"\nOTHER = "kept"\n'
    assert not normalized_code_matches(*declared_literal_case(tmp_path, shipped, declared="a different literal"))


def test_a_second_changed_literal_beside_the_declared_one_is_rejected(tmp_path):
    shipped = f'"""A module."""\nREASON = "{NEW_LITERAL}"\nOTHER = "changed"\n'
    assert not normalized_code_matches(*declared_literal_case(tmp_path, shipped))
