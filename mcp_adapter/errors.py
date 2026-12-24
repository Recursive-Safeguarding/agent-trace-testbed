"""Typed exception hierarchy for the MCP adapter.

Fail-loud only: no tool in mcp_adapter.server returns `None`, an empty object,
or a `{"error": ...}` dict to signal failure. The MCP SDK passes a ToolError's
text to the client and masks other exceptions, so server.py translates the
exceptions below into ToolError.
"""

from __future__ import annotations


class McpAdapterError(Exception):
    """Base for every mcp_adapter-raised error."""


class UnknownTaskError(McpAdapterError):
    """Raised when a tool is given a task_id that does not exist under tasks_parent."""


class RunNotFoundError(McpAdapterError):
    """Raised when a run_id is malformed or names no recorded run."""


class RunPendingError(McpAdapterError):
    """Raised when a run was launched and has not finished: no outcome is recorded yet."""


class PreflightFailedError(McpAdapterError):
    """Raised when startup configuration or a launch precondition is not met.

    The preconditions are the task catalogue, the Bedrock authentication and
    region, and the inference endpoint.
    """


class TrialFailedError(McpAdapterError):
    """Raised when a Harbor trial ended with its own exception and left no agent trace.

    The trial's recorded exception is the cause (an environment that would not
    start, for one); the missing trace is only what that cause left behind.
    """

    def __init__(self, exception_type: str, exception_message: str) -> None:
        super().__init__(f"{exception_type}: {exception_message}")
        self.exception_type = exception_type
        self.exception_message = exception_message
