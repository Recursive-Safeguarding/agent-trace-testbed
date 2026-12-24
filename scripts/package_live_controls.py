"""Package retained live-control evidence without changing the input records.

Usage: python scripts/package_live_controls.py INPUT.json --package-root . \
    --identifier-source SCREEN.py --private-record RECORD.json
INPUT has source_commit and controls. Each control supplies name, kind, agent,
run_dir, receipt_files, and a driver object (log, marker, occurrence, report,
test). Paths are relative to INPUT or absolute. The driver marker is an anchored
exit-code line emitted by the existing live-control runner, not a model's
claimed verdict. The report is the JUnit XML that pytest wrote for the same run
(`--junitxml`), and test names the control's own test function: pytest also
exits 0 when every selected test skips, so a control is recorded only when its
test executed, and its verdict is passed only when that test passed.
Raw sessions and transport logs are never copied.
The source inventory retains task instruction identities and omits documentation
entries; retained trace and score files are copied without changes.

The package carries no hash of bytes it does not carry. The digests of the
records each control projects (its launch outcome, source inventory, Harbor
trial configuration, driver log and report, and receipts) and the record of the
identifier screen go to the private record named by --private-record, which
is not shipped, nor is the screen named by --identifier-source.
"""

from __future__ import annotations

import argparse
import csv
from functools import cache
import hashlib
import io
import json
from pathlib import Path
import re
import runpy
import tomllib
from typing import Annotated
from xml.etree import ElementTree

from pydantic import AfterValidator, BaseModel, ConfigDict
import tomli_w
from mcp_adapter.runtime import RUN_ID
from mcp_adapter.task_agents import AGENTS_BY_IMPORT_PATH

GROUP = "evidence/trace-testbed-2026-10-29/live-controls"
KINDS = {"acceptance", "repeated", "cancellation", "verifier-failure",
         "runtime-limit", "unavailable-model", "failed-launch-retrieval"}
RECEIPT_FIELDS = {
    "run_id", "client_supplied_run_id", "captured_run_id", "run_ids", "task_id",
    "model", "observed_at", "started_at", "finished_at", "cancel_requested_at",
    "checks", "errors", "failed_checks", "invalid_control", "passed", "outcome",
    "trial", "replicate", "trial_count", "distinct_runs", "failures", "task_rewards",
    "sdk_cancelled", "checkpoint_completed_calls", "checkpoint_mcp_calls",
    "native_exit_status", "native_api_calls", "step_limit", "turn_limit",
    "launch_is_error", "trace_is_error", "score_is_error", "get_trace_is_error",
    "score_trace_is_error", "historical_files_unchanged", "control", "responses",
    "missing_dependency", "benchmark_repetition", "native_assistant_messages",
}
OUTCOME_FIELDS = {
    "run_id", "task_id", "model", "outcome", "completed_at", "observed_at",
    "error_type", "trace_status", "trace_capture_error_type", "verifier_reward",
    # How the trial ended, as Harbor records it (not exception_info, whose text can echo paths).
    "failure_cause", "reward_valid", "verifier_output",
    # What the launch returned for each declared artifact: the files it found, with
    # their text, and the declared paths it did not find.
    "artifacts", "missing_artifacts",
}
# Run-list columns for the same fields. `launch_status` stays for the retained
# records that carry a `status`; a record written now has none, and its cell is empty.
RUN_LIST_COLUMNS = {
    "failure_cause": "launch.json failure_cause, which is Harbor's reading of the trial's exception "
                     "(launch_error.json failure_cause for a cancelled run); empty where the record has none",
    "reward_valid": "launch.json reward_valid, which is Harbor's reading of whether the reward measures "
                    "the agent; empty where launch.json has none",
}
PRIVATE_PATTERNS = (
    r"/(?:Users|home|root)/", r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
    r"(?i)(?:AKIA|ASIA)[A-Z0-9]{16}\b", r"(?i)bearer\s+[A-Za-z0-9+/_.=-]{20,}",
)


@cache
def private_identifier_patterns(source: Path) -> tuple[str, ...]:
    """The identifier patterns in the private screen named by --identifier-source."""
    if not source.is_file():
        raise ValueError("Identifier authority is missing; supply --identifier-source from the private source tree")
    return tuple(runpy.run_path(str(source))["PRIVATE_IDENTIFIER_PATTERNS"])


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encoded(value) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def public_bytes(data: bytes, forbidden: list[str], identifier_source: Path) -> None:
    text = data.decode()
    if any(re.search(pattern, text) for pattern in PRIVATE_PATTERNS):
        raise ValueError("Private path, host or credential candidate in output")
    if (any(re.search(pattern, text, re.IGNORECASE)
            for pattern in private_identifier_patterns(identifier_source))
            or any(value.lower() in text.lower() for value in forbidden)):
        raise ValueError("Forbidden private identifier in output")


def executed_test_passed(report: bytes, test: str, row_id: str | None = None) -> bool:
    """Whether the control's test, which must have executed, passed in pytest's JUnit report."""
    expected = test if row_id is None else f"{test}[{row_id}]"
    cases = [case for case in ElementTree.fromstring(report).iter("testcase")
             if case.get("name") == expected]
    if len(cases) != 1 or cases[0].find("skipped") is not None:
        raise ValueError(f"The control test {test} did not execute in the driver's run")
    return cases[0].find("failure") is None and cases[0].find("error") is None


def _run_identity(value: str) -> str:
    if not RUN_ID.fullmatch(value):
        raise ValueError("not a run identity")
    return value


RunIdentity = Annotated[str, AfterValidator(_run_identity)]


class Receipt(BaseModel):
    """The run identities a control receipt declares, by the fields the drivers write.

    A receipt names its run in `run_id` (most records), `client_supplied_run_id`
    (interruption records), `captured_run_id` (failed-launch retrieval records) or
    `run_ids` (the runs a control allocated). A run identity that appears only in
    free text, such as a note, is not a declaration. Every other field is carried
    or omitted by RECEIPT_FIELDS.
    """

    model_config = ConfigDict(extra="allow")
    run_id: RunIdentity | None = None
    client_supplied_run_id: RunIdentity | None = None
    captured_run_id: RunIdentity | None = None
    run_ids: list[RunIdentity] | None = None

    def declared_identities(self) -> set[str]:
        scalars = (self.run_id, self.client_supplied_run_id, self.captured_run_id)
        return {identity for identity in (*scalars, *(self.run_ids or ())) if identity is not None}


def build(manifest: dict, base: Path, forbidden: list[str],
          identifier_source: Path) -> tuple[dict, dict, dict]:
    """The public index and files, and the private record that keeps their withheld digests."""
    expected_commit = manifest["source_commit"]
    if not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
        raise ValueError("Expected a full source commit")
    # The adapter's registry is the one place that names an agent and its import path.
    import_paths = {agent.name: path for path, agent in AGENTS_BY_IMPORT_PATH.items()}
    files, rows, names, ids, withheld = {}, [], set(), set(), {}

    def path(value):
        result = (base / value).resolve()
        if not result.is_file() and not result.is_dir():
            raise ValueError("An input record is missing")
        return result

    for spec in manifest["controls"]:
        run = path(spec["run_dir"])
        run_id = run.name
        if not RUN_ID.fullmatch(run_id) or run_id in ids:
            raise ValueError("Invalid or duplicate control run identity")
        if spec["agent"] not in import_paths or spec["kind"] not in KINDS:
            raise ValueError("Unknown agent or control kind")
        name = spec["name"]
        if not re.fullmatch(r"[a-z0-9-]+", name) or name in names:
            raise ValueError("Invalid or duplicate control name")
        names.add(name)
        ids.add(run_id)
        source_bytes = (run / "source_identity.json").read_bytes()
        source = json.loads(source_bytes)
        repository = source["repository"]
        if repository["commit"] != expected_commit:
            raise ValueError("Control source commit differs from the requested source")
        # A dirty run is retained as dirty; it is never relabelled clean.
        for relative, expected in source["sha256"].items():
            source_file = (run / "source" / relative).resolve()
            if not source_file.is_relative_to((run / "source").resolve()):
                raise ValueError("Source inventory escapes the capture")
            if digest(source_file.read_bytes()) != expected:
                raise ValueError("Captured source does not match its inventory")
        configs = list(run.glob("harbor/*/config.json"))
        if len(configs) != 1:
            raise ValueError("Expected one retained Harbor trial configuration")
        configuration_bytes = configs[0].read_bytes()
        selected = json.loads(configuration_bytes)["agent"]
        host_lock = run / "source/implementation/runtimes/trace_testbed/requirements.txt"
        pin = re.search(r"^litellm==(\S+)", host_lock.read_text(), re.M)
        litellm = pin.group(1) if pin else None
        if selected.get("import_path") != import_paths[spec["agent"]]:
            raise ValueError("Declared agent differs from the retained Harbor configuration")

        prefix = run_id + "/"
        verdict_digests = {"/agent_configuration": digest(configuration_bytes)}
        receipts, observed_ids = [], set()
        for value in spec["receipt_files"]:
            original = path(value).read_bytes()
            record = json.loads(original)
            declared = Receipt.model_validate(record).declared_identities()
            if declared - {run_id}:
                raise ValueError("A control receipt declares another run than the control's")
            observed_ids.update(declared)
            verdict_digests[f"/receipts/{len(receipts)}"] = digest(original)
            receipts.append({
                "record_type": Path(value).name,
                "retained_fields": {k: v for k, v in record.items() if k in RECEIPT_FIELDS},
                "omitted_fields": sorted(set(record) - RECEIPT_FIELDS),
            })
        if run_id not in observed_ids:
            raise ValueError("No supplied control receipt identifies this run")
        driver = spec.get("driver")
        driver_record, exit_code = None, None
        if driver is not None:
            log = path(driver["log"]).read_bytes()
            marker = driver["marker"]
            if not re.fullmatch(r"[A-Z][A-Za-z0-9_ -]+", marker):
                raise ValueError("Invalid driver exit marker")
            matches = re.findall(r"^" + re.escape(marker) + r" (-?\d+)$", log.decode(), re.M)
            occurrence = driver.get("occurrence", 1)
            if not isinstance(occurrence, int) or not 1 <= occurrence <= len(matches):
                raise ValueError("The selected driver exit receipt is missing")
            exit_code = int(matches[occurrence - 1])
            report = path(driver["report"]).read_bytes()
            test_passed = executed_test_passed(report, driver["test"])
            if test_passed is not (exit_code == 0):
                raise ValueError("The driver exit status contradicts the control test's result")
            driver_record = {"marker": marker, "occurrence": occurrence,
                             "exit_code": exit_code, "test": driver["test"]}
            verdict_digests["/driver"] = digest(log)
            verdict_digests["/driver/report"] = digest(report)

        outcomes = [p for p in (run / "launch.json", run / "launch_error.json") if p.is_file()]
        if len(outcomes) != 1:
            raise ValueError("Expected exactly one retained launch outcome")
        outcome_bytes = outcomes[0].read_bytes()
        original_outcome = json.loads(outcome_bytes)
        if original_outcome.get("run_id") != run_id:
            raise ValueError("Launch outcome identifies another run")
        outcome = {k: v for k, v in original_outcome.items() if k in OUTCOME_FIELDS}
        outcome["omitted_fields"] = sorted(set(original_outcome) - OUTCOME_FIELDS)
        verdict = {
            "name": name, "kind": spec["kind"], "agent": spec["agent"], "run_id": run_id,
            "source_commit": expected_commit, "source_clean": repository["clean"],
            "passed": None if exit_code is None else exit_code == 0,
            "verdict_basis": "retained driver exit status" if driver else "unassessed",
            "driver": driver_record, "receipts": receipts,
            "agent_configuration": {"import_path": selected["import_path"],
                                    "model_name": selected.get("model_name")},
        }
        runtime_inventory = {name: value for name, value in source["sha256"].items()
                             if Path(name).suffix.lower() != ".md"
                             or re.fullmatch(r"task/(?!\.{1,2}/)[^/]+/instruction\.md", name)}
        public_source = dict(source, sha256=runtime_inventory)
        public_source["projection"] = {
            "omitted_documentation_entries": len(source["sha256"]) - len(runtime_inventory),
            "reason": "Documentation filenames are omitted; task instruction identities are retained as execution inputs.",
        }
        files[prefix + "source_identity.json"] = encoded(public_source)
        files[prefix + "verdict.json"] = encoded(verdict)
        files[prefix + "outcome.json"] = encoded(outcome)
        withheld[prefix + "outcome.json"] = {"": digest(outcome_bytes)}
        withheld[prefix + "source_identity.json"] = {"/projection": digest(source_bytes)}
        withheld[prefix + "verdict.json"] = verdict_digests
        trace, score = None, None
        for filename in ("trajectory.json", "score.json"):
            original = run / filename
            if original.is_file():
                files[prefix + filename] = original.read_bytes()
                if filename == "trajectory.json":
                    trace = prefix + filename
                else:
                    score = prefix + filename
        rows.append({
            "name": name, "kind": spec["kind"], "agent": spec["agent"], "run_id": run_id,
            "source_commit": expected_commit, "litellm": litellm,
            "verdict": prefix + "verdict.json",
            "outcome": prefix + "outcome.json", "source_identity": prefix + "source_identity.json",
            "trace": trace, "score": score,
            "trace_absence_reason": None if trace else "No trace file was retained for this run",
        })
    if not rows:
        raise ValueError("No live controls were supplied")
    for name, data in files.items():
        try:
            public_bytes(data, forbidden, identifier_source)
        except ValueError as exc:
            raise ValueError(f"Disclosure candidate in {name}: {exc}") from exc
    index = {
        "schema_version": "live-controls-v1", "source_commit": expected_commit,
        "controls": rows, "sha256": {name: digest(data) for name, data in sorted(files.items())},
        "scope": "Control receipts and retained ATIF traces. Driver verdicts are reported observations; offline integrity checks do not independently validate live execution or safety.",
    }
    public_bytes(encoded(index), forbidden, identifier_source)
    private = {
        "schema_version": "live-controls-private-v1", "source_commit": expected_commit,
        "identifier_screen": {
            "source": str(identifier_source),
            "source_sha256": digest(identifier_source.read_bytes()),
            "digest_method": "SHA-256 of UTF-8 pattern text",
            "regex_flags": ["IGNORECASE"],
            "pattern_sha256": [digest(pattern.encode())
                               for pattern in private_identifier_patterns(identifier_source)],
            "additional_literal_sha256": [digest(value.encode()) for value in forbidden],
        },
        "withheld_digests_method": (
            "SHA-256 of the bytes each public record projects, keyed by the public file and by "
            "the JSON pointer of the projected part: \"\" for the whole record, /projection for "
            "the source inventory, /agent_configuration for Harbor's trial configuration, /driver "
            "for the driver log, /driver/report for its JUnit report, /receipts/N for receipt N"),
        "withheld_digests": withheld,
    }
    return index, files, private


def register(root: Path, index: dict, files: dict) -> None:
    """Preflight all records and metadata before replacing a registered group."""
    destination = root / GROUP
    bundle = destination.parent

    def safe_path(path: Path) -> None:
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Unsafe live-control evidence path")
        for part in (path, *path.parents):
            if part == root:
                break
            if part.is_symlink():
                raise ValueError("Symlink in live-control evidence path")

    for path in (destination, root / ".public-export.toml",
                 bundle / "MANIFEST.json", bundle / "RUNS.csv"):
        safe_path(path)
    if destination.exists():
        for path in destination.rglob("*"):
            safe_path(path)
        old = json.loads((destination / "index.json").read_bytes())
        existing = {str(p.relative_to(destination)) for p in destination.rglob("*") if p.is_file()}
        if existing != set(old["sha256"]) | {"index.json"}:
            raise ValueError("Live-control destination contains unregistered files")
        for name, expected in old["sha256"].items():
            safe_path(destination / name)
            if digest((destination / name).read_bytes()) != expected:
                raise ValueError("Existing live-control evidence was changed; refusing replacement")
    else:
        old = {"sha256": {}}
    for name in files:
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Unsafe live-control evidence path")
        safe_path(destination / name)
    if index["sha256"] != {name: digest(data) for name, data in files.items()}:
        raise ValueError("New live-control files differ from their index")

    config_path = root / ".public-export.toml"
    config = tomllib.loads(config_path.read_text())
    if (set(config) != {"allow"} or not isinstance(config["allow"], list)
            or not all(isinstance(name, str) for name in config["allow"])):
        raise ValueError("Unexpected export configuration; preserve it manually")
    expected_additions = [f"{GROUP}/{name}" for name in [*files, "index.json"]]
    additions = [name for name in config["allow"] if name in expected_additions]
    additions += [name for name in expected_additions if name not in additions]
    keep = [name for name in config["allow"] if not name.startswith(GROUP + "/")]
    current_config = config_path.read_text()
    comment_lines = []
    for line in current_config.splitlines(keepends=True):
        if not line.startswith("#"):
            break
        comment_lines.append(line)
    comment = "".join(comment_lines)
    config_text = comment + tomli_w.dumps({"allow": list(dict.fromkeys(keep + additions))}, indent=2)
    manifest_path = bundle / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["live_controls"] = {"index": "live-controls/index.json",
                                "count": len(index["controls"]), "source_commit": index["source_commit"]}
    runs_path = bundle / "RUNS.csv"
    reader = csv.DictReader(io.StringIO(runs_path.read_text()))
    headings = list(reader.fieldnames)
    position = headings.index("launch_status") + 1
    for column in RUN_LIST_COLUMNS:
        if column not in headings:
            headings.insert(position, column)
        position = headings.index(column) + 1
    manifest["run_list_columns"] = dict(sorted(
        {**manifest.get("run_list_columns", {}), **RUN_LIST_COLUMNS}.items()))
    rows = [row for row in reader if row["group"] != "live-controls"]
    for control in index["controls"]:
        outcome = json.loads(files[control["outcome"]])
        trace = json.loads(files[control["trace"]]) if control["trace"] else None
        if control["score"]:
            json.loads(files[control["score"]])
        rows.append({
            "group": "live-controls", "run_id": control["run_id"], "role": control["kind"],
            "task_id": outcome.get("task_id"), "model": outcome.get("model"), "litellm": control["litellm"],
            "failure_cause": outcome.get("failure_cause"), "reward_valid": outcome.get("reward_valid"),
            "outcome": outcome.get("outcome"),
            "verifier_reward": outcome.get("verifier_reward"),
            "trace_steps": len(trace["steps"]) if trace else None,
        })
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=headings, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)

    # No output has been modified before all input/metadata checks above pass.
    for name, data in {**files, "index.json": encoded(index)}.items():
        output = destination / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
    config_path.write_text(config_text)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    runs_path.write_text(stream.getvalue())
    for name in set(old["sha256"]) - set(files):
        (destination / name).unlink()
    for folder in sorted(destination.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--package-root", type=Path, required=True)
    parser.add_argument("--forbid", action="append", default=[])
    parser.add_argument("--identifier-source", type=Path, required=True,
                        help="the private identifier screen")
    parser.add_argument("--private-record", type=Path, required=True,
                        help="where to write the digests and screen record that do not ship, "
                             "outside the package root")
    args = parser.parse_args()
    manifest = json.loads(args.input.read_bytes())
    index, files, private = build(manifest, args.input.resolve().parent, args.forbid,
                                  args.identifier_source.resolve())
    record = args.private_record.resolve()
    if record.is_relative_to(args.package_root.resolve()):
        raise ValueError("The private record must stay outside the package")
    register(args.package_root.resolve(), index, files)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_bytes(encoded(private))
    print(json.dumps({"live_controls": len(index["controls"]), "source_commit": index["source_commit"],
                      "retained_traces": sum(row["trace"] is not None for row in index["controls"])}))


if __name__ == "__main__":
    main()
