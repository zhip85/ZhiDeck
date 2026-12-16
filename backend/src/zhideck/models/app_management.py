"""Console mounts and ToA bindings for registered applications."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from zhideck.models import AUDIT_ACTION_DESCRIPTIONS, Base
from zhideck.models.mixins import TenantOwnedMixin, TimestampMixin, VersionedMixin

TOA_APP_KEY = "toa"
DEVAUTO_APP_KEY = "devauto"

AUDIT_ACTION_DESCRIPTIONS.update({
    "app_mount.enabled": "启用应用管理模块",
    "app_mount.disabled": "停用应用管理模块",
    "app_mount.installed": "安装 ToA 应用",
    "app_mount.uninstalled": "卸载 ToA 应用",
    "toa.binding.updated": "配置 ToA 机构绑定",
})


class AppMount(Base, TenantOwnedMixin, TimestampMixin, VersionedMixin):
    __tablename__ = "app_mounts"
    __table_args__ = (
        UniqueConstraint("app_id", "tenant_id", name="uq_app_mounts_app_tenant"),
        UniqueConstraint("app_id", "institution_id", name="uq_app_mounts_app_institution"),
        CheckConstraint(
            "(institution_id IS NULL AND bearer_encrypted IS NULL) OR "
            "(institution_id IS NOT NULL AND bearer_encrypted IS NOT NULL)",
            name="ck_app_mounts_binding",
        ),
        CheckConstraint(
            "uninstalled_at IS NULL OR (NOT enabled AND institution_id IS NULL)",
            name="ck_app_mounts_uninstalled",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    app_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("registered_apps.id", ondelete="CASCADE"))
    enabled: Mapped[bool]
    institution_id: Mapped[str | None] = mapped_column(String(120))
    bearer_encrypted: Mapped[str | None] = mapped_column(Text)

    uninstalled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def clear_binding(self) -> None:
        self.institution_id = None
        self.bearer_encrypted = None
