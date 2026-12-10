"""Publication semantics against real ORM persistence (isolated SQLite)."""
from sqlalchemy import func, select

import test_assistants
from zhideck import portal_agent_settings as service
from zhideck.errors import ApiError
from zhideck.models import User
from zhideck.models.portal_agent import PortalAgentSettings, PortalAgentVersion


class PortalAgentSettingsTests(test_assistants.AssistantTests):
    def actor(self, db):
        user = db.scalar(select(User).where(User.email == "admin@example.com"))
        user.is_platform_admin = True
        db.commit()
        return user

    def test_read_does_not_create_rows(self):
        with self.session_factory() as db:
            user = self.actor(db)
            self.assertIsNotNone(user)
            service.state(db, None)
            self.assertEqual(db.scalar(select(func.count()).select_from(PortalAgentSettings)), 0)

    def test_draft_publish_inherit_and_rollback(self):
        with self.session_factory() as db:
            user = self.actor(db)
            first = service.change(db, None, user.id, 0, config={"welcome": "first"})
            self.assertEqual(first["effective"]["welcome"], "")
            published = service.change(db, None, user.id, 1, publish=True)
            first_id = published["live_version_id"]
            service.change(db, None, user.id, 2, config={"welcome": "second"})
            second = service.change(db, None, user.id, 3, publish=True)
            self.assertEqual(second["effective"]["welcome"], "second")
            from uuid import UUID
            reverted = service.change(db, None, user.id, 4, publish=True, rollback_version_id=UUID(first_id))
            self.assertEqual(reverted["effective"]["welcome"], "first")
            self.assertNotEqual(reverted["live_version_id"], first_id)
            self.assertEqual(db.scalar(select(func.count()).select_from(PortalAgentVersion)), 3)

    def test_stale_update_rejected(self):
        with self.session_factory() as db:
            user = self.actor(db)
            service.change(db, None, user.id, 0, config={})
            with self.assertRaises(ApiError) as error:
                service.change(db, None, user.id, 0, config={"welcome": "overwrite"})
            self.assertEqual(error.exception.status_code, 409)

    def test_tenant_draft_publishes_only_after_review_and_is_isolated(self):
        headers = self.login("admin@example.com")
        path = "/api/v1/portal/agent"
        before = self.client.get(path, headers=headers)
        self.assertEqual(before.status_code, 200, before.text)
        saved = self.client.put(path, headers=headers, json={"row_version": 0, "config": {"welcome": "Hello", "suggested_questions": []}})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["effective"]["welcome"], "")
        published = self.client.post(path + "/publish", headers=headers, json={"row_version": 1})
        self.assertEqual(published.status_code, 200, published.text)
        self.assertEqual(published.json()["effective"]["welcome"], "Hello")
        stale = self.client.put(path, headers=headers, json={"row_version": 1, "config": {}})
        self.assertEqual(stale.status_code, 409, stale.text)
        other = self.login("other@example.com", self.ids["other"])
        other_state = self.client.get(path, headers=other)
        self.assertEqual(other_state.json()["effective"]["welcome"], "")
        response = self.client.post(path + "/publish", headers=other, json={"row_version": 1, "rollback_version_id": published.json()["live_version_id"]})
        # No local draft exists yet: stale version is rejected without revealing foreign data.
        self.assertEqual(response.status_code, 409, response.text)

    def test_write_permissions_validation_and_csrf(self):
        path = "/api/v1/portal/agent"
        headers = self.login("viewer@example.com")
        self.assertEqual(self.client.put(path, headers=headers, json={"row_version": 0, "config": {}}).status_code, 403)
        headers = self.login("admin@example.com")
        self.assertEqual(self.client.put(path, headers={"X-Tenant-ID": headers["X-Tenant-ID"]}, json={"row_version": 0, "config": {}}).status_code, 403)
        response = self.client.put(path, headers=headers, json={"row_version": 0, "config": {"base_prompt": "replace platform"}})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get("/api/v1/platform/portal-agent", headers=headers).status_code, 403)

    def test_cross_tenant_rollback_is_not_found(self):
        path = "/api/v1/portal/agent"
        admin = self.login("admin@example.com")
        self.assertEqual(self.client.put(path, headers=admin, json={"row_version": 0, "config": {}}).status_code, 200)
        own = self.client.post(path + "/publish", headers=admin, json={"row_version": 1}).json()
        other = self.login("other@example.com", self.ids["other"])
        self.assertEqual(self.client.put(path, headers=other, json={"row_version": 0, "config": {}}).status_code, 200)
        foreign = self.client.post(path + "/publish", headers=other, json={"row_version": 1, "rollback_version_id": own["live_version_id"]})
        self.assertEqual(foreign.status_code, 404, foreign.text)
        self.assertEqual(self.client.get(path, headers=other).json()["row_version"], 1)

    def test_platform_publish_checks_current_version_and_audits_without_prompt_text(self):
        with self.session_factory() as db:
            self.actor(db)
        headers = self.login("admin@example.com")
        path = "/api/v1/platform/portal-agent"
        saved = self.client.put(path, headers=headers, json={"row_version": 0, "config": {"base_prompt": "private instructions"}})
        self.assertEqual(saved.status_code, 200, saved.text)
        first = self.client.post(path + "/publish", headers=headers, json={"row_version": 1})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(self.client.post(path + "/publish", headers=headers, json={"row_version": 1}).status_code, 409)
        from zhideck.models import AuditEvent
        with self.session_factory() as db:
            records = list(db.scalars(select(AuditEvent).where(AuditEvent.action.like("portal_agent.%"))))
            self.assertEqual(len(records), 2)
            self.assertTrue(all(isinstance(value, str) for record in records for value in record.details.values()))
            self.assertNotIn("private instructions", str([record.details for record in records]))
            published_audit = next(record for record in records if record.action == "portal_agent.published")
            self.assertEqual(published_audit.details["version_id"], first.json()["live_version_id"])
            self.assertEqual(published_audit.details["mode"], "platform")

    def test_preview_rejects_disabled_model_with_the_same_error_as_publish(self):
        from zhideck.models import PlatformModel
        headers = self.login("admin@example.com")
        with self.session_factory.begin() as db:
            model = db.scalar(select(PlatformModel))
            model_id = str(model.id)
            model.status = "disabled"
        path = "/api/v1/portal/agent"
        payload = {"row_version": 0, "config": {"model_id": model_id}}
        preview = self.client.post(path + "/preview", headers=headers, json=payload)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertFalse(preview.json()["can_publish"])
        self.assertFalse(preview.json()["model_ready"])
        self.assertEqual(self.client.get(path, headers=headers).json()["row_version"], 0)
        self.assertEqual(self.client.put(path, headers=headers, json=payload).status_code, 200)
        published = self.client.post(path + "/publish", headers=headers, json={"row_version": 1})
        self.assertEqual(published.status_code, 503, published.text)
        self.assertEqual(preview.json()["validation_errors"][0]["code"], published.json()["code"])

    def test_preview_has_effective_before_after_values_and_restored_sources(self):
        headers = self.login("admin@example.com")
        with self.session_factory() as db:
            actor = self.actor(db)
            service.change(db, None, actor.id, 0, config={"welcome": "platform"})
            platform = service.change(db, None, actor.id, 1, publish=True)
        path = "/api/v1/portal/agent"
        self.client.put(path, headers=headers, json={"row_version": 0, "config": {"welcome": "enterprise"}})
        self.client.post(path + "/publish", headers=headers, json={"row_version": 1, "platform_version_id": platform["live_version_id"]})
        preview = self.client.post(path + "/preview", headers=headers, json={"row_version": 2, "config": {}})
        self.assertEqual(preview.status_code, 200, preview.text)
        change = next(item for item in preview.json()["changes"] if item["field"] == "welcome")
        self.assertEqual(change, {"field": "welcome", "before": "enterprise", "after": "platform", "before_source": "enterprise", "after_source": "platform"})
        self.assertEqual(self.client.get(path, headers=headers).json()["effective"]["welcome"], "enterprise")

    def test_preview_checks_legacy_reference_and_platform_model(self):
        headers = self.login("admin@example.com")
        tenant_path = "/api/v1/portal/agent"
        response = self.client.post(tenant_path + "/preview", headers=headers,
            json={"row_version": 0, "config": {"mode": "legacy_assistant"}})
        self.assertFalse(response.json()["can_publish"])
        self.assertEqual(response.json()["validation_errors"][0]["code"], "portal.default_agent_invalid")
        with self.session_factory() as db:
            self.actor(db)
        from uuid import uuid4
        response = self.client.post("/api/v1/platform/portal-agent/preview", headers=headers,
            json={"row_version": 0, "config": {"model_policy": "prefer_model", "model_id": str(uuid4())}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["can_publish"])
        self.assertEqual(response.json()["validation_errors"][0]["code"], "portal.default_model_invalid")


def load_tests(loader, _tests, _pattern):
    import unittest
    return unittest.TestSuite(loader.loadTestsFromName(name, PortalAgentSettingsTests)
                              for name in PortalAgentSettingsTests.__dict__ if name.startswith("test_"))
