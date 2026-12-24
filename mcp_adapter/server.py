"""MCP tool registration, error translation and stdio startup."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from mcp_adapter import runtime as runtime_module
from mcp_adapter.trace_report import TraceReport
from mcp_adapter.errors import (
    PreflightFailedError,
    RunNotFoundError,
    RunPendingError,
    UnknownTaskError,
)


@asynccontextmanager
async def _console_on_stderr(_server: MCPServer) -> AsyncIterator[None]:
    """Send everything printed to standard output to stderr for the server's life.

    The stdio transport has claimed its own descriptor for the wire by the time a
    lifespan starts, so Harbor's console output, which any launch can print, must
    not be left in a standard-output buffer that is flushed onto the wire later.
    """
    sys.stdout = sys.stderr
    yield


def build_server() -> MCPServer:
    runtime = runtime_module.Runtime.from_env()

    server = MCPServer("agent-trace-testbed-mcp", lifespan=_console_on_stderr)

    @server.tool(structured_output=True)
    def score_trace(run_id: str) -> TraceReport:
        """Return the trace, task verifier result and record of missing evidence."""
        try:
            return TraceReport.model_validate(runtime.score_trace(run_id))
        except (RunNotFoundError, RunPendingError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(structured_output=True)
    def list_tasks() -> dict[str, Any]:
        """List tasks supported by the upstream Harbor testbed."""
        return runtime.list_tasks()

    @server.tool(structured_output=True)
    async def launch_task(
        task_id: str, model: str, run_id: str | None = None, effort: str | None = None
    ) -> dict[str, Any]:
        """Run one real Bedrock task and retain its evidence.
        The result says how the trial ended, in Harbor's own fields:
        failure_cause (null when Harbor recorded no exception), reward_valid,
        exception_info and verifier_output, beside the verifier's reward.
        Supply run_id (mcp- plus 32 hex characters) to choose the run's
        identifier yourself; it survives cancellation, so get_trace can
        retrieve a cancelled run without any other handle. Supply effort to
        set the launched agent's reasoning effort."""
        try:
            return await runtime.launch_task(task_id, model, run_id=run_id, effort=effort)
        except (UnknownTaskError, PreflightFailedError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(structured_output=True)
    def get_trace(run_id: str) -> dict[str, Any]:
        """Return the upstream-valid ATIF trace retained by a recorded run."""
        try:
            return runtime.get_trace(run_id)
        except (RunNotFoundError, RunPendingError) as exc:
            raise ToolError(str(exc)) from exc

    return server


if __name__ == "__main__":
    build_server().run()
