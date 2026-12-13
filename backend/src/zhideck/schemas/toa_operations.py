"""Allowlisted evidence for the ToA operation lookup."""

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

OPERATION_ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")
OperationID = Annotated[str, StringConstraints(pattern=OPERATION_ID_PATTERN)]
BindingID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,119}$")]
TraceID = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
ObservationID = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{16}$")]


class ToAEvent(BaseModel):
    event_id: Annotated[
        str, StringConstraints(pattern=r"^[a-f0-9]{32}(\.(frontend_followup|followup_persisted|task_updated|timeline_updated))?$")
    ]
    event_type: Literal[
        "frontend_renewal", "batch_renewal", "script_review", "frontend_followup",
        "followup_persisted", "task_updated", "timeline_updated",
    ]
    occurred_at: AwareDatetime
    status: Literal["accepted", "recorded", "ready", "blocked", "completed", "deferred", "closed"]
    reason_code: Literal[
        "draft_schema_rejected", "material_not_approved", "action_not_approved",
        "runtime_failed", "runtime_receipt_mismatch", "scene_release_changed",
        "runtime_binding_changed", "agent_inactive", "renewal_task_ineligible",
    ] | None = None
    agent_ref: OperationID | None = None
    call_id: BindingID | None = None
    scene_version: BindingID | None = None
    rule_version: BindingID | None = None


class ToAOperation(BaseModel):
    operation_id: OperationID
    events: list[ToAEvent] = Field(min_length=1)


class RuntimeAuditDetails(BaseModel):
    call_id: BindingID
    status: Literal["accepted", "pending", "running", "completed", "failed", "blocked"]
    trace_id: TraceID | None = None


class RuntimeAudit(RuntimeAuditDetails):
    event_id: UUID
    occurred_at: AwareDatetime


class RuntimeObservation(BaseModel):
    observation_id: ObservationID
    trace_id: TraceID
    call_id: BindingID
    occurred_at: AwareDatetime
    status: Literal["ok", "error"]


class OperationLookup(ToAOperation):
    runtime_audit: list[RuntimeAudit]
    runtime_traces: list[RuntimeObservation]
