"""Application registry: app entries and app credentials (T-204/BC-02-A, PLAN 3.5)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from zhideck.models import AUDIT_ACTION_DESCRIPTIONS, Base
from zhideck.models.mixins import TenantOwnedMixin, TimestampMixin, VersionedMixin

AUDIT_ACTION_DESCRIPTIONS.update({
    'app.created': '注册应用条目',
    'app.updated': '编辑应用条目',
    'app.offline': '下线应用条目',
    'app_credential.issued': '签发应用凭证',
    'app_credential.rotated': '轮换应用凭证',
    'app_credential.revoked': '吊销应用凭证',
    'app_credential.rejected': '应用凭证校验被拒绝',
})

# At most one credential per (app, tenant, channel) that is neither revoked nor superseded by a rotation.
_LIVE = text('revoked_at IS NULL AND superseded_at IS NULL')


def aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class RegisteredApp(Base, TimestampMixin, VersionedMixin):
    """An application registered with the platform (management tier L1). Never deleted: it goes offline."""

    __tablename__ = 'registered_apps'
    __table_args__ = (
        UniqueConstraint('app_key', name='uq_registered_apps_app_key'),
        Index('uq_registered_apps_name_lower', func.lower(text('name')), unique=True),  # 055 A04: the name rule lives in the database
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    app_key: Mapped[str] = mapped_column(String(40), nullable=False)  # stable slug, e.g. partner-renewal
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default='')
    release_version: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default='active')  # active | offline
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))
    offlined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offlined_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))


class AppCredential(Base, TenantOwnedMixin, TimestampMixin):
    """A credential bound to (app, tenant, channel). Only the hash and a mask are stored; plaintext is shown once."""

    __tablename__ = 'app_credentials'
    __table_args__ = (
        UniqueConstraint('key_hash', name='uq_app_credentials_key_hash'),
        Index(
            'uq_app_credentials_live_binding', 'app_id', 'tenant_id', 'channel_id', unique=True,
            sqlite_where=_LIVE, postgresql_where=_LIVE,
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    app_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey('registered_apps.id', ondelete='CASCADE'), nullable=False, index=True,
    )
    channel_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False, default='')
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    masked: Mapped[str] = mapped_column(String(40), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when a rotation replaced this credential; the rotation also revokes it, so it is refused from then on.
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rotated_from_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('app_credentials.id', ondelete='SET NULL'))
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))
    revoke_reason: Mapped[str | None] = mapped_column(String(200))

    @property
    def status(self) -> str:
        """revoked | expired | superseded | active (derived; not stored)."""
        if self.revoked_at is not None:
            return 'revoked'
        if self.expires_at is not None and aware(self.expires_at) <= datetime.now(UTC):
            return 'expired'
        if self.superseded_at is not None:
            return 'superseded'
        return 'active'
