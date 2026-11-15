"""Data keys for envelope encryption (T-120)."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Index, Integer, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from beework.models import Base, utc_now


class DataKey(Base):
    """One data-encryption key (DEK) of a scope — a tenant id, or "platform" for secrets that belong to no tenant.
    The DEK itself is only stored wrapped by the key provider. Exactly one key per scope is `active` (new secrets use
    it); retired keys stay so that older ciphertext remains readable until it has been re-encrypted."""

    __tablename__ = "data_keys"
    __table_args__ = (
        UniqueConstraint("scope", "version", name="uq_data_keys_scope_version"),
        Index("uq_data_keys_one_active", "scope", unique=True, postgresql_where=text("status = 'active'"), sqlite_where=text("status = 'active'")),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    scope: Mapped[str] = mapped_column(String(36), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    wrapped_dek: Mapped[str] = mapped_column(Text, nullable=False)
    # Reserved for a customer-owned key (Vault Transit key name of the customer); None = the platform's key.
    key_ref: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")  # active | retired
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
