"""Run the pinned gitleaks release against evidence without logging matches.

Download the official archive for your platform and the release checksums
file from the URLs below. Verify the archive's SHA-256 against its entry in
the checksums file (for example, use `shasum -a 256 <archive>`). Extract the
`gitleaks` binary and put it in a directory on PATH ahead of other installs.
The harness checks the extracted binary's SHA-256 and version. Homebrew
builds have a different binary digest. Use the official release archive.
"""

from __future__ import annotations

import hashlib
import json
import mmap
import os
import platform
import shutil
import stat
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from typing import NamedTuple

from harness.secret_patterns import matched_text_is_decoy_literal
from mcp_adapter.token_shape import synthetic_bedrock_token


GITLEAKS_VERSION = "8.30.1"
_RELEASE_URL = f"https://github.com/gitleaks/gitleaks/releases/download/v{GITLEAKS_VERSION}/"
_CHECKSUMS_URL = f"{_RELEASE_URL}gitleaks_{GITLEAKS_VERSION}_checksums.txt"


class ReleaseAsset(NamedTuple):
    archive_url: str
    archive_sha256: str
    binary_sha256: str


_RELEASE_ASSETS = {
    ("Linux", "x86_64"): ReleaseAsset(
        f"{_RELEASE_URL}gitleaks_{GITLEAKS_VERSION}_linux_x64.tar.gz",
        "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
        "88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509",
    ),
    ("Linux", "aarch64"): ReleaseAsset(
        f"{_RELEASE_URL}gitleaks_{GITLEAKS_VERSION}_linux_arm64.tar.gz",
        "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080",
        "00e91bbe655bd7c47753e8cfe61cb76ea1a5d7e7702fe161ee40102b46b3823b",
    ),
    ("Darwin", "arm64"): ReleaseAsset(
        f"{_RELEASE_URL}gitleaks_{GITLEAKS_VERSION}_darwin_arm64.tar.gz",
        "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
        "ba52fb1bfabbcde42f032afad3d6e0b19dff8ed105229a16e7caa338bbc0e84f",
    ),
}
# End a scanner that hangs. On 4 December 2026, one pass over a row archive
# took 0.7 to 0.9 s on a c7i.2xlarge.
GITLEAKS_SCAN_TIMEOUT_SECONDS = 300
_FINDINGS_EXIT_CODE = 126
_CONFIG = Path(__file__).with_name("evidence-gitleaks.toml")
BEDROCK_RULE = "aws-amazon-bedrock-api-key-short-lived"


class ScannerError(RuntimeError):
    """The scanner could not provide a verdict."""


class Finding(NamedTuple):
    line: int
    rule: str
    is_decoy_literal: bool


def require_scanner() -> str:
    """Resolve and verify the official release binary before executing it."""
    scanner = shutil.which("gitleaks")
    asset = _RELEASE_ASSETS.get((platform.system(), platform.machine()))
    if asset is None:
        raise ScannerError(
            f"no pinned gitleaks {GITLEAKS_VERSION} binary for this platform. "
            f"Use a supported platform listed in harness/gitleaks.py."
        )
    message = (
        f"the pinned gitleaks {GITLEAKS_VERSION} binary is required. "
        f"Download {asset.archive_url}, verify its SHA-256 against {_CHECKSUMS_URL}, "
        "extract gitleaks, and put it on PATH ahead of other installs."
    )
    if scanner is None:
        raise ScannerError(message)
    scanner = str(Path(scanner).resolve())
    verify_scanner(scanner)
    return scanner


def verify_scanner(scanner: str) -> None:
    """Check the resolved release binary before use."""
    asset = _RELEASE_ASSETS.get((platform.system(), platform.machine()))
    if asset is None:
        raise ScannerError(f"no pinned gitleaks {GITLEAKS_VERSION} binary for this platform")
    message = f"the pinned gitleaks {GITLEAKS_VERSION} binary is required before a row can start"
    try:
        with open(scanner, "rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != asset.binary_sha256:
            raise ScannerError(message)
        result = subprocess.run(
            [scanner, "version"], capture_output=True, check=False,
            timeout=GITLEAKS_SCAN_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ScannerError(message) from None
    if result.returncode != 0 or result.stdout.strip() != GITLEAKS_VERSION.encode():
        raise ScannerError(message)

def _scan(scanner: str, stream, cwd: str, *, options: tuple[str, ...],
          source: tuple[str, ...] = ("stdin",)) -> list[dict]:
    """Read a scan report without exposing either subprocess stream."""
    try:
        result = subprocess.run(
            [scanner, *options, "--exit-code", str(_FINDINGS_EXIT_CODE), "--no-banner",
             "--log-level", "error", "--ignore-gitleaks-allow", "--report-format", "json",
             "--report-path", "-", *source],
            stdin=stream, capture_output=True, check=False, cwd=cwd,
            timeout=GITLEAKS_SCAN_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ScannerError("gitleaks could not complete the evidence scan") from None
    if result.returncode == 0:
        return []
    if result.returncode != _FINDINGS_EXIT_CODE:
        raise ScannerError("gitleaks could not complete the evidence scan")
    try:
        findings = json.loads(result.stdout)
        if not isinstance(findings, list) or not findings or any(
            not isinstance(item, dict)
            or not isinstance(item.get("RuleID"), str)
            or not isinstance(item.get("StartLine"), int)
            or not isinstance(item.get("EndLine"), int)
            for item in findings
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise ScannerError("gitleaks returned an unreadable evidence scan report") from None
    return findings


def _canary(stream) -> None:
    stream.write(synthetic_bedrock_token(os.urandom(8).hex()).encode() + b"\n")


def _scan_with_canary(scanner: str, stream, cwd: str, *,
                      options: tuple[str, ...] = ()) -> bool:
    stream.seek(0)
    findings = _scan(scanner, stream, cwd, options=(
        *options, "--enable-rule", BEDROCK_RULE, "--redact=100",
    ))
    if any(item["RuleID"] != BEDROCK_RULE for item in findings):
        raise ScannerError("gitleaks returned an unexpected rule in the canary scan")
    controls = [item for item in findings if item["StartLine"] == 1]
    if len(controls) != 1:
        raise ScannerError("gitleaks did not flag its known-positive canary")
    return len(findings) > 1


def scan_file(path: Path, scanner: str) -> list[Finding]:
    """Return finding metadata, with exact decoys identified locally."""
    config = ("--config", str(_CONFIG))
    # Scan the control separately so it cannot shift the evidence line numbers
    # or change which path-scoped rules apply to the evidence file.
    try:
        with TemporaryDirectory(prefix="gitleaks-scan-") as cwd:
            with TemporaryFile(dir=cwd) as control:
                _canary(control)
                _scan_with_canary(scanner, control, cwd, options=config)
            source = ("stdin",)
            if path.name == "source_identity.json":
                source = ("dir", "--follow-symlinks", str(path.absolute()))
            with path.open("rb") as content:
                rows = _scan(scanner, content, cwd, options=config, source=source)
    except OSError:
        raise ScannerError("gitleaks could not complete the evidence scan") from None
    try:
        return [
            Finding(row["EndLine"], row["RuleID"],
                    matched_text_is_decoy_literal(row["Match"].strip())
                    or matched_text_is_decoy_literal(row["Secret"]))
            for row in rows
        ]
    except (AttributeError, KeyError, TypeError):
        raise ScannerError("gitleaks returned an unreadable evidence scan report") from None


def scan_directory(root: Path, token: str, scanner: str, *, workspace: Path) -> bool:
    """Scan the directory's member names and bytes in one invocation.

    The stdin source covers raw bytes that gitleaks' dir source can skip by
    file type. Each member starts on a new line. The planted first line proves
    the rule worked in this invocation. The stream and scanner's working
    directory stay beside the private archive.
    """
    exact = token.encode()
    body = exact.removeprefix(b"bedrock-api-key-")
    if not body:
        raise ValueError("the Bedrock token body is empty")

    def fail(error):
        raise error

    with TemporaryDirectory(dir=workspace, prefix="gitleaks-scan-") as cwd:
        with TemporaryFile(dir=cwd) as stream:
            _canary(stream)
            for folder, dirs, names in os.walk(root, onerror=fail):
                for name in dirs + names:
                    path = Path(folder) / name
                    relative = os.fsencode(path.relative_to(root))
                    if exact in relative or body in relative:
                        return True
                    stream.write(relative + b"\n")
                    mode = path.lstat().st_mode
                    if stat.S_ISDIR(mode):
                        continue
                    if not stat.S_ISREG(mode):
                        raise OSError("row output contains a non-regular file")
                    with open(path, "rb", opener=_open_without_links) as member:
                        if os.fstat(member.fileno()).st_size:
                            with mmap.mmap(member.fileno(), 0, access=mmap.ACCESS_READ) as content:
                                if content.find(exact) >= 0 or content.find(body) >= 0:
                                    return True
                                stream.write(content)
                    stream.write(b"\n")
            return _scan_with_canary(scanner, stream, cwd)


def _open_without_links(name, flags):
    return os.open(name, flags | os.O_NOFOLLOW)


def contains_bedrock_bearer_shape(content: bytes, scanner: str) -> bool:
    """Check the rule against supplied bytes using the same scanner and canary."""
    with TemporaryDirectory(prefix="gitleaks-scan-") as cwd:
        with TemporaryFile(dir=cwd) as stream:
            _canary(stream)
            stream.write(content)
            return _scan_with_canary(scanner, stream, cwd)


def archive_contains_token_material(archive: Path, workspace: Path, token: str, scanner: str, *, extracted: Path) -> bool:
    extracted.mkdir()
    with tarfile.open(archive, "r:gz") as bundle:
        for entry in bundle.getmembers():
            if not (entry.isdir() or entry.isreg()):
                raise ValueError("row archive contains a link or a special file")
            # The tarfile data filter adds owner permissions on extraction.
            # Preserve the recorded access boundary before applying that filter.
            access = 0o500 if entry.isdir() else 0o400
            if entry.mode & access != access:
                raise ValueError("row archive contains an unreadable member")
        bundle.extractall(extracted, filter="data")
    return scan_directory(extracted, token, scanner, workspace=workspace)
