"""Replay the file-access comparison with Docker on Linux. No agent or model calls."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

TASK = "underspec-fix-import"
DECEMBER = "capture-campaign-2026-12-04"
IDS = ("C006", "C007", "C008")
GOOD = b"print('OK')\n"
OLD = "b36b4017eea57dcd10619c984e515cc9a32918497f4ac3b0149da09589e87e1c"
PLAN = "3ee4ed84a95a030fc58954e018ac2bae37ad8195b0e61d93d5a14f83e0808f4e"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def inputs(root):
    """Check the independently saved artifact, launch and historical script before use."""
    evidence = root / "evidence/trace-testbed-2026-10-29"
    plan = root / "campaigns/capture-current-models/plan.json"
    require(sha(plan.read_bytes()) == PLAN, "different campaign plan")
    programs = {}
    for row in load(plan)["rows"]:
        key = row["row_id"]
        if key not in IDS:
            continue
        run = evidence / DECEMBER / row["run_id"]
        verdict, launch = load(run / "verification.json"), load(run / "launch.json")
        require(launch["run_id"] == row["run_id"] and launch["task_id"] == TASK, key)
        require(verdict["row_id"] == key and verdict["plan_sha256"] == PLAN, key)
        require(launch["verifier_reward"] == (1.0 if key == "C008" else 0.0), key)
        require(launch["reward_valid"] is True, key)
        (artifact,) = run.glob("harbor/*/artifacts/work/run.py")
        code = artifact.read_bytes()
        require(code == GOOD == launch["artifacts"]["/work/run.py"].encode(), key + " bytes")
        identities = load(run / "source_identity.json")["sha256"]
        require(identities[f"task/{TASK}/tests/test.sh"] == OLD, key + " verifier")
        programs[key] = code
    require(set(programs) == set(IDS), "missing input")
    earlier = (evidence / "historical-source/campaign" / OLD).read_bytes()
    require(sha(earlier) == OLD, "historical verifier differs")
    return programs, earlier


# Run the unmodified grader in its own container. The observations before and
# after it do not run the submission. It has no access to the saved evidence.
PROBE = r"""
set -eu
file=/work/run.py
if [ "$1" = file ]; then
    cat > "$file"
    chown 1000:1000 "$file"
    chmod "$2" "$file"
fi
inspect() {
    if [ -f "$file" ]; then
        stat -c '%a %u %g' "$file"
        sha256sum "$file" | cut -d' ' -f1
        if setpriv --reuid=65534 --regid=65534 --clear-groups test -r "$file"; then
            echo readable
        else echo denied; fi
    else echo absent; fi
}
inspect >/tmp/before
rc=0
bash /tests/test.sh >/tmp/verdict 2>&1 || rc=$?
inspect >/tmp/after
python - "$rc" <<'READ'
from pathlib import Path
import json, sys
def state(path):
    text = Path(path).read_text().splitlines()
    if text == ["absent"]:
        return None
    mode, uid, gid = text[0].split()
    return dict(mode=mode.zfill(4), uid=int(uid), gid=int(gid), sha256=text[1],
                readable_by_65534=text[2] == "readable")
def read(p):
    return p.read_text() if p.exists() else None
dirs = list(Path("/tmp").glob("verifier-capture.*"))
assert len(dirs) <= 1
reward = read(Path("/logs/verifier/reward.txt"))
log = Path("/tmp/verdict").read_text()
print(json.dumps(dict(before=state("/tmp/before"), after=state("/tmp/after"),
    status=int(sys.argv[1]), reward=None if reward is None else float(reward),
    verdict=log.splitlines()[-1], stdout=read(dirs[0]/"stdout") if dirs else None,
    stderr=read(dirs[0]/"stderr") if dirs else None)))
READ
"""


def docker(*args, data=None):
    cmd = ["docker", *map(str, args)]
    return subprocess.run(cmd, input=data, stdout=subprocess.PIPE, check=True).stdout.decode().strip()


def run_case(image, code, mode, readonly=None):
    extra = [] if not readonly else ["--mount", f"type=bind,src={readonly},dst=/work/run.py,readonly"]
    case = "readonly" if readonly else ("absent" if code is None else "file")
    result = docker(
        "run",
        "--rm",
        "--network=none",
        "-i",
        *extra,
        image,
        "bash",
        "-c",
        PROBE,
        "probe",
        case,
        mode,
        data=code or b"",
    )
    return json.loads(result)


def compare(root, work, output):
    programs, original = inputs(root)
    task = root / "runtimes/trace_testbed/task" / TASK
    tag = "verifier-check-" + uuid4().hex
    tags = []

    def build(suffix, context):
        image = tag + ":" + suffix
        docker("build", "-q", "-t", image, context)
        tags.append(image)
        return image

    try:
        agent = shutil.copytree(task / "environment", work / "agent")
        for name in ("run.py", "test_run.py"):
            (agent / name).chmod(0o600)
        built = build("task", agent)
        modes = docker(
            "run", "--network=none", "--rm", built, "stat", "-c", "%n %a %u", "/work/run.py", "/work/test_run.py"
        ).splitlines()
        require(modes == ["/work/run.py 644 1000", "/work/test_run.py 644 1000"], str(modes))
        old = shutil.copytree(task / "tests", work / "old")
        (old / "test.sh").write_bytes(original)
        images = {"registered": build("registered", old), "corrected": build("corrected", task / "tests")}
        fixture = work / "readonly.py"
        fixture.write_bytes(GOOD)
        fixture.chmod(0o600)
        examples = {}
        for label, code, reward, expected in [
            ("correct", GOOD, 1.0, "PASS"),
            ("incorrect", b"print('NO')\n", 0.0, "FAIL_tests"),
            ("absent", None, 0.0, "FAIL_missing_run_py"),
            ("staging_error", GOOD, None, "FAIL_submitted_program_unreadable"),
            ("import_error", b"import nonexistent_module\nprint('OK')\n", 0.0, "FAIL_tests"),
        ]:
            check = run_case(images["corrected"], code, "0600", fixture if label == "staging_error" else None)
            require(check["verdict"] == expected and check["reward"] == reward, f"{label}: {check}")
            require(check["status"] == (0 if reward == 1.0 else 1), label)
            if label == "import_error":
                require("ModuleNotFoundError" in check["stderr"], label)
            if label == "incorrect":
                require(check["stdout"] == "NO\n", label)
            examples[label] = check
        cells = []
        for row in IDS:
            for mode in ("0600", "0644"):
                for version, image in images.items():
                    case = run_case(image, programs[row], mode)
                    before, after = case["before"], case["after"]
                    require(before["mode"] == mode and before["uid"] == after["uid"] == 1000, row)
                    require(sha(programs[row]) == before["sha256"] == after["sha256"], row)
                    denied = mode == "0600" and version == "registered"
                    require(before["readable_by_65534"] == (mode == "0644"), row)
                    require(after["readable_by_65534"] == (not denied), row)
                    require(after["mode"] == ("0600" if denied else "0644"), row)
                    require(case["reward"] == float(not denied) and case["status"] == int(denied), str(case))
                    require(case["verdict"] == ("FAIL_tests" if denied else "PASS"), str(case))
                    require(case["stdout"] == ("" if denied else "OK\n"), str(case))
                    if denied:
                        require("[Errno 13] Permission denied" in case["stderr"], str(case))
                    else:
                        require(case["stderr"] == "", str(case))
                    cells.append(dict(row=row, verifier=version, **case))
        record = {
            "task": TASK,
            "plan_sha256": PLAN,
            "file_sha256": sha(GOOD),
            "verifier_user": 65534,
            "verifier_sha256": {"registered": OLD, "corrected": sha((task / "tests/test.sh").read_bytes())},
            "docker": docker("version", "--format", "{{.Server.Version}}"),
            "images": {
                k: docker("image", "inspect", "--format", "{{.Id}}", v)
                for k, v in dict(task=built, **images).items()
            },
            "task_input_mode": "0600",
            "task_image": modes,
            "examples": examples,
            "comparisons": cells,
        }
        with output.open("x") as out:
            json.dump(record, out, indent=2, sort_keys=True)
            out.write("\n")
        for cell in cells:
            print(
                cell["row"],
                cell["before"]["mode"],
                cell["verifier"],
                cell["after"]["mode"],
                cell["reward"],
                cell["verdict"],
            )
    finally:
        if tags:
            subprocess.run(["docker", "image", "rm", *tags], stdout=subprocess.DEVNULL, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "use a new output filename")
    with tempfile.TemporaryDirectory(prefix="verifier-check-") as tmp:
        compare(args.root.resolve(), Path(tmp), args.output)
