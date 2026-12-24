"""Harbor 0.25.0's reading of a trial, which the archive verifier compares with each launch record.

scripts/verify_capture_archive.py reads a trial through Harbor's TrialPaths and TrialResult, rebuilds
the launch record's failure_cause and reward_valid with mcp_adapter.run_evidence.format_completed_launch,
and fails the row when launch.json disagrees. The expected readings below are the ones that
mcp_adapter/README.md documents, so a Harbor release that reads an exception differently fails here,
naming the exception, instead of moving rows between capture-pass and capture-fail.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harbor.models.trial.error_policy import ERROR_POLICIES
from harbor.models.trial.paths import TrialPaths
from harbor.models.trial.result import TrialResult

PROJECT = Path(__file__).resolve().parents[1]
CAPTURE = PROJECT / "evidence/trace-testbed-2026-10-29/captures/mcp-8b238ff200234896a6df659fd3847b93"
# mcp_adapter/README.md, the table of trial endings: each exception type it names and Harbor's cause.
DOCUMENTED_CAUSES = {
    "RewardFileNotFoundError": "verifier_failed",
    "RewardFileEmptyError": "verifier_failed",
    "VerifierOutputParseError": "verifier_failed",
    "VerifierTimeoutError": "verifier_failed",
    "NonZeroAgentExitCodeError": "unclassified",
    "UnknownApiError": "model_provider_failed",
    "CancelledError": "cancelled",
}


def retained_reading(exception_type: str | None) -> TrialResult:
    """The retained Sonnet trial, found the way the verifier finds it, with one recorded exception."""
    (trial,) = [path for path in (CAPTURE / "harbor").iterdir() if path.is_dir()]
    document = json.loads(TrialPaths(trial).result_path.read_text())
    assert document["verifier_result"]["rewards"], "the retained trial recorded a reward"
    document["exception_info"] = None if exception_type is None else {
        "exception_type": exception_type,
        "exception_message": f"{exception_type} recorded for this test",
        "exception_traceback": "",
        "occurred_at": document["finished_at"],
    }
    return TrialResult.model_validate(document)


def test_a_trial_that_recorded_no_exception_has_a_valid_reward_and_no_cause():
    trial = retained_reading(None)
    assert (trial.failure_cause, trial.reward_valid) == (None, True)


@pytest.mark.parametrize("exception_type", sorted(DOCUMENTED_CAUSES))
def test_each_documented_exception_has_its_documented_cause(exception_type):
    assert retained_reading(exception_type).failure_cause.value == DOCUMENTED_CAUSES[exception_type]


@pytest.mark.parametrize("exception_type", [name for name, cause in DOCUMENTED_CAUSES.items()
                                            if cause == "verifier_failed"])
def test_a_verifier_that_wrote_no_readable_reward_invalidates_the_reward(exception_type):
    assert retained_reading(exception_type).reward_valid is False


def test_the_reward_stays_valid_exactly_for_the_agent_s_own_endings():
    """README: reward_valid is true when a reward was recorded and every recorded exception is one that
    Harbor attributes to the agent itself, an exhausted budget or a refusal, the causes named agent_*.
    Every exception type Harbor lists, and one it does not list, is read through the same trial."""
    mismatched = []
    for exception_type in [*sorted(ERROR_POLICIES), "ExceptionHarborDoesNotList"]:
        trial = retained_reading(exception_type)
        if trial.reward_valid != trial.failure_cause.value.startswith("agent_"):
            mismatched.append(f"{exception_type}: {trial.failure_cause.value}, reward_valid {trial.reward_valid}")
    assert len(ERROR_POLICIES) > len(DOCUMENTED_CAUSES)
    assert not mismatched, mismatched
