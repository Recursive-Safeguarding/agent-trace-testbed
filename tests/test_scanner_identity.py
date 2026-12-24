"""Scanner identity failures follow the module's own error contract."""

from __future__ import annotations

import pytest

from harness.gitleaks import (
    GITLEAKS_VERSION,
    ScannerError,
    require_scanner,
)


@pytest.mark.parametrize(
    "version_line",
    ["0.0.0", GITLEAKS_VERSION],
    ids=["version-mismatch", "digest-mismatch"],
)
def test_an_identity_failure_is_catchable_as_scanner_error(
    tmp_path, monkeypatch, version_line
):
    """Every scanner-identity refusal raises ScannerError, so a caller that
    catches the module's documented type (ScannerError: "the Bedrock scanner
    itself failed, which is not row evidence") never meets a bare traceback."""
    stub_bin = tmp_path / "stub-bin"
    stub_bin.mkdir()
    stub = stub_bin / "gitleaks"
    stub.write_text("#!/bin/sh\nprintf '%s\\n' '" + version_line + "'\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(stub_bin))

    with pytest.raises(ScannerError):
        require_scanner()
