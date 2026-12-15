from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    TypeAdapter,
    field_validator,
)

Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)]
Link = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]

http_url = TypeAdapter(HttpUrl)


def validate_link(value: str, *, allow_internal: bool = False) -> str:
    if not value:
        return value
    if "\\" in value or any(character.isspace() or ord(character) < 32 for character in value):
        raise ValueError("链接不能包含空白、控制字符或反斜杠")
    if allow_internal and value.startswith("/") and not value.startswith("//"):
        return value
    if not value.lower().startswith(("http://", "https://")):
        raise ValueError("请输入 HTTP 或 HTTPS 地址")
    url = http_url.validate_python(value)
    if url.username is not None or url.password is not None:
        raise ValueError("链接不能包含凭据")
    normalized = str(url)
    if len(normalized) > 2048:
        raise ValueError("链接不能超过 2048 个字符")
    return normalized


class SidebarCards(BaseModel):
    model_config = ConfigDict(extra="forbid")

    promotion_enabled: bool = True
    promotion_title: Title = ""
    promotion_body: Body = ""
    promotion_link_text: Title = ""
    promotion_url: str = "/capabilities"
    help_enabled: bool = True
    help_title: Title = ""
    help_body: Body = ""
    help_link_text: Title = ""
    help_center_url: str = ""


class SidebarCardsWrite(SidebarCards):
    promotion_url: Link
    help_center_url: Link

    @field_validator("promotion_url")
    @classmethod
    def validate_promotion_url(cls, value: str) -> str:
        return validate_link(value, allow_internal=True)

    @field_validator("help_center_url")
    @classmethod
    def validate_help_center_url(cls, value: str) -> str:
        return validate_link(value)


class PlatformSettingsResponse(BaseModel):
    sidebar_cards: SidebarCards
    row_version: int


class PlatformSettingsWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row_version: Annotated[int, Field(ge=1, strict=True)]
    sidebar_cards: SidebarCardsWrite
