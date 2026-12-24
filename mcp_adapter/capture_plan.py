"""Read registered capture rows and bind them to the exact plan bytes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, field_validator, model_validator

from mcp_adapter.model_policy import takes_reasoning_effort, validate_live_model


ROW_FIELDS = ("row_id", "registered_node_id", "run_id", "task_id", "model", "agent", "replicate", "driver")
DRIVER_FIELDS = ("node", "env", "outer_guard_seconds", "kill_grace_seconds")
SETTINGS_FIELDS = ("ordinary_deadline_seconds", "cost_limit_usd", "region", "fresh_retrieval_deadline_seconds")
# Retained-archive checks also read scenario plans without dispatch settings.
LIVE_SETTINGS_FIELDS = SETTINGS_FIELDS + ("offline_switches",)
NonemptyText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)]
_nonempty_text = TypeAdapter(NonemptyText)


def configuration_text(value: object) -> str:
    """Validate a retained configuration field before using it as evidence."""
    text = _nonempty_text.validate_python(value)
    if not text.isprintable():
        raise ValueError("configuration field contains non-printable characters")
    return text


class NonlaunchRecord(BaseModel):
    """The affirmative nonlaunch record required by the campaign protocol."""

    model_config = ConfigDict(extra="forbid")
    row_id: Annotated[str, StringConstraints(strict=True, min_length=1)]
    reason: NonemptyText
    recorded_at: AwareDatetime

    @field_validator("recorded_at", mode="before")
    @classmethod
    def parse_timestamp(cls, value):
        # checked Pydantic AwareDatetime; doesn't fit because it also accepts numeric epochs.
        if not isinstance(value, str):
            raise ValueError("recorded_at must be an ISO timestamp")
        return datetime.fromisoformat(value)


class RowIntentRecord(BaseModel):
    """The operator's durable record that dispatch became possible."""

    model_config = ConfigDict(extra="forbid")
    schema_name: Literal["row-intent-v1"] = Field(alias="schema")
    row_id: Annotated[str, StringConstraints(strict=True, min_length=1)]
    registered_commit: Annotated[str, StringConstraints(strict=True, min_length=1)]
    created_at: AwareDatetime
    session: str | None = None

    @field_validator("created_at", mode="before")
    @classmethod
    def parse_utc_timestamp(cls, value):
        # checked Pydantic AwareDatetime; it also accepts numeric epochs and non-UTC offsets.
        if not isinstance(value, str):
            raise ValueError("created_at must be an ISO UTC timestamp")
        timestamp = datetime.fromisoformat(value)
        if timestamp.utcoffset() != timedelta(0):
            raise ValueError("created_at must be an ISO UTC timestamp")
        return timestamp

    @model_validator(mode="after")
    def check_session(self):
        if "session" in self.model_fields_set and self.session != f"capture-{self.row_id}":
            raise ValueError("session must match capture-<row_id>")
        return self


@dataclass(frozen=True)
class PlanSelection:
    document: dict
    rows: list[dict]
    sha256: str


def _read_plan_rows(
    path: Path, settings_fields: tuple[str, ...], *, row_id: str | None = None, node: str | None = None,
) -> PlanSelection:
    if (row_id is None) == (node is None):
        raise ValueError("select exactly one of row_id or node")
    raw = Path(path).read_bytes()
    document = json.loads(raw)
    for field in settings_fields:
        if field not in document["settings"]:
            raise ValueError(f"plan settings lack {field}")
    if row_id is not None:
        rows = [row for row in document["rows"] if row.get("row_id") == row_id]
        if len(rows) != 1:
            raise ValueError(f"plan admits {len(rows)} rows named {row_id}")
    else:
        rows = [row for row in document["rows"] if row.get("driver", {}).get("node") == node]
    for row in rows:
        for field in ROW_FIELDS:
            if field not in row:
                raise ValueError(f"row {row.get('row_id')} lacks {field}")
        for field in DRIVER_FIELDS:
            if field not in row["driver"]:
                raise ValueError(f"row {row['row_id']} driver lacks {field}")
    return PlanSelection(document, rows, hashlib.sha256(raw).hexdigest())


def read_registered_rows(path: Path, *, row_id: str | None = None, node: str | None = None) -> PlanSelection:
    """Read the plan once and return its matching, fully registered rows."""
    return _read_plan_rows(path, SETTINGS_FIELDS, row_id=row_id, node=node)


def read_live_row(path: Path, *, row_id: str) -> PlanSelection:
    """Admit a new dispatch while keeping historical plans readable offline."""
    from mcp_adapter.task_agents import AGENTS_BY_IMPORT_PATH

    selection = _read_plan_rows(path, LIVE_SETTINGS_FIELDS, row_id=row_id)
    row = selection.rows[0]
    model = row["model"]
    if isinstance(model, str):
        validate_live_model(model)
    agent = next((agent for agent in AGENTS_BY_IMPORT_PATH.values() if agent.name == row["agent"]), None)
    if agent is None or not isinstance(model, str) or not agent.names_route(model):
        raise ValueError(f"row {row_id} has an invalid model route for {row['agent']}")
    if not takes_reasoning_effort(model):
        # LiteLLM drops the option for such a model, so a stated effort would describe no request.
        if row.get("effort", "") is not None:
            raise ValueError(f"row {row_id} needs a null effort: {model} takes no reasoning effort")
        return selection
    try:
        effort = configuration_text(row.get("effort"))
    except ValueError as error:
        raise ValueError(f"row {row_id} needs an explicit reasoning effort") from error
    if effort != row["effort"]:
        raise ValueError(f"row {row_id} has whitespace in its reasoning effort")
    return selection


def capture_effort(row: dict | None) -> dict[str, str]:
    """Add the plan's effort to a driver's launch request when recorded."""
    return {"effort": row["effort"]} if row is not None and "effort" in row else {}
