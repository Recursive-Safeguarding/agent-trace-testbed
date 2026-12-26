#!/usr/bin/env python3
"""Check recorded historical identities against retained and normalized bytes.

Each retained capture's source_identity.json names the implementation files
and dependency locks that produced it, with their SHA-256 hashes. The
historical-source directory holds recovered bytes, deduplicated by hash. Its
manifest records capture identities and known gaps. This command recomputes
the hashes and names identities that cannot be resolved.

Each live control's source_identity.json names the implementation and task
files of its launch. Such an identity resolves to a recovered blob of the same
hash or to the package's own file at that path (``implementation/X`` is
``X``, ``task/X`` is ``runtimes/trace_testbed/task/X``) when that file has the same hash.
A task identity also resolves to any task file of the package with the same
hash: a control can run a copy of one task under another task's name.

A recovered blob or a file of the package stands for an identity only when
its path, resolved with its symlinks, stays inside the package: a file
outside it with the recorded hash identifies nothing the package carries.

Each run that RUNS.csv lists must retain a source_identity.json naming at
least one implementation file, and each retained identity must belong to a
listed run. A capture's task identities are checked against the task
snapshot the capture retains beside them.

The manifest can record identities whose bytes are not included. A receipt can
also identify a normalized copy by the original and delivered hashes. The report
lists both cases separately from identities verified from original bytes:
"resolved" means none is unresolved, "complete" that none is withheld either.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from pathlib import Path, PurePosixPath


SHA256_HEX = re.compile(r"[0-9a-f]{64}\Z")


def is_sha256(value: object) -> bool:
    """Whether a recorded digest is a SHA-256 in lowercase hexadecimal."""
    return isinstance(value, str) and SHA256_HEX.fullmatch(value) is not None


# An identity names a file of the implementation or of a task, under one of these.
NAMESPACES = ("implementation", "task")


def namespace_of(relative: str) -> str | None:
    """The namespace an identity's name sits in, or None when it sits in none.

    The first component of the name decides: `implementation-misspelled/x.py`
    is in no namespace, and neither is a name with nothing under the namespace.
    """
    parts = PurePosixPath(relative).parts
    return parts[0] if len(parts) > 1 and parts[0] in NAMESPACES else None


def identity_problem(relative: str, sha: object) -> str | None:
    """Why an identity cannot name bytes of the package, or None when its name and digest can."""
    if not is_sha256(sha):
        return "the recorded SHA-256 is not 64 hexadecimal characters"
    if namespace_of(relative) is None:
        return "names neither an implementation file nor a task file"
    return None


def sha256_of(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def in_package(package: Path, path: Path) -> bool:
    """Whether a path, resolved with its symlinks, lies inside the package."""
    return path.resolve().is_relative_to(package.resolve())


def package_file(package: Path, relative: str) -> Path | None:
    """The package's own file at an identity's path, if the identity names one.

    A path that leaves the package, through `..`, an absolute path or a
    symlink, names none: `implementation/../outside.py` is not the package's.
    """
    if relative.startswith("implementation/"):
        identity = relative.removeprefix("implementation/")
        path = package / identity
    elif relative.startswith("task/"):
        task_tree = package / "runtimes" / "trace_testbed" / "task"
        path = task_tree.parent / relative
        if ".." in PurePosixPath(relative).parts or not in_package(task_tree, path):
            return None
    else:
        return None
    return path if in_package(package, path) else None


def verify_all(evidence_root: Path) -> tuple[list[dict], list[dict], dict, dict]:
    """(unresolved, not_included, identities checked, identities verified from bytes)."""
    historical = evidence_root / "historical-source"
    manifest_path = historical / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    package = evidence_root.parents[1]
    problems: list[dict] = []
    excluded: list[dict] = []
    checked = {"captures": 0, "live_controls": 0}
    verified = {"captures": 0, "live_controls": 0}
    receipt_path = evidence_root / "protocol" / "export-normalization.json"
    receipt = json.loads(receipt_path.read_text()) if receipt_path.is_file() else {}
    receipt_files = {}
    for entry in receipt.get("files", []):
        name = entry["evidence_relative_path"]
        if name in receipt_files:
            problems.append({"path": name, "reason": "duplicate normalization receipt entry"})
        receipt_files[name] = entry
    captures = sorted(evidence_root.glob("captures*/*/source_identity.json"))
    if not captures:
        return ([{"error": f"No capture identities found under {evidence_root}"}], [],
                checked, verified)
    controls = sorted(evidence_root.glob("live-controls/*/source_identity.json"))
    run_list = evidence_root / "RUNS.csv"
    if not run_list.is_file():
        return [{"error": f"No run list RUNS.csv under {evidence_root}"}], [], checked, verified
    with run_list.open(newline="") as stream:
        listed = {(row["group"], row["run_id"]) for row in csv.DictReader(stream)}
    retained = {(path.parent.parent.name, path.parent.name) for path in captures + controls}
    for group, run_id in sorted(listed - retained):
        problems.append({"run_id": run_id, "path": f"{group}/{run_id}/source_identity.json",
                         "reason": "the run list names it but no source identity is retained"})
    for group, run_id in sorted(retained - listed):
        problems.append({"run_id": run_id, "path": f"{group}/{run_id}/source_identity.json",
                         "reason": "the run list does not name this run"})
    for identity_path in captures + controls:
        names = json.loads(identity_path.read_text())["sha256"]
        if not any(name.startswith("implementation/") for name in names):
            problems.append({"run_id": identity_path.parent.name, "path": "source_identity.json",
                             "reason": "names no implementation file"})

    def gap(run_id: str, relative: str, sha: str) -> bool:
        """Record a withheld or unresolved identity; True when the identity is a gap."""
        if sha in manifest.get("not_included_in_export", {}):
            excluded.append({"run_id": run_id, "path": relative, "sha256": sha,
                             "reason": manifest["not_included_in_export"][sha]["reason"]})
            return True
        if sha in manifest.get("unresolved", {}):
            problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                             "reason": manifest["unresolved"][sha]["reason"]})
            return True
        return False

    def normalized_copy(run_id: str, relative: str, sha: str,
                        path: Path, actual: str | None) -> bool:
        """Account for a delivered copy without claiming its original bytes were verified."""
        entry = receipt_files.get(path.relative_to(evidence_root).as_posix())
        if not (entry and is_sha256(actual) and entry.get("original_sha256") == sha
                and entry.get("exported_sha256") == actual
                and isinstance(entry.get("substitutions"), list)
                and entry["substitutions"]
                and all(isinstance(rule, dict) and isinstance(rule.get("kind"), str)
                        and isinstance(rule.get("count"), int) and rule["count"] > 0
                        and isinstance(rule.get("new"), str)
                        for rule in entry["substitutions"])):
            return False
        excluded.append({"run_id": run_id, "path": relative, "sha256": sha,
                         "reason": "original bytes withheld; normalized copy delivered",
                         "delivered_sha256": actual})
        return True

    for identity_path in captures:
        run_id = identity_path.parent.name
        identities = json.loads(identity_path.read_text())["sha256"]
        for relative, sha in sorted(identities.items()):
            checked["captures"] += 1
            reason = identity_problem(relative, sha)
            if reason is not None:
                problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                 "reason": reason})
                continue
            if namespace_of(relative) == "task":
                # A capture retains its task snapshot beside the identity; the
                # file must be that snapshot's, not bytes elsewhere that match.
                snapshot = identity_path.parent / "source" / "task"
                candidate = identity_path.parent / "source" / relative
                if not (in_package(package, snapshot)
                        and candidate.resolve().is_relative_to(snapshot.resolve())):
                    problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                     "reason": "the retained task file lies outside this "
                                               "capture's task snapshot"})
                    continue
                actual = sha256_of(candidate)
                if actual == sha:
                    verified["captures"] += 1
                elif not normalized_copy(run_id, relative, sha, candidate, actual):
                    problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                     "reason": "the retained task file is missing" if actual is None
                                     else "the retained task file has other bytes"})
                continue
            blob = historical / "blobs" / sha
            if sha not in manifest.get("blobs", {}):
                if not gap(run_id, relative, sha):
                    problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                     "reason": "no manifest entry"})
                continue
            if not blob.is_file():
                if sha in manifest.get("not_included_in_export", {}):
                    excluded.append({
                        "run_id": run_id, "path": relative, "sha256": sha,
                        "reason": manifest["not_included_in_export"][sha]["reason"],
                    })
                    continue
                problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                 "reason": "blob file missing"})
                continue
            if not in_package(package, blob):
                problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                 "reason": "blob resolves outside the package"})
                continue
            actual = hashlib.sha256(blob.read_bytes()).hexdigest()
            if actual != sha:
                if not normalized_copy(run_id, relative, sha, blob, actual):
                    problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                     "reason": f"blob hashes to {actual}"})
                continue
            verified["captures"] += 1
    task_tree = package / "runtimes" / "trace_testbed" / "task"
    task_hashes = {sha256_of(path) for path in task_tree.rglob("*")
                   if path.is_file() and in_package(package, path) and in_package(task_tree, path)}
    for identity_path in controls:
        run_id = identity_path.parent.name
        identities = json.loads(identity_path.read_text())["sha256"]
        for relative, sha in sorted(identities.items()):
            checked["live_controls"] += 1
            reason = identity_problem(relative, sha)
            if reason is not None:
                problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                 "reason": reason})
                continue
            blob = historical / "blobs" / sha
            own = package_file(package, relative)
            if namespace_of(relative) == "task" and own is None:
                problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                 "reason": "no bytes in the package"})
                continue
            if ((in_package(package, blob) and sha256_of(blob) == sha)
                    or (own is not None and sha256_of(own) == sha)
                    or (namespace_of(relative) == "task" and sha in task_hashes)):
                verified["live_controls"] += 1
                continue
            if (in_package(package, blob)
                    and normalized_copy(run_id, relative, sha, blob, sha256_of(blob))):
                continue
            if not gap(run_id, relative, sha):
                problems.append({"run_id": run_id, "path": relative, "sha256": sha,
                                 "reason": "no bytes in the package"})
    return problems, excluded, checked, verified


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parents[1] / "evidence" / "trace-testbed-2026-10-29"
    parser.add_argument("evidence_root", type=Path, nargs="?", default=default_root,
                        help="The evidence directory holding captures/ and historical-source/. "
                        "It must sit at <package>/evidence/<name>: the package root is "
                        "taken two levels above it.")
    args = parser.parse_args()
    problems, excluded, checked, verified = verify_all(args.evidence_root.resolve())
    # "resolved": no identity is unresolved. "complete": every identity was
    # also verified from bytes this package ships, none withheld.
    report = {"resolved": not problems, "complete": not problems and not excluded,
              "checked": checked, "verified_from_bytes": verified,
              "withheld": len(excluded), "unresolved": problems, "not_included": excluded}
    print(json.dumps(report, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
