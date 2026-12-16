from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StringConstraints,
    field_validator,
)

# ToA Ref is an opaque identifier of at most 120 characters. Reject path separators and traversal segments.
InstitutionRef = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^/\\?#%\x00-\x1f\x7f]+$")
]
Month = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]
ToAMetric = Literal["usage", "renewal-difference", "upsell-conversion"]


class MountWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool
    row_version: int = Field(ge=0)


class ToAMountWrite(MountWrite):
    retry_binding: StrictBool = False


class MountStatus(BaseModel):
    app_status: Literal["unregistered", "active", "offline"]
    enabled: bool
    bound: bool
    row_version: int


class ToABindingCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    institution_id: InstitutionRef
    service_bearer: SecretStr

    @field_validator("institution_id")
    @classmethod
    def validate_path_segment(cls, value: str) -> str:
        if value in {".", ".."}:
            raise ValueError("机构 ID 无效")
        return value

    @field_validator("service_bearer")
    @classmethod
    def validate_bearer(cls, value: SecretStr) -> SecretStr:
        token = value.get_secret_value()
        if not 1 <= len(token) <= 2041 or not all("!" <= char <= "~" for char in token):
            raise ValueError("请输入有效的 Bearer 令牌")
        return value


class ToABindingWrite(ToABindingCredentials):
    row_version: int = Field(ge=1)


class ToABindingStatus(BaseModel):
    institution_id: str | None
    row_version: int


class MarketplaceCatalogEntry(BaseModel):
    app_key: str
    name: str
    description: str
    release_version: str | None
    status: Literal["unregistered", "active", "offline", "coming_soon"]
    category: Literal["operations", "automation", "channels"]
    availability: Literal["installable", "offline", "coming_soon"]


class MarketplaceMountStatus(MountStatus):
    installed: bool
    can_enable: bool
    release_version: str | None
    checks: list[Literal["portal", "binding", "metrics", "configuration"]] = Field(default_factory=list)


class MarketplaceMountWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["install", "enable", "disable", "uninstall", "retry_binding"]
    row_version: int = Field(ge=0, strict=True)
    authorize: StrictBool = False


class MarketplaceAuditEvent(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    action: str
    created_at: datetime
    description: str
    actor: str | None
    release_version: str | None
