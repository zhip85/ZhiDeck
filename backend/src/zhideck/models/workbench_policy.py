"""Workbench effective policy, its change log and the signed offline grants (T-203/BC-01-B, PLAN 3.3).

``policy_ceilings``       management tier L1: what the platform allows a tenant (or every tenant) at most.
``policy_enterprises``   management tier L2: what the tenant admin grants inside the ceiling.
``policy_self_restricts`` management tier L3: what an employee gives up on one of their own devices.
``policy_change_events`` append-only log of every write at the three tiers; the tenant's ``policy_version`` counts them.
``offline_grants``        offline authorisation snapshots signed by the server: tenant, user, device, policy_version, action
                          scope and validity, as PLAN 3.3 requires the device to check while offline.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from zhideck.models import AUDIT_ACTION_DESCRIPTIONS, Base, utc_now
from zhideck.models.mixins import TenantOwnedMixin, TimestampMixin, VersionedMixin

AUDIT_ACTION_DESCRIPTIONS.update({
    'policy.ceiling_set': '设置 Workbench 策略上限（管理层级 L1）',
    'policy.enterprise_set': '设置企业 Workbench 授权策略（管理层级 L2）',
    'policy.self_restricted': '员工收窄本人设备授权（管理层级 L3）',
    'policy.write_refused': '拒绝越层的策略写入',
    'policy.revoked': '授权收回并级联（管理层级 L2）',
    'policy.offline_grant_verified': '校验离线授权快照通过',
    'policy.offline_grant_issued': '签发离线授权快照',
    'policy.offline_grant_revoked': '撤销离线授权快照',
    'policy.offline_grant_refused': '拒绝执行前校验（含离线授权快照）',
})


class _DocumentMixin:
    document: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class PolicyCeiling(_DocumentMixin, VersionedMixin, Base):
    """Management tier L1 ceiling. One row per scope: ``global`` applies to every tenant, a tenant row can narrow it. No row = deny all."""

    __tablename__ = 'policy_ceilings'

    scope: Mapped[str] = mapped_column(String(64), primary_key=True)  # global | <tenant id>
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class PolicyEnterprise(_DocumentMixin, VersionedMixin, TenantOwnedMixin, TimestampMixin, Base):
    """Management tier L2 enterprise policy of a tenant. No row = nothing granted."""

    __tablename__ = 'policy_enterprises'
    __table_args__ = (UniqueConstraint('tenant_id', name='uq_policy_enterprises_tenant'),)
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)


class PolicySelfRestriction(_DocumentMixin, VersionedMixin, TenantOwnedMixin, TimestampMixin, Base):
    """Management tier L3: what the device's owner gave up on this one device. No row = the employee restricted nothing."""

    __tablename__ = 'policy_self_restricts'
    __table_args__ = (
        UniqueConstraint('device_id', name='uq_policy_self_restricts_device'),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    device_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)


class PolicyChangeEvent(TenantOwnedMixin, TimestampMixin, Base):
    """One write at one tier. Append-only; ``policy_version`` of the tenant is its number of rows."""

    __tablename__ = 'policy_change_events'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'policy_version', name='uq_policy_change_events_version'),
        Index('ix_policy_change_events_created_at', 'created_at'),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    mgmt_tier: Mapped[str] = mapped_column(String(2), nullable=False)  # L1 | L2 | L3
    device_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))
    # Why the version moved when no tier wrote a document: a member was suspended, removed or re-roled.
    reason: Mapped[str | None] = mapped_column(String(40))
    document: Mapped[dict] = mapped_column(JSON, nullable=False)


class PolicySigningKey(Base):
    """Per-tenant signing key for offline snapshots. The private key is encrypted with the tenant data key."""

    __tablename__ = 'policy_signing_keys'
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), primary_key=True,
    )
    encrypted_key: Mapped[str] = mapped_column(Text, nullable=False)
    public_pem: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class OfflineGrant(TenantOwnedMixin, TimestampMixin, Base):
    """An offline authorisation snapshot the server signed. ``payload`` is exactly the bytes that were signed (canonical JSON) and
    ``signature`` the server's ECDSA P-256 signature over them as fixed-width ``r || s`` (P-1363, 64 bytes, base64), the form the
    Workbench client's ``p256`` crate reads. A grant is withdrawn by a row whose ``revoked_at`` is set; the device learns of it at
    the first handshake after reconnecting."""

    __tablename__ = 'offline_grants'
    __table_args__ = (
        Index('ix_offline_grants_device_id', 'device_id'),
        Index('ix_offline_grants_tenant_user', 'tenant_id', 'user_id'),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    device_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)  # exactly what was signed
    signature: Mapped[str] = mapped_column(String(96), nullable=False)  # ECDSA P-256 over the payload, r||s (64 bytes), base64
    signature_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # sha256 of the signature bytes, hex
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))
