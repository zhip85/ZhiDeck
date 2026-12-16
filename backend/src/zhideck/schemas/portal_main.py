from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class CloudCapabilityCard(BaseModel):
    id: str
    title: str
    execution: Literal["cloud"] = "cloud"
    app_id: UUID


class LocalCapabilityCard(BaseModel):
    id: str
    execution: Literal["local"] = "local"
    action: Literal["file.read"]


class DevAutoCapabilityCard(BaseModel):
    id: Literal["devauto"] = "devauto"
    execution: Literal["devauto"] = "devauto"


CapabilityCard = Annotated[
    CloudCapabilityCard | LocalCapabilityCard | DevAutoCapabilityCard, Field(discriminator="execution"),
]


class PortalCapabilityCards(BaseModel):
    items: list[CapabilityCard]
