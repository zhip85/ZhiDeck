"""Request and response models of the Workbench effective policy (T-203/BC-01-B, PLAN 3.3)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PolicyDocument(BaseModel):
    """What a management tier allows. The vocabulary is the one the Workbench client's policy engine enforces
    (``workbench/src-tauri/src/policy.rs``); ``policy_version`` travels beside the document, not inside it."""

    model_config = ConfigDict(extra='forbid')

    allowed_directories: list[str] = Field(default_factory=list, max_length=64)
    allowed_actions: list[str] = Field(default_factory=list, max_length=16)
    max_confirm_level: str = Field(default='L3', pattern='^(L0|L1|L2|L3)$')
    offline_allowed: bool = False


class PolicyWrite(BaseModel):
    """One write at one tier. ``row_version`` is required once the row being written already exists (RUL-005)."""

    model_config = ConfigDict(extra='forbid')

    document: PolicyDocument
    row_version: int | None = Field(default=None, ge=1)


class PolicyRowResponse(BaseModel):
    """A stored policy row: which tier wrote it, what it says, and the version to send back on the next write."""

    mgmt_tier: str  # management tier L1 | L2 | L3
    scope: str  # global | <tenant id> | <device id>
    document: PolicyDocument
    row_version: int
    updated_by: str | None = None


class EffectivePolicyResponse(BaseModel):
    """What one device may do right now, as the server computes it (AC-WB01-5: the display page shows exactly this)."""

    tenant_id: UUID
    user_id: UUID
    device_id: UUID
    policy_version: int
    mgmt_tiers: list[str]  # management tiers that contributed a document, top down
    policy: PolicyDocument
    revoked: bool  # the device or its owner is out of authority: nothing may run, whatever the document says
    revoked_reason: str | None = None


class OfflineGrantResponse(BaseModel):
    """A signed offline authorisation snapshot. ``payload`` and ``signature`` are what the device keeps and verifies offline."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    user_id: UUID
    device_id: UUID
    policy_version: int
    payload: dict
    signature: str
    expires_at: datetime
    revoked_at: datetime | None = None


class OfflineGrantListResponse(BaseModel):
    items: list[OfflineGrantResponse]
    server_public_key: str | None  # PEM once the tenant has issued its first snapshot
    revoked_grant_ids: list[UUID]
    effective_policy: EffectivePolicyResponse | None = None


class OfflineGrantRevokeRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class OfflineGrantVerifyRequest(BaseModel):
    """What a device presents to have a snapshot checked online (the server half of M8)."""

    payload: dict
    signature: str = Field(min_length=88, max_length=88)


class PolicyChangeEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    policy_version: int
    mgmt_tier: str
    device_id: UUID | None
    user_id: UUID | None
    reason: str | None
    document: PolicyDocument
    created_at: datetime
