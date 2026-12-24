import os
from pathlib import Path
import sys

import pytest


# Checked pytest 9.0.3: its exit code combines failed assertions and
# unexpected exceptions; its typed phase reports distinguish them.
class Assessment:
    def __init__(self):
        self.phases = []

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        report = outcome.get_result()
        if report.when == "call" and report.failed and call.excinfo is not None:
            value = "wrong" if call.excinfo.errisinstance(AssertionError) else "invalid"
        elif report.passed:
            value = "passed"
        else:
            value = "invalid"
        if hasattr(report, "wasxfail"):
            value = "invalid"
        self.phases.append((report.when, value))


assessment = Assessment()
status = pytest.main(sys.argv[1:], plugins=[assessment])
if status not in (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED):
    sys.exit(status)

if assessment.phases == [("setup", "passed"), ("call", "passed"), ("teardown", "passed")]:
    reward = "1.0" if status == pytest.ExitCode.OK else None
elif assessment.phases == [("setup", "passed"), ("call", "wrong"), ("teardown", "passed")]:
    reward = "0.0" if status == pytest.ExitCode.TESTS_FAILED else None
else:
    reward = None

if reward is None:
    sys.exit(42)
Path(os.environ["ASSESSMENT_PATH"]).write_text(reward + "\n")
