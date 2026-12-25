"""Credential containment at the registered row driver's archive boundary."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

import pytest

from harness.gitleaks import contains_bedrock_bearer_shape, require_scanner
from mcp_adapter.token_shape import BEDROCK_BEARER
from tests.capture_row_fixture import (
    archive_member,
    assert_publication_layout,
    build_capture_fixture,
    recorded_stage,
    run_capture,
    synthetic_bedrock_token,
)


def run_driver_with_output(tmp_path, payload, *, token=None, link=False, fifo=False,
                           fixture_name="fixture-output.txt", metadata_name=None,
                           metadata_fifo_name=None, unreadable_dir=False,
                           archive_dir=False, digest_dir=False, print_payload=False,
                           conflicting_archive_dir=False):
    fixture = build_capture_fixture(
        tmp_path,
        child_behavior="payload",
        git_strategy="commit",
        token=token,
        link=link,
        fifo=fifo,
        fixture_name=fixture_name,
        metadata_name=metadata_name,
        metadata_fifo_name=metadata_fifo_name,
        unreadable_dir=unreadable_dir,
        archive_dir=archive_dir,
        digest_dir=digest_dir,
        print_payload=print_payload,
        conflicting_archive_dir=conflicting_archive_dir,
    )
    (tmp_path / "fixture-output").write_text("captured value: " + payload + "\n")
    return run_capture(fixture), fixture.output


# A string that no output holds, for refusals that are not about token material.
NEVER_PLANTED = "unused-synthetic-token"

REFUSAL_METADATA = {
    "pytest.exit", "started_at", "finished_at", "source_commit", "run_id",
    "task_id", "model", "agent", "replicate", "cost_limit_usd", "region", "effort",
    "plan_sha256", "refused",
}


def assert_refusal_archive(output, *, token, kind):
    scanner = require_scanner()
    assert_publication_layout(output)
    archive = output / "row.tar.gz"
    assert archive.is_file(), "driver left no capture-failure archive"
    digest, name = (output / "row.sha256").read_text().split()
    assert digest == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert name == "row.tar.gz"
    exact_body = token.removeprefix("bedrock-api-key-")
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        assert {member.name for member in members} == REFUSAL_METADATA
        for member in members:
            assert member.isfile()
            content = bundle.extractfile(member).read()
            assert token.encode() not in content
            assert exact_body.encode() not in content
            assert not contains_bedrock_bearer_shape(content, scanner)
        assert bundle.extractfile("refused").read().decode().strip() == kind
        assert bundle.extractfile("effort").read().decode().strip() == "medium"


@pytest.mark.parametrize(("token", "payload"), [
    ("synthetic-exact-token", "synthetic-exact-token"),
    (synthetic_bedrock_token("registered"), synthetic_bedrock_token("payload")),
], ids=["exact-token", "token-shape"])
def test_driver_packs_only_metadata_after_a_token_refusal(tmp_path, token, payload):
    result, output = run_driver_with_output(tmp_path, payload, token=token)

    assert result.returncode == 65
    assert "refusing to pack" in result.stderr
    assert payload not in result.stdout
    assert payload not in result.stderr
    assert_refusal_archive(output, token=token, kind="token-material")


def recorded_stage_mode(log: Path) -> str:
    record = next(
        json.loads(line.removeprefix("stage "))
        for line in log.read_text().splitlines()
        if line.startswith("stage ")
    )
    return record["mode"]


@pytest.mark.parametrize("in_name", [False, True], ids=["contents", "member-name"])
def test_driver_refuses_the_exact_token_body(tmp_path, in_name):
    token = synthetic_bedrock_token()
    body = token.removeprefix("bedrock-api-key-")
    result, output = run_driver_with_output(
        tmp_path,
        "ordinary contents" if in_name else body,
        token=token,
        fixture_name=body if in_name else "fixture-output.txt",
    )

    assert result.returncode == 65
    assert_refusal_archive(output, token=token, kind="token-material")


def test_a_diagnostic_canary_reaches_neither_output_nor_archive(tmp_path):
    planted = synthetic_bedrock_token("diagnostic-canary")
    fixture = build_capture_fixture(
        tmp_path,
        child_behavior="payload",
        git_strategy="commit",
        token=planted,
        print_payload=True,
    )
    (tmp_path / "fixture-output").write_text(planted + "\n")

    result = run_capture(fixture)

    assert result.returncode == 65
    assert_publication_layout(fixture.output)
    assert recorded_stage_mode(fixture.log) == "0o700"
    assert not recorded_stage(fixture.log).exists()
    for path in fixture.output.iterdir():
        assert planted.encode() not in path.read_bytes()
    assert_refusal_archive(fixture.output, token=planted, kind="token-material")


def test_private_stage_is_removed_after_clean_publication(tmp_path):
    fixture = build_capture_fixture(tmp_path, child_behavior="payload", git_strategy="commit")
    (tmp_path / "fixture-output").write_text("ordinary output\n")

    result = run_capture(fixture)

    assert result.returncode == 0, result.stderr + result.stdout
    assert_publication_layout(fixture.output)
    assert recorded_stage_mode(fixture.log) == "0o700"
    assert not recorded_stage(fixture.log).exists()


def test_missing_dev_shm_fails_before_the_child_launches(tmp_path):
    fixture = build_capture_fixture(tmp_path, child_behavior="payload", git_strategy="commit")
    (tmp_path / "fixture-output").write_text("ordinary output\n")
    launcher = tmp_path / "hide-dev-shm.py"
    launcher.write_text(
        "import pathlib, runpy, sys\n"
        "real_is_dir = pathlib.Path.is_dir\n"
        "def hidden_is_dir(self):\n"
        "    if str(self) == '/dev/shm':\n"
        "        return False\n"
        "    return real_is_dir(self)\n"
        "pathlib.Path.is_dir = hidden_is_dir\n"
        f"sys.argv = ['run_capture_row.py', '--plan', {str(fixture.plan)!r}, "
        f"'--row', 'P001', '--output', {str(fixture.output)!r}]\n"
        f"runpy.run_path({str(fixture.project / 'scripts' / 'run_capture_row.py')!r}, "
        "run_name='__main__')\n"
    )

    result = subprocess.run(
        [sys.executable, str(launcher)],
        cwd=fixture.project, env=fixture.env, capture_output=True, text=True,
        timeout=60, check=False,
    )

    assert result.returncode != 0, result.stdout + result.stderr
    assert not fixture.output.exists()
    assert not fixture.log.exists()


def test_a_checkout_whose_commit_cannot_be_read_starts_no_run(tmp_path):
    """The archive names its source commit, so such a checkout is refused before the paid run."""
    fixture = build_capture_fixture(tmp_path, child_behavior="payload", git_strategy="constant")
    (fixture.project / "fake-bin" / "git").write_text(
        "#!/bin/sh\necho 'fatal: not a git repository' >&2\nexit 128\n")
    (tmp_path / "fixture-output").write_text("nothing\n")

    result = run_capture(fixture)

    assert not fixture.log.exists(), "uv or pytest ran before the source commit was read"
    assert result.returncode == 1, result.stdout + result.stderr
    assert "source commit" in result.stderr
    assert not fixture.output.exists()


def test_bedrock_bearer_accepts_the_generator_alphabet():
    assert BEDROCK_BEARER.fullmatch("Abc123+/=-")
    assert not BEDROCK_BEARER.fullmatch("contains space")
    assert not BEDROCK_BEARER.fullmatch("")


@pytest.mark.parametrize(("content", "expected"), [
    (synthetic_bedrock_token().encode(), True),
    (("bedrock-api-key-" + "A" * 128).encode(), False),
    (b"bedrock-api-key-x", False),
])
def test_shape_scan_uses_gitleaks_bedrock_rule(content, expected):
    assert contains_bedrock_bearer_shape(content, require_scanner()) is expected


def test_gitleaks_exit_code_126_means_a_finding_not_an_operational_error():
    gitleaks = shutil.which("gitleaks")
    assert gitleaks is not None
    base = [gitleaks, "--enable-rule", "aws-amazon-bedrock-api-key-short-lived",
            "--exit-code", "126", "--no-banner", "--log-level", "error", "--redact=100"]
    finding = subprocess.run([*base, "stdin"], input=synthetic_bedrock_token().encode(),
                             capture_output=True, check=False)
    clean = subprocess.run([*base, "stdin"], input=b"ordinary output", capture_output=True, check=False)
    error = subprocess.run([*base, "dir", "/definitely/not/a/capture-path"], capture_output=True, check=False)
    assert finding.returncode == 126, finding.stderr.decode(errors="replace")
    assert clean.returncode == 0, clean.stderr.decode(errors="replace")
    assert error.returncode not in (0, 126)


def test_a_scanner_failure_after_launch_publishes_no_refusal(tmp_path):
    fixture = build_capture_fixture(tmp_path, child_behavior="payload", git_strategy="commit")
    (tmp_path / "fixture-output").write_text("ordinary output\n")
    broken_config = tmp_path / "broken-gitleaks.toml"
    broken_config.write_text("not valid toml [[[\n")
    fixture.env["GITLEAKS_CONFIG"] = str(broken_config)

    result = run_capture(fixture)

    assert result.returncode == 1, result.stdout + result.stderr
    assert not fixture.output.exists()
    assert fixture.log.exists()


def test_a_dead_scan_rule_publishes_no_refusal(tmp_path):
    fixture = build_capture_fixture(tmp_path, child_behavior="payload", git_strategy="commit")
    (tmp_path / "fixture-output").write_text("ordinary output\n")
    inert_config = tmp_path / "inert-gitleaks.toml"
    inert_config.write_text(
        'title = "inert"\n'
        "[[rules]]\n"
        'id = "aws-amazon-bedrock-api-key-short-lived"\n'
        'description = "inert stand-in"\n'
        "regex = '''zzz-never-matches-zzz'''\n"
    )
    fixture.env["GITLEAKS_CONFIG"] = str(inert_config)

    result = run_capture(fixture)

    assert result.returncode == 1, result.stdout + result.stderr
    assert not fixture.output.exists()
    assert fixture.log.exists()


def test_a_planted_stage_config_still_refuses_token_shaped_output(tmp_path):
    ambient = synthetic_bedrock_token("ambient")
    stale = synthetic_bedrock_token("stale-in-evidence")
    fixture = build_capture_fixture(
        tmp_path, child_behavior="payload", git_strategy="commit", token=ambient,
        plant_config=True,
    )
    (tmp_path / "fixture-output").write_text(stale + "\n")

    result = run_capture(fixture)

    assert result.returncode == 65, result.stdout + result.stderr
    assert_refusal_archive(fixture.output, token=ambient, kind="token-material")


def test_a_token_shaped_string_in_binary_output_is_refused(tmp_path):
    ambient = synthetic_bedrock_token("ambient")
    stale = synthetic_bedrock_token("stale-in-binary")
    fixture = build_capture_fixture(
        tmp_path, child_behavior="payload", git_strategy="commit", token=ambient,
        binary_payload=True,
    )
    (tmp_path / "fixture-output").write_text(stale + "\n")

    result = run_capture(fixture)

    assert result.returncode == 65, result.stdout + result.stderr
    assert_refusal_archive(fixture.output, token=ambient, kind="token-material")


def test_a_cwd_planted_config_still_refuses_token_shaped_output(tmp_path):
    ambient = synthetic_bedrock_token("ambient")
    stale = synthetic_bedrock_token("stale-by-cwd-config")
    fixture = build_capture_fixture(
        tmp_path, child_behavior="payload", git_strategy="commit", token=ambient,
        cwd_config=True,
    )
    (tmp_path / "fixture-output").write_text(stale + "\n")

    result = run_capture(fixture)

    assert result.returncode == 65, result.stdout + result.stderr
    assert_refusal_archive(fixture.output, token=ambient, kind="token-material")


def test_a_shadow_tool_on_the_path_cannot_replace_the_packer(tmp_path):
    fixture = build_capture_fixture(
        tmp_path, child_behavior="payload", git_strategy="commit", shadow_tools=True,
    )
    (tmp_path / "fixture-output").write_text("ordinary output\n")

    result = run_capture(fixture)

    assert result.returncode == 0, result.stdout + result.stderr
    assert_publication_layout(fixture.output)
    assert "shadow " not in result.stderr


def test_an_archive_scan_failure_returns_one_and_publishes_nothing(tmp_path):
    fixture = build_capture_fixture(
        tmp_path, child_behavior="payload", git_strategy="commit", prescan_dir=True,
    )
    (tmp_path / "fixture-output").write_text("ordinary output\n")

    result = run_capture(fixture)

    assert result.returncode == 1, result.stdout + result.stderr
    assert not fixture.output.exists()


def test_a_stand_in_scanner_with_the_pinned_version_is_refused_before_launch(tmp_path):
    planted = synthetic_bedrock_token("pin-hole")
    fixture = build_capture_fixture(
        tmp_path, child_behavior="payload", git_strategy="commit", token=planted,
    )
    (tmp_path / "fixture-output").write_text(planted + "\n")
    stub = fixture.project / "fake-bin" / "gitleaks"
    stub.write_text("#!/bin/sh\nprintf '8.30.1\\n'\n")
    stub.chmod(0o755)

    result = run_capture(fixture)

    assert result.returncode != 0, result.stdout + result.stderr
    assert not fixture.output.exists()
    assert not fixture.log.exists()


def test_a_shadow_scanner_planted_mid_row_cannot_spoof_the_verdicts(tmp_path):
    registered = synthetic_bedrock_token("registered")
    payload = synthetic_bedrock_token("shadowed-shape")
    fixture = build_capture_fixture(
        tmp_path, child_behavior="payload", git_strategy="commit", token=registered,
        shadow_scanner=True, shadow_passes=payload,
    )
    (tmp_path / "fixture-output").write_text(payload + "\n")

    result = run_capture(fixture)

    assert result.returncode == 65, (
        "a shadow scanner planted mid-row served the scan verdicts and the "
        f"row published clean: rc={result.returncode} "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "refusing to pack" in result.stderr
    assert_refusal_archive(fixture.output, token=registered, kind="token-material")


def test_driver_fails_before_launch_when_gitleaks_is_missing(tmp_path):
    fixture = build_capture_fixture(tmp_path, child_behavior="payload", git_strategy="commit")
    (tmp_path / "fixture-output").write_text("ordinary output\n")
    # Only the other tools the driver resolves, so the test holds wherever the host's gitleaks is installed.
    tools = tmp_path / "tools-without-gitleaks"
    tools.mkdir()
    for name in ("timeout", "git", "tar", "chmod"):
        found = shutil.which(name)
        assert found is not None, name
        (tools / name).symlink_to(found)
    fixture.env["PATH"] = os.pathsep.join([str(fixture.project / "fake-bin"), str(tools)])
    assert shutil.which("gitleaks", path=fixture.env["PATH"]) is None

    result = run_capture(fixture)

    assert result.returncode != 0
    assert "gitleaks 8.30.1 binary is required" in result.stderr
    assert not fixture.output.exists()
    assert not fixture.log.exists()


@pytest.mark.parametrize("payload", [
    "ordinary captured output",
    "bedrock-api-key-x",
    "bedrock-api-key-" + "s" * 99,
    "bedrock-api-key-" + "A" * 128,
])
def test_driver_packs_an_output_without_token_material(tmp_path, payload):
    result, output = run_driver_with_output(tmp_path, payload)

    assert result.returncode == 0, result.stderr + result.stdout
    assert_publication_layout(output)


def test_driver_packs_only_metadata_when_output_is_unsafe(tmp_path):
    exact = "synthetic-exact-token"
    result, output = run_driver_with_output(
        tmp_path, exact, token=exact, link=True,
    )

    assert result.returncode == 65
    assert "could not safely read row output" in result.stderr
    assert exact not in result.stdout
    assert exact not in result.stderr
    assert_refusal_archive(output, token=exact, kind="unsafe-output")


def test_driver_refuses_a_token_in_an_output_path(tmp_path):
    token = synthetic_bedrock_token()
    result, output = run_driver_with_output(
        tmp_path, "ordinary contents", token=token, fixture_name=token,
    )

    assert result.returncode == 65
    assert_refusal_archive(output, token=token, kind="token-material")


def test_driver_packs_only_metadata_when_output_has_a_fifo(tmp_path):
    result, output = run_driver_with_output(tmp_path, "ordinary contents", fifo=True)

    assert result.returncode == 65
    assert_refusal_archive(output, token=NEVER_PLANTED, kind="unsafe-output")


@pytest.mark.parametrize("metadata_name", ["started_at", "refused", "pytest.exit"])
def test_driver_does_not_pack_a_symlinked_metadata_file(tmp_path, metadata_name):
    result, output = run_driver_with_output(
        tmp_path, "metadata target", metadata_name=metadata_name,
    )

    if metadata_name == "pytest.exit":
        assert result.returncode == 0, result.stdout + result.stderr
        assert_publication_layout(output)
        assert archive_member(output, "pytest.exit") == b"0\n"
    else:
        assert result.returncode == 65
        assert_refusal_archive(output, token=NEVER_PLANTED, kind="unsafe-output")
    assert (tmp_path / "fixture-output").read_text() == "captured value: metadata target\n"


def test_driver_replaces_a_fifo_metadata_file_with_regular_metadata(tmp_path):
    result, output = run_driver_with_output(
        tmp_path, "metadata target", metadata_fifo_name="pytest.exit",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert_publication_layout(output)
    assert archive_member(output, "pytest.exit") == b"0\n"
    assert (tmp_path / "fixture-output").read_text() == "captured value: metadata target\n"


def test_driver_refuses_a_token_shape_in_output_path_without_exact_token(tmp_path):
    shaped = synthetic_bedrock_token("ambient")
    result, output = run_driver_with_output(
        tmp_path, "ordinary contents", token=shaped,
        fixture_name=synthetic_bedrock_token("member-name"),
    )

    assert result.returncode == 65
    assert_refusal_archive(output, token=shaped, kind="token-material")


def test_driver_packs_only_metadata_when_a_directory_is_unreadable(tmp_path):
    fixture = build_capture_fixture(
        tmp_path, child_behavior="payload", git_strategy="commit", unreadable_dir=True,
    )
    (tmp_path / "fixture-output").write_text("ordinary contents\n")
    stage = None
    try:
        result = run_capture(fixture)
        stage = recorded_stage(fixture.log)
        assert result.returncode == 65
        assert_refusal_archive(fixture.output, token=NEVER_PLANTED, kind="unsafe-output")
        assert not stage.exists()
    finally:
        if stage is not None and stage.exists():
            (stage / "evidence" / "locked").chmod(0o700)


@pytest.mark.parametrize("conflict", ["archive_dir", "digest_dir"])
def test_driver_does_not_replace_a_directory_at_a_deliverable_path(tmp_path, conflict):
    result, output = run_driver_with_output(
        tmp_path, "ordinary contents", **{conflict: True},
    )

    assert result.returncode == 65
    assert_refusal_archive(output, token=NEVER_PLANTED, kind="unsafe-output")


def test_a_double_deliverable_collision_prints_the_refusal_line(tmp_path):
    result, output = run_driver_with_output(
        tmp_path, "ordinary contents", archive_dir=True, conflicting_archive_dir=True,
    )

    assert result.returncode == 65, (
        "the double deliverable collision escaped the refusal handling: "
        f"rc={result.returncode} stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "refusing to publish" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


def test_driver_refuses_to_overwrite_an_existing_output(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    sentinel = output / "keep.txt"
    sentinel.write_text("keep\n")
    fixture = build_capture_fixture(tmp_path, child_behavior="payload", git_strategy="commit")
    (tmp_path / "fixture-output").write_text("ordinary contents\n")

    result = run_capture(fixture)

    assert result.returncode == 65
    assert sentinel.read_text() == "keep\n"
    assert not (output / "row.tar.gz").exists()


def test_driver_refuses_an_exact_token_in_an_output_path(tmp_path):
    exact = "synthetic-exact-token"
    result, output = run_driver_with_output(
        tmp_path, "ordinary contents", token=exact, fixture_name=exact,
    )

    assert result.returncode == 65
    assert_refusal_archive(output, token=exact, kind="token-material")
