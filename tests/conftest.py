"""Fixtures and options for capture-campaign tests."""

import pytest

from mcp_adapter.capture_plan import read_registered_rows


def pytest_addoption(parser):
    group = parser.getgroup("capture campaign")
    group.addoption("--capture-plan", help="the committed capture-campaign plan.json")
    group.addoption("--capture-row", help="the one registered row to execute")


def pytest_configure(config):
    if config.getoption("--capture-row") and not config.getoption("--capture-plan"):
        raise pytest.UsageError("--capture-row requires --capture-plan")


def pytest_generate_tests(metafunc):
    plan_path = metafunc.config.getoption("--capture-plan")
    if not plan_path:
        return
    selected_row = metafunc.config.getoption("--capture-row")
    if selected_row:
        selection = read_registered_rows(plan_path, row_id=selected_row)
        rows = [row for row in selection.rows if row["driver"]["node"] == metafunc.function.__name__]
    else:
        selection = read_registered_rows(plan_path, node=metafunc.function.__name__)
        rows = selection.rows
    if rows:
        metafunc.parametrize("capture_row", rows, ids=[row["row_id"] for row in rows])


@pytest.fixture
def capture_row(request):
    if request.config.getoption("--capture-plan") and getattr(request, "param", None) is None:
        raise ValueError("a capture-plan invocation is not parametrized with a registered row")
    return getattr(request, "param", None)
