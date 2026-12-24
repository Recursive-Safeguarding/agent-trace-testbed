"""Record the real SDK stdio stream without implementing MCP transport logic."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys


@asynccontextmanager
async def recorded_stdio(project, transcript, stderr_path, *, trial):
    from anyio.abc import ObjectReceiveStream, ObjectSendStream
    from mcp.client.stdio import StdioServerParameters, stdio_client

    from mcp_adapter.run_evidence import _redact_record, _scrub_file

    # The server inherits this environment, so its key can reach any frame. The
    # key is read once, here, for the transcript and for the server's stderr.
    secrets = [token] if (token := os.environ.get("AWS_BEARER_TOKEN_BEDROCK")) else []

    def wire(direction, message, **extra):
        frame = (message.message.model_dump(mode="json", by_alias=True, exclude_none=True)
                 if not isinstance(message, Exception)
                 else {"transport_error_type": type(message).__name__})
        # The retained line is a scrubbed decoded copy; the stream carries the original.
        line = _redact_record({"observed_at": datetime.now(timezone.utc).isoformat(),
            "trial": trial, "direction": direction, "message": frame, **extra}, secrets)
        with transcript.open("a") as output:
            output.write(json.dumps(line) + "\n")

    class Receive(ObjectReceiveStream):
        def __init__(self, stream):
            self.stream = stream

        async def receive(self):
            message = await self.stream.receive()
            wire("server_to_client", message)
            return message

        async def aclose(self):
            await self.stream.aclose()

    class Send(ObjectSendStream):
        def __init__(self, stream):
            self.stream = stream

        async def send(self, message):
            wire("client_to_server", message)
            try:
                await self.stream.send(message)
            except BaseException as exc:
                wire("client_to_server_error", message, error_type=type(exc).__name__)
                raise
            wire("client_to_server_sent", message)

        async def aclose(self):
            await self.stream.aclose()

    parameters = StdioServerParameters(command=sys.executable,
        args=["-m", "mcp_adapter.server"], cwd=project, env=dict(os.environ))
    try:
        with stderr_path.open("w") as stderr:
            async with stdio_client(parameters, errlog=stderr) as (reader, writer):
                yield Receive(reader), Send(writer)
    finally:
        # The server's diagnostics can echo the key; the retained file gets the
        # scrub the run's own records get.
        _scrub_file(Path(stderr_path), secrets)
