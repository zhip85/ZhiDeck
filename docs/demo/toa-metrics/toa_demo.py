"""Supply synthetic identity responses only for isolated demo agents."""

import json
import os
from pathlib import Path

from fastapi import HTTPException

from app.main import create_app

SEED_PATH = Path(__file__).with_name("seed-data.json")
AGENTS = {agent["name"]: agent["phone"] for agent in json.loads(SEED_PATH.read_text(encoding="utf-8"))["agents"]}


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

    @app.middleware("http")
    async def identify_demo_target(request, call_next):
        response = await call_next(request)
        if request.url.path == "/readyz":
            response.headers["X-ZhiDeck-Demo-Target"] = os.environ["TOA_DEMO_TARGET"]
        return response

    return app
