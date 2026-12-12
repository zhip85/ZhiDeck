"""Supply synthetic identity responses only for the two isolated demo agents."""

from fastapi import HTTPException

from app.main import create_app

AGENTS = {"A01": "13800000001", "A02": "13800000002"}


class DemoIdentity:
    def openid(self, code: str) -> str:
        if code not in AGENTS:
            raise HTTPException(401, "未知演示代理人")
        return f"demo-{code}"

    def phone(self, code: str) -> str:
        if code not in AGENTS.values():
            raise HTTPException(422, "未知演示手机号")
        return code

    def verify(self, *, name: str, phone: str) -> tuple[str, None]:
        if AGENTS.get(name) != phone:
            raise HTTPException(422, "演示代理人与手机号不匹配")
        return "pending", None


def create_demo_app():
    app = create_app()
    app.state.identity_provider = DemoIdentity()
    return app
