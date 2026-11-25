from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class ProfileFields(BaseModel):
    company_size: Literal["", "1-100", "100-500", "500-1000", "1000-5000", "5000+"] = ""
    country: str = Field(default="", max_length=80)
    admin_phone: str = Field(default="", max_length=40)
    customer_success_id: UUID | None = None
    contract_start: date | None = None
    contract_end: date | None = None

    @field_validator("country")
    @classmethod
    def clean_country(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def dates(self):
        if self.contract_start and self.contract_end and self.contract_end < self.contract_start:
            raise ValueError("合同到期日不能早于开始日期")
        return self


class ProfileUpdate(ProfileFields):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=1)


class PrimaryTransfer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: UUID
    row_version: int = Field(ge=1)


class PrimaryInvitation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    row_version: int = Field(ge=1)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str):
        value = value.strip()
        if not value:
            raise ValueError("请填写管理员姓名")
        return value


class ProfileResponse(ProfileFields):
    tenant_id: UUID
    code: str
    opening: str
    isolation: Literal["shared"] = "shared"
    primary_user_id: UUID | None
    primary_invitation_id: UUID | None
    row_version: int
