"""Workbench device licences and certificates (T-203/BC-01-A, PLAN 3.3)."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from beework.models import AUDIT_ACTION_DESCRIPTIONS, Base
from beework.models.mixins import TenantOwnedMixin, TimestampMixin, VersionedMixin

AUDIT_ACTION_DESCRIPTIONS.update({
    'device.issued': '签发设备证书',
    'device.revoked': '吊销设备证书',
    'device.disabled_reported': '设备上报进入停用页',
    'device.activated': '设备首次握手激活',
    'device.handshake_rejected': '设备握手被拒绝',
    'device_license.updated': '调整设备许可额度',
})


class DeviceLicense(Base, TenantOwnedMixin, TimestampMixin, VersionedMixin):
    """Per-tenant quota of active device certificates; set by the platform (management tier L1). No row = 0 devices."""

    __tablename__ = 'device_licenses'
    __table_args__ = (UniqueConstraint('tenant_id', name='uq_device_licenses_tenant'),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    device_limit: Mapped[int] = mapped_column(Integer, nullable=False)


class DeviceCA(Base, TenantOwnedMixin, TimestampMixin):
    """The tenant's own device certificate authority. The private key is stored under the tenant data key."""

    __tablename__ = 'device_cas'
    __table_args__ = (UniqueConstraint('tenant_id', name='uq_device_cas_tenant'),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    cert_pem: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_key: Mapped[str] = mapped_column(Text, nullable=False)
    not_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DeviceCertificate(Base, TenantOwnedMixin, TimestampMixin):
    """One issued device certificate (= one registered Workbench device). Only the public certificate is stored."""

    __tablename__ = 'device_certificates'
    __table_args__ = (
        UniqueConstraint('serial', name='uq_device_certificates_serial'),
        UniqueConstraint('fingerprint', name='uq_device_certificates_fingerprint'),
        Index('ix_device_certificates_tenant_status', 'tenant_id', 'status'),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    serial: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)  # sha256 of the DER certificate, hex
    cert_pem: Mapped[str] = mapped_column(Text, nullable=False)
    not_before: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    not_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default='active')  # active | revoked
    issued_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))
    revoke_reason: Mapped[str | None] = mapped_column(String(200))
    last_handshake_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # First handshake that was refused because the device is revoked: the client-side "disabled" report time (AC-WB01-3).
    disabled_reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
