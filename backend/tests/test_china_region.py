"""T-131: China-region tenants only use filed (备案) in-region models, and everything they receive carries the AI-generated label."""

import json
import unittest
from unittest import mock

from sqlalchemy import select

import test_open_api
import zhideck.main  # noqa: F401  (loads the app first: the modules import each other)
from zhideck import ai_label
from zhideck.models import PlatformModel, Tenant, TenantModelEnvironment, TenantModelSelection, User
from zhideck.models.conversations import Message
from zhideck.regions import CHINA_REGIONS, is_china_region
from zhideck.security import hash_password

PLATFORM_PASSWORD = "platform admin safe password"


class ChinaRegionTests(test_open_api.OpenApiTests):
    def setUp(self) -> None:
        super().setUp()
        with self.session_factory.begin() as db:
            db.add(User(email="platform@example.com", display_name="Platform", password_hash=hash_password(PLATFORM_PASSWORD), is_platform_admin=True))

    # -- helpers --------------------------------------------------------------------------------

    def platform(self) -> dict[str, str]:
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/v1/auth/login", json={"email": "platform@example.com", "password": PLATFORM_PASSWORD}).status_code, 200)
        return {"X-CSRF-Token": self.client.cookies.get("beework_csrf")}

    def model_body(self, name: str, **overrides) -> dict:
        body = {
            "display_name": name, "provider": "openai", "model_type": "chat", "availability": "all_plans", "input_price_per_million": "0",
            "output_price_per_million": "0", "input_points_per_thousand": "1", "output_points_per_thousand": "2", "status": "healthy",
            "provider_model_id": name.lower().replace(" ", "-"), "endpoint_url": "https://models.example.test/v1", "api_key": "test-provider-secret",
            "region": "cn_beijing", "allowlist_tenant_ids": [],
        }
        body.update(overrides)
        return body

    def create_model(self, headers, name: str, **overrides):
        return self.client.post("/api/v1/platform/models", json=self.model_body(name, **overrides), headers=headers)

    def make_china(self, tenant: str = "tenant", *, usable_model: bool = True) -> None:
        """Move the tenant to Beijing and give it a usable model: the harness chat model becomes a filed Beijing model (a China tenant has no other kind)."""
        with self.session_factory.begin() as db:
            db.get(Tenant, self.ids[tenant]).region = "cn_beijing"
            if usable_model:
                chat = db.get(PlatformModel, self.ids["chat"])
                chat.region, chat.domestic_filed, chat.filing_number = "cn_beijing", True, "F-harness"

    # -- the region catalogue ---------------------------------------------------------------------

    def test_beijing_is_the_china_region_and_shanghai_is_gone(self) -> None:
        self.assertEqual(CHINA_REGIONS, frozenset({"cn_beijing"}))
        self.assertTrue(is_china_region("cn_beijing"))
        self.assertFalse(is_china_region("cn_shanghai"))
        self.assertFalse(is_china_region("ap_singapore"))
        headers = self.platform()
        body = {"name": "Beijing Co", "slug": "beijing-co", "seat_limit": 5, "region": "cn_beijing", "admin_email": "a@beijing.example.com", "admin_name": "A", "admin_password": "a long safe password 1"}
        self.assertEqual(self.client.post("/api/v1/platform/tenants", json={**body, "region": "cn_shanghai"}, headers=headers).status_code, 422)
        created = self.client.post("/api/v1/platform/tenants", json=body, headers=headers)
        self.assertEqual((created.status_code, created.json()["region"]), (201, "cn_beijing"), created.text)

    # -- filing a model ---------------------------------------------------------------------------

    def test_a_model_can_be_filed_only_in_a_china_region_and_with_its_number(self) -> None:
        headers = self.platform()
        self.assertEqual(self.create_model(headers, "Unfiled CN").json()["domestic_filed"], False)
        no_number = self.create_model(headers, "Filed CN no number", domestic_filed=True)
        self.assertEqual(no_number.status_code, 422)
        abroad = self.create_model(headers, "Filed abroad", region="ap_singapore", domestic_filed=True, filing_number="X-1")
        self.assertEqual(abroad.status_code, 422)
        filed = self.create_model(headers, "Filed CN", domestic_filed=True, filing_number="  Beijing-2026-001  ")
        self.assertEqual((filed.status_code, filed.json()["domestic_filed"], filed.json()["filing_number"]), (201, True, "Beijing-2026-001"))
        # taking the filing back clears the number
        body = self.model_body("Filed CN", domestic_filed=False)
        updated = self.client.put(f"/api/v1/platform/models/{filed.json()['id']}", json=body, headers=headers)
        self.assertEqual((updated.status_code, updated.json()["domestic_filed"], updated.json()["filing_number"]), (200, False, None))

    def test_a_filed_model_can_only_degrade_to_a_filed_model_and_cannot_lose_its_filing_while_one_does(self) -> None:
        headers = self.platform()
        unfiled = self.create_model(headers, "Backup unfiled").json()
        filed_backup = self.create_model(headers, "Backup filed", domestic_filed=True, filing_number="B-1").json()
        refused = self.create_model(headers, "Main", domestic_filed=True, filing_number="M-1", fallback_model_id=unfiled["id"])
        self.assertEqual((refused.status_code, refused.json()["code"]), (422, "model.fallback_not_filed"))
        main = self.create_model(headers, "Main", domestic_filed=True, filing_number="M-1", fallback_model_id=filed_backup["id"])
        self.assertEqual(main.status_code, 201, main.text)
        unfile = self.client.put(f"/api/v1/platform/models/{filed_backup['id']}", json=self.model_body("Backup filed", domestic_filed=False), headers=headers)
        self.assertEqual(unfile.status_code, 422, unfile.text)
        self.assertIn("降级", unfile.json()["detail"])
        # an unfiled model may degrade to anything in its region (it is not offered to China tenants anyway)
        self.assertEqual(self.create_model(headers, "Loose", fallback_model_id=unfiled["id"]).status_code, 201)
        # filing the model that currently degrades to an unfiled one is refused too
        refused_filing = self.client.put(f"/api/v1/platform/models/{main.json()['id']}", json=self.model_body("Main", domestic_filed=True, filing_number="M-1", fallback_model_id=unfiled["id"]), headers=headers)
        self.assertEqual(refused_filing.status_code, 422)

    # -- what a China-region tenant may use ---------------------------------------------------------

    def test_a_china_tenant_is_offered_and_may_enable_only_filed_models_of_its_region(self) -> None:
        headers = self.platform()
        filed = {t: self.create_model(headers, f"CN filed {t}", model_type=t, domestic_filed=True, filing_number=f"F-{t}").json() for t in ("chat", "embedding", "rerank")}
        unfiled = self.create_model(headers, "CN unfiled").json()
        elsewhere = self.create_model(headers, "SG model", region="ap_singapore").json()
        self.make_china(usable_model=False)
        admin = self.login("admin")
        environment = self.client.get("/api/v1/tenant/model-environments/production", headers=admin).json()
        self.assertEqual({m["display_name"] for m in environment["models"]}, {"CN filed chat", "CN filed embedding", "CN filed rerank"})
        version = environment["version"]
        defaults = {t: m["id"] for t, m in filed.items()}

        def put(ids: list[str], chat_default: str):
            return self.client.put(
                "/api/v1/tenant/model-environments/production",
                json={"enabled_model_ids": ids, "default_model_ids": {**defaults, "chat": chat_default}, "expected_version": version}, headers=admin,
            )

        for rejected in (unfiled["id"], elsewhere["id"]):
            refused = put([*defaults.values(), rejected], defaults["chat"])
            self.assertEqual(refused.status_code, 422, refused.text)
            self.assertIn("区域", refused.json()["detail"])
        accepted = put(list(defaults.values()), defaults["chat"])
        self.assertEqual(accepted.status_code, 200, accepted.text)

    def test_other_regions_do_not_need_a_filing(self) -> None:
        headers = self.platform()
        plain = self.create_model(headers, "SG plain", region="ap_singapore").json()
        admin = self.login("admin")
        environment = self.client.get("/api/v1/tenant/model-environments/production", headers=admin).json()
        self.assertIn(plain["id"], {m["id"] for m in environment["models"]})

    def test_a_model_that_loses_its_filing_stops_being_usable_by_a_china_tenant(self) -> None:
        from zhideck import model_catalog

        headers = self.platform()
        filed = self.create_model(headers, "CN filed", domestic_filed=True, filing_number="F-1").json()
        self.make_china()
        with self.session_factory() as db:
            model = db.get(PlatformModel, __import__("uuid").UUID(filed["id"]))
            self.assertTrue(model_catalog.tenant_may_use(db, self.ids["tenant"], model))
            model.domestic_filed = False
            self.assertFalse(model_catalog.tenant_may_use(db, self.ids["tenant"], model))
            self.assertTrue(model_catalog.region_allows("ap_singapore", model) is False)  # a different region never matches

    # -- the rule keeps holding after the choice was made ----------------------------------------------

    def enable_for(self, model_id, tenant: str = "tenant") -> None:
        with self.session_factory.begin() as db:
            config = db.scalar(select(TenantModelEnvironment).where(TenantModelEnvironment.tenant_id == self.ids[tenant], TenantModelEnvironment.environment == "production"))
            for selection in db.scalars(select(TenantModelSelection).where(TenantModelSelection.environment_id == config.id)):
                db.delete(selection)
            db.flush()
            db.add(TenantModelSelection(environment_id=config.id, model_id=model_id, model_type="chat", is_default=True))

    def test_a_model_that_loses_its_filing_is_no_longer_enabled_for_a_china_tenant(self) -> None:
        from uuid import UUID

        from zhideck.api.assistants import _enabled_chat_models

        headers = self.platform()
        filed = self.create_model(headers, "CN filed", domestic_filed=True, filing_number="F-1").json()
        self.make_china()
        self.enable_for(UUID(filed["id"]))
        with self.session_factory() as db:
            self.assertEqual([m.display_name for m, _ in _enabled_chat_models(db, self.ids["tenant"])[0]], ["CN filed"])
        headers = self.platform()
        self.assertEqual(self.client.put(f"/api/v1/platform/models/{filed['id']}", json=self.model_body("CN filed", domestic_filed=False), headers=headers).status_code, 200)
        with self.session_factory() as db:
            self.assertEqual(_enabled_chat_models(db, self.ids["tenant"])[0], [])  # assistants, checks and publishing no longer see it

    def test_a_tenant_moved_into_a_china_region_loses_models_that_are_not_filed(self) -> None:
        from uuid import UUID

        from zhideck.api.assistants import _enabled_chat_models

        headers = self.platform()
        model = self.create_model(headers, "CN unfiled").json()
        self.enable_for(UUID(model["id"]))
        with self.session_factory.begin() as db:
            db.get(Tenant, self.ids["tenant"]).region = "cn_beijing"
        with self.session_factory() as db:
            self.assertEqual(_enabled_chat_models(db, self.ids["tenant"])[0], [])

    def test_the_gateway_scope_of_a_china_tenant_leaves_out_models_that_are_not_filed(self) -> None:
        from unittest import mock

        from zhideck import gateway_sync

        class Gateway:
            def __init__(self) -> None:
                self.models: list[str] = []

            def __enter__(self):
                return self

            def __exit__(self, *_exc) -> None:
                return None

            def ensure_team(self, *, team_id, alias, models):
                self.models = models
                return "team-1"

            def generate_key(self, *, team_id, alias):
                return "sk-new"

        headers = self.platform()
        filed = self.create_model(headers, "CN filed", domestic_filed=True, filing_number="F-1").json()
        unfiled = self.create_model(headers, "CN unfiled").json()
        self.make_china()
        from uuid import UUID

        with self.session_factory.begin() as db:
            config = db.scalar(select(TenantModelEnvironment).where(TenantModelEnvironment.tenant_id == self.ids["tenant"], TenantModelEnvironment.environment == "production"))
            for selection in db.scalars(select(TenantModelSelection).where(TenantModelSelection.environment_id == config.id)):
                db.delete(selection)
            db.flush()
            for model in (filed, unfiled):
                db.add(TenantModelSelection(environment_id=config.id, model_id=UUID(model["id"]), model_type="chat", is_default=model is filed))
        gateway = Gateway()
        with mock.patch.object(gateway_sync, "gateway_configured", return_value=True), mock.patch.object(gateway_sync, "LiteLLMClient", lambda: gateway), self.session_factory() as db:
            tenant = db.get(Tenant, self.ids["tenant"])
            config = db.scalar(select(TenantModelEnvironment).where(TenantModelEnvironment.tenant_id == tenant.id, TenantModelEnvironment.environment == "production"))
            gateway_sync.sync_tenant_environment(db, tenant, config)
        self.assertEqual(gateway.models, [f"bw-{filed['id']}"])

    def test_changing_model_filing_queues_rescope_but_direct_region_edit_is_locked(self) -> None:
        from uuid import UUID

        from zhideck.models.jobs import Job

        headers = self.platform()
        filed = self.create_model(headers, "CN filed", domestic_filed=True, filing_number="F-1").json()
        self.enable_for(UUID(filed["id"]))
        with self.session_factory.begin() as db:
            for job in db.scalars(select(Job)):
                db.delete(job)
        with mock.patch("zhideck.gateway_sync.gateway_configured", return_value=True), mock.patch("zhideck.api.platform_models.gateway_configured", return_value=True, create=True):
            changed = self.client.put(f"/api/v1/platform/models/{filed['id']}", json=self.model_body("CN filed", domestic_filed=False), headers=headers)
            self.assertEqual(changed.status_code, 200, changed.text)
            with self.session_factory() as db:
                before = [job.kind for job in db.scalars(select(Job))]
                original_region = db.get(Tenant, self.ids["tenant"]).region
            self.assertGreaterEqual(before.count("gateway.sync_environment"), 1, before)
            tenant_id = str(self.ids["tenant"])
            moved = self.client.patch(f"/api/v1/platform/tenants/{tenant_id}", json={"region": "cn_beijing"}, headers=headers)
            self.assertEqual(moved.status_code, 409, moved.text)
            self.assertEqual(moved.json()["code"], "tenant.identity_locked")
        with self.session_factory() as db:
            kinds = [job.kind for job in db.scalars(select(Job))]
            self.assertEqual(db.get(Tenant, self.ids["tenant"]).region, original_region)
        self.assertEqual(kinds.count("gateway.sync_environment"), before.count("gateway.sync_environment"), kinds)

    # -- the AI-generated label ---------------------------------------------------------------------

    def test_the_platform_sets_the_wording_and_position_and_only_a_platform_admin_can(self) -> None:
        self.assertEqual(self.client.get("/api/v1/platform/ai-label", headers=self.admin).status_code, 403)
        headers = self.platform()
        default = self.client.get("/api/v1/platform/ai-label", headers=headers).json()
        self.assertEqual((default["text_zh"], default["position"], default["im_prefix"], default["row_version"]), ("AI 生成", "bubble_footer", "【AI 生成】", 0))
        bad = {"text_zh": "  ", "text_en": "AI", "position": "bubble_footer", "im_prefix": "x"}
        self.assertEqual(self.client.put("/api/v1/platform/ai-label", json=bad, headers=headers).status_code, 422)
        self.assertEqual(self.client.put("/api/v1/platform/ai-label", json={**bad, "text_zh": "AI", "position": "nowhere"}, headers=headers).status_code, 422)
        saved = self.client.put("/api/v1/platform/ai-label", json={"text_zh": "内容由 AI 生成", "text_en": "AI generated", "position": "bubble_corner", "im_prefix": "[AI] "}, headers=headers)
        self.assertEqual((saved.status_code, saved.json()["text_zh"], saved.json()["row_version"]), (200, "内容由 AI 生成", 1))
        stale = self.client.put("/api/v1/platform/ai-label", json={"text_zh": "x", "text_en": "x", "position": "bubble_footer", "im_prefix": "x", "row_version": 0}, headers=headers)
        self.assertEqual(stale.status_code, 409)

    def test_the_open_api_marks_replies_and_names_the_label_only_for_a_china_region_tenant(self) -> None:
        key = self.create_key()["key"]
        plain = self.chat(key).json()
        self.assertEqual((plain["ai_generated"], plain["ai_label"]), (True, None))
        self.make_china()
        marked = self.chat(key, conversation_id=plain["conversation_id"]).json()
        self.assertEqual(marked["ai_generated"], True)
        self.assertEqual(marked["ai_label"], {"zh": "AI 生成", "en": "AI-generated", "position": "bubble_footer"})

    def test_streaming_replies_carry_the_label_in_the_done_event(self) -> None:
        self.make_china()
        key = self.create_key()["key"]
        self.client.cookies.clear()
        with self.client.stream("POST", f"/v1/assistants/{self.assistant_id}/chat", json={"message": "hi", "end_user": {"id": "u1"}, "stream": True}, headers={"Authorization": f"Bearer {key}"}) as response:
            frames = [block for block in response.read().decode().split("\n\n") if block.startswith("event: done")]
        done = json.loads(frames[-1].splitlines()[1].removeprefix("data: "))
        self.assertEqual((done["ai_generated"], done["ai_label"]["zh"]), (True, "AI 生成"))

    def test_the_edited_wording_reaches_the_replies(self) -> None:
        self.make_china()
        headers = self.platform()
        self.client.put("/api/v1/platform/ai-label", json={"text_zh": "AI 生成内容", "text_en": "By AI", "position": "bubble_corner", "im_prefix": "[AI]"}, headers=headers)
        key = self.create_key(headers=self.login("admin"))["key"]
        label = self.chat(key).json()["ai_label"]
        self.assertEqual(label, {"zh": "AI 生成内容", "en": "By AI", "position": "bubble_corner"})

    def test_every_assistant_message_record_is_marked_with_its_generator(self) -> None:
        key = self.create_key()["key"]
        self.chat(key)
        with self.session_factory() as db:
            rows = list(db.scalars(select(Message).order_by(Message.seq)))
        self.assertEqual([(m.role, m.ai_generated) for m in rows], [("user", False), ("assistant", True)])
        self.assertTrue(rows[1].generator.startswith("bw-"))
        self.assertIsNone(rows[0].generator)

    def test_a_website_session_hands_the_page_the_label_for_a_china_tenant(self) -> None:
        from zhideck.models.channels import ChannelInstance

        self.make_china()
        with self.session_factory() as db:
            tenant = db.get(Tenant, self.ids["tenant"])
            self.assertIsNotNone(ai_label.label_for_tenant(db, tenant.id))
            self.assertIsNone(ai_label.label_for_tenant(db, self.ids["other"]))
            self.assertIsNone(db.scalar(select(ChannelInstance.id).limit(1)))  # no channel is needed to check the rule itself
        # the widget schema carries the label through
        from zhideck.schemas.channels import WidgetConfig

        config = WidgetConfig(assistant_name="A", welcome="w", primary_color="#000", ai_label={"zh": "AI 生成", "en": "AI-generated", "position": "bubble_footer"})
        self.assertEqual(config.model_dump()["ai_label"]["zh"], "AI 生成")
        self.assertIsNone(WidgetConfig(assistant_name="A", welcome="w", primary_color="#000").ai_label)

    def test_im_channels_get_the_label_as_a_text_prefix(self) -> None:
        label = ai_label.AiLabel("AI 生成", "AI-generated", "bubble_footer", "【AI 生成】")
        self.assertEqual(ai_label.prefixed("您好", label), "【AI 生成】您好")
        self.assertEqual(ai_label.prefixed("您好", None), "您好")

    def test_other_tenants_environment_rows_are_untouched_by_the_region_rule(self) -> None:
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(Tenant.region).where(Tenant.id == self.ids["other"])), "ap_singapore")
            self.assertIsNotNone(db.scalar(select(TenantModelEnvironment.id)))


# Reuse the harness only: the inherited tests already run in test_open_api and must not run a second time here.
for _name in dir(test_open_api.OpenApiTests):
    if _name.startswith("test_") and _name not in ChinaRegionTests.__dict__:
        setattr(ChinaRegionTests, _name, None)

if __name__ == "__main__":
    unittest.main()
