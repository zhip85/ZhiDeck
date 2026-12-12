"""Console mounts and ToA bindings for registered applications."""

from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from zhideck.models import AUDIT_ACTION_DESCRIPTIONS, Base
from zhideck.models.mixins import TenantOwnedMixin, TimestampMixin, VersionedMixin

TOA_APP_KEY = "toa"

AUDIT_ACTION_DESCRIPTIONS.update({
    "app_mount.enabled": "启用应用管理模块",
    "app_mount.disabled": "卸载应用管理模块",
    "toa.binding.updated": "配置 ToA 机构绑定",
})


class AppMount(Base, TenantOwnedMixin, TimestampMixin, VersionedMixin):
    __tablename__ = "app_mounts"
    __table_args__ = (
        UniqueConstraint("app_id", "tenant_id", name="uq_app_mounts_app_tenant"),
        UniqueConstraint("app_id", "institution_id", name="uq_app_mounts_app_institution"),
        CheckConstraint(
            "(institution_id IS NULL AND bearer_encrypted IS NULL) OR "
            "(enabled AND institution_id IS NOT NULL AND bearer_encrypted IS NOT NULL)",
            name="ck_app_mounts_binding",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    app_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("registered_apps.id", ondelete="CASCADE"))
    enabled: Mapped[bool]
    institution_id: Mapped[str | None] = mapped_column(String(120))
    bearer_encrypted: Mapped[str | None] = mapped_column(Text)

    def disable(self) -> None:
        self.enabled = False
        self.institution_id = None
        self.bearer_encrypted = None
