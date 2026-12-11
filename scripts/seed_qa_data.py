"""Seed a self-contained QA workspace into the DEVELOPMENT stack, so that pages can be walked through with realistic data.

Runs inside the api container (see scripts/seed-qa.sh, which keeps the generated passwords in the git-ignored .local/ folder):

    docker compose exec -T -e QA_ACCOUNTS="$(cat .local/qa-accounts.json)" api python /app/scripts/seed_qa_data.py

It never touches existing tenants. Everything lives in the tenant ``qa-demo`` and three dedicated accounts, and running it again is safe: it
reuses what exists, resets the three passwords to the stored ones, and fills in whatever is missing. The model is a LiteLLM ``mock_response``
deployment, so no real model key is needed and answers are canned.

Prints one line ``ACCOUNTS_JSON={...}`` (the wrapper stores it); everything else is progress output.
"""

import json
import os
import secrets
import sys
import time
import uuid

import httpx

API = os.getenv("ZHIDECK_API") or os.getenv("BEEWORK_API") or "http://localhost:8000"
LITELLM = os.environ.get("LITELLM_BASE_URL", "http://litellm:4000")
LITELLM_KEY = os.environ.get("LITELLM_MASTER_KEY", "")
ORIGIN = os.environ.get("APP_ORIGIN", "http://localhost:5173")
TENANT_SLUG = "qa-demo"
TENANT_NAME = "质检演示企业"
MODEL_NAME = "QA 演示对话模型（mock）"
MOCK_ANSWER = "您好，这是演示环境里的固定回答，用来检查页面和流程。"
EMAILS = {"platform": "qa-platform@example.com", "admin": "qa-admin@example.com", "employee": "qa-employee@example.com"}


def say(text: str) -> None:
    print(f"[seed] {text}", flush=True)


def password() -> str:
    return "Qa-" + secrets.token_urlsafe(14) + "-9x"


def client(email: str, secret: str, tenant_id: str | None = None) -> httpx.Client:
    http = httpx.Client(base_url=API, timeout=90)
    http.post("/api/v1/auth/login", json={"email": email, "password": secret}).raise_for_status()
    http.headers["X-CSRF-Token"] = http.cookies.get("zhideck_csrf")
    if tenant_id:
        http.headers["X-Tenant-ID"] = tenant_id
    return http


def ok(response: httpx.Response, label: str, allowed: tuple[int, ...] = (200, 201, 204)) -> httpx.Response:
    if response.status_code not in allowed:
        raise SystemExit(f"{label} failed: {response.status_code} {response.text[:300]}")
    return response


def wait_for(label: str, read, done, seconds: int = 90):
    end = time.time() + seconds
    while time.time() < end:
        value = read()
        if done(value):
            return value
        time.sleep(1)
    raise SystemExit(f"timed out waiting for {label}")


def ensure_users(secrets_by_role: dict[str, str]) -> None:
    """The three QA accounts exist with the stored passwords (the tenant admin and the employee are completed later)."""
    from sqlalchemy import select

    from zhideck.db import SessionLocal
    from zhideck.models import User
    from zhideck.security import hash_password

    with SessionLocal() as db:
        for role, email in EMAILS.items():
            user = db.scalar(select(User).where(User.email == email))
            if user is None and role == "admin":
                continue  # created together with the tenant
            if user is None:
                user = User(email=email, display_name={"platform": "QA 平台管理员", "employee": "QA 员工"}[role], password_hash="", is_platform_admin=role == "platform")
                db.add(user)
            user.password_hash = hash_password(secrets_by_role[role])
            user.is_active = True
            if role == "platform":
                user.is_platform_admin = True
        db.commit()


def main() -> None:
    accounts = json.loads(os.environ.get("QA_ACCOUNTS") or "{}")
    passwords = {role: (accounts.get(role) or {}).get("password") or password() for role in EMAILS}
    ensure_users(passwords)
    platform = client(EMAILS["platform"], passwords["platform"])

    # -- the tenant ---------------------------------------------------------------------------------------------
    tenants = ok(platform.get("/api/v1/platform/tenants"), "list tenants").json()
    tenant = next((t for t in tenants if t["slug"] == TENANT_SLUG), None)
    if tenant is None:
        tenant = ok(platform.post("/api/v1/platform/tenants", json={
            "name": TENANT_NAME, "slug": TENANT_SLUG, "seat_limit": 50, "admin_name": "QA 企业管理员", "admin_email": EMAILS["admin"],
            "admin_password": passwords["admin"],
        }), "create tenant").json()
        say(f"created tenant {TENANT_SLUG}")
    else:
        from sqlalchemy import select

        from zhideck.db import SessionLocal
        from zhideck.models import User
        from zhideck.security import hash_password

        with SessionLocal() as db:  # keep the stored password valid
            admin = db.scalar(select(User).where(User.email == EMAILS["admin"]))
            if admin is not None:
                admin.password_hash = hash_password(passwords["admin"])
                db.commit()
    tenant_id = tenant["id"]
    ok(platform.patch(f"/api/v1/platform/tenants/{tenant_id}", json={"plan": "enterprise", "portal_mode": "unlimited"}), "plan", (200, 422))
    region = tenant["region"]

    # -- a model that answers from a canned reply ---------------------------------------------------------------
    models = ok(platform.get("/api/v1/platform/models"), "models").json()["models"]
    model = next((m for m in models if m["display_name"] == MODEL_NAME), None)
    if model is None:
        model = ok(platform.post("/api/v1/platform/models", json={
            "display_name": MODEL_NAME, "provider": "openai", "model_type": "chat", "availability": "all_plans",
            "input_price_per_million": "0", "output_price_per_million": "0", "input_points_per_thousand": "1", "output_points_per_thousand": "2",
            "status": "healthy", "provider_model_id": "gpt-4o-mini", "endpoint_url": os.environ.get("E2E_ENDPOINT_URL", "https://1.1.1.1/v1"),
            "api_key": "sk-dummy-not-a-real-key", "region": region,
        }), "create model").json()
        say("created the mock chat model")
    admin = client(EMAILS["admin"], passwords["admin"], tenant_id)
    environment = ok(admin.get("/api/v1/tenant/model-environments/production"), "environment").json()
    if model["id"] not in environment["enabled_model_ids"]:
        ok(admin.put("/api/v1/tenant/model-environments/production", json={
            "expected_version": environment["version"], "enabled_model_ids": environment["enabled_model_ids"] + [model["id"]],
            "default_model_ids": {**environment["default_model_ids"], "chat": model["id"]},
        }), "enable model")
    wait_for("model sync", lambda: next(m for m in ok(platform.get("/api/v1/platform/models"), "models").json()["models"] if m["id"] == model["id"]),
             lambda m: m["gateway_sync_status"] == "synced")
    wait_for("environment sync", lambda: ok(admin.get("/api/v1/tenant/model-environments/production"), "env").json(), lambda e: e["gateway_sync_status"] == "synced")
    if LITELLM_KEY:
        gateway = httpx.Client(base_url=LITELLM, headers={"Authorization": f"Bearer {LITELLM_KEY}"}, timeout=30)
        gateway.post("/model/delete", json={"id": model["id"]})
        ok(gateway.post("/model/new", json={
            "model_name": f"bw-{model['id']}",
            "litellm_params": {"model": "openai/gpt-4o-mini", "api_key": "sk-dummy", "mock_response": MOCK_ANSWER},
            "model_info": {"id": model["id"], "mode": "chat"},
        }), "mock deployment")

    # -- publishing without an approval round trip ------------------------------------------------------------
    from sqlalchemy import select

    from zhideck.approvals import ensure_policies
    from zhideck.db import SessionLocal
    from zhideck.models import Membership, Organization, User

    with SessionLocal() as db:
        for policy in ensure_policies(db, uuid.UUID(tenant_id)).values():
            policy.enabled = False
        db.commit()

    # -- departments ---------------------------------------------------------------------------------------------
    orgs = ok(admin.get("/api/v1/organizations"), "organizations").json()["organizations"]
    root = next(o for o in orgs if o["parent_id"] is None)
    for name in ("客户服务部", "产品部"):
        if not any(o["name"] == name for o in orgs):
            ok(admin.post("/api/v1/organizations", json={"name": name, "parent_id": root["id"]}), f"organization {name}")

    # -- agents -------------------------------------------------------------------------------------------------
    existing = {a["name"]: a for a in ok(admin.get("/api/v1/assistants?limit=100"), "assistants").json()["items"]}
    wanted = {
        "客服助手": {"description": "回答退换货、发票、物流等常见问题", "category": "customer_service",
                    "config": {"prompt": "你是退换货客服，用简短的话回答。", "greeting": "您好，请问有什么可以帮您？",
                               "suggested_items": ["怎么申请退货？", "发票什么时候开？", "订单到哪了？"]}},
        "销售顾问": {"description": "介绍产品并推荐合适的方案", "category": "sales", "config": {"prompt": "你是销售顾问。", "greeting": "您好，想了解哪方面的产品？"}},
        "内部知识助手": {"description": "回答员工关于制度和流程的问题", "category": "internal", "config": {"prompt": "你是内部知识助手。"}},
    }
    for name, body in wanted.items():
        if name not in existing:
            existing[name] = ok(admin.post("/api/v1/assistants", json={"name": name, **body}), f"assistant {name}").json()
            say(f"created agent {name}")
    helper = existing["客服助手"]
    if helper["status"] == "draft":
        ok(admin.post(f"/api/v1/assistants/{helper['id']}/publish", json={}), "publish agent")

    # -- components, a channel, the portal ---------------------------------------------------------------------
    components = ok(admin.get("/api/v1/components"), "components").json()["items"]
    if not components:
        ok(admin.post("/api/v1/components", json={
            "name_zh": "商品卡片", "name_en": "Product card", "type": "card", "trigger_tag": "product_card",
            "data_schema": '{"name":"string","price?":"number","tags":"string[]","action":"{ label: string; url: string }"}',
            "sample_data": '{"name":"耳机","tags":["新品"],"action":{"label":"购买","url":"https://example.com"}}', "status": "enabled",
        }), "component")
    channels = ok(admin.get("/api/v1/channels"), "channels").json()["items"]
    if not any(c["name"] == "官网在线客服" for c in channels):
        created = ok(admin.post("/api/v1/channels", json={
            "name": "官网在线客服", "assistant_id": helper["id"], "environment": "production", "allowed_origins": [ORIGIN], "experience": {},
        }), "channel").json()
        ok(admin.post(f"/api/v1/channels/{created['id']}/publish", json={}), "publish channel")
    apps = ok(admin.get("/api/v1/portal/apps?limit=100"), "portal apps").json()
    listed = apps if isinstance(apps, list) else apps.get("items", [])
    if not any(a["name"] == "客服助手" for a in listed):
        app = ok(admin.post("/api/v1/portal/apps", json={
            "source_type": "agent", "source_id": helper["id"], "name": "客服助手", "description": "常见问题问答", "category": "员工服务",
            "audience": "all", "mode": "chat", "icon": "sparkles", "featured": True,
        }), "portal app").json()
        ok(admin.post(f"/api/v1/portal/apps/{app['id']}/list", json={}), "list portal app")
    settings = ok(admin.get("/api/v1/portal/settings"), "portal settings").json()
    if settings.get("default_assistant_id") != helper["id"]:
        body = {k: v for k, v in settings.items() if k not in ("updated_at", "updated_by", "can_edit", "assistant_options")}
        body["default_assistant_id"] = helper["id"]
        ok(admin.put("/api/v1/portal/settings", json=body), "portal settings save")

    # -- the employee -----------------------------------------------------------------------------------------------
    with SessionLocal() as db:
        employee = db.scalar(select(User).where(User.email == EMAILS["employee"]))
        if db.scalar(select(Membership.id).where(Membership.user_id == employee.id, Membership.tenant_id == uuid.UUID(tenant_id))) is None:
            org = db.scalar(select(Organization).where(Organization.tenant_id == uuid.UUID(tenant_id), Organization.name == "客户服务部"))
            db.add(Membership(tenant_id=uuid.UUID(tenant_id), user_id=employee.id, organization_id=org.id, role="employee", status="active"))
            db.commit()
        employee_id = str(employee.id)
    ok(admin.post("/api/v1/portal/seats/assign", json={"user_ids": [employee_id]}), "seat", (200, 201, 409, 422))

    result = {role: {"email": EMAILS[role], "password": passwords[role]} for role in EMAILS}
    result["tenant"] = {"id": tenant_id, "slug": TENANT_SLUG, "name": TENANT_NAME}
    print("ACCOUNTS_JSON=" + json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
