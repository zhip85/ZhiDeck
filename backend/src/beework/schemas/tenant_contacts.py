from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ContactInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    duty: Literal["billing", "security"]


class ContactVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=1)


class BillingContactInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=1)
    same_primary: bool
    name: str = Field(default="", max_length=120)
    email: EmailStr | None = None
