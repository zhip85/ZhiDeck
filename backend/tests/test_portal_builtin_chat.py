"""Builtin chat uses tenant runtime without publishing an ordinary assistant."""
from sqlalchemy import select

import test_assistants  # noqa: F401
from test_portal_chat import PortalChatTests
from zhideck.models.conversations import Conversation


class PortalBuiltinChatTests(PortalChatTests):
    def test_builtin_chat_freezes_identity(self):
        headers = self.emp()
        response = self.send(headers, app_id=None)
        self.assertEqual(response.status_code, 200, response.text)
        cid = response.json()["conversation_id"]
        with self.session_factory() as db:
            from uuid import UUID
            conversation = db.get(Conversation, UUID(cid))
            self.assertIsNotNone(conversation.portal_agent_snapshot)
            frozen = conversation.portal_agent_snapshot
        response = self.send(headers, app_id=None, conversation_id=cid)
        self.assertEqual(response.status_code, 200, response.text)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(Conversation).where(Conversation.id == UUID(cid))).portal_agent_snapshot, frozen)

    def test_builtin_is_hidden_from_console_and_does_not_use_assistant_quota(self):
        headers = self.emp()
        response = self.send(headers, app_id=None)
        self.assertEqual(response.status_code, 200, response.text)
        from uuid import UUID
        with self.session_factory() as db:
            identity = db.get(Conversation, UUID(response.json()["conversation_id"])).assistant_id
            from zhideck.channel_chat import resolve_target
            from zhideck.errors import ApiError
            from zhideck.models import Tenant
            with self.assertRaises(ApiError) as rejected:
                resolve_target(db, db.get(Tenant, UUID(str(self.ids["tenant"]))), identity, "production", "bypass portal")
            self.assertEqual(rejected.exception.status_code, 404)
        admin = self.login("admin")
        listed = self.client.get("/api/v1/assistants", headers=admin)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertNotIn(str(identity), [item["id"] for item in listed.json()["items"]])
        self.assertEqual(self.client.delete(f"/api/v1/assistants/{identity}", headers=admin).status_code, 404)

    def test_a_deleted_legacy_default_does_not_silently_switch_to_builtin(self):
        self.assertEqual(self.set_default_agent(self.assistant_id), 200)
        from uuid import UUID

        from zhideck import portal_agent_settings as settings
        from zhideck.models.portal import PortalSettings
        with self.session_factory.begin() as db:
            settings._lock(db, UUID(str(self.ids["tenant"])))
        with self.session_factory.begin() as db:
            row = db.get(PortalSettings, UUID(str(self.ids["tenant"])))
            row.default_assistant_id = None  # Legacy storage no longer owns the published selection.
            from zhideck.models import utc_now
            from zhideck.models.assistants import Assistant
            db.get(Assistant, UUID(self.assistant_id)).deleted_at = utc_now()
        response = self.send(self.emp(), app_id=None)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["code"], "portal.no_default_agent")

    def test_deleted_app_conversation_cannot_be_reclassified_as_default_agent(self):
        self.assertEqual(self.set_default_agent(self.assistant_id), 200)
        headers = self.emp()
        response = self.send(headers)
        self.assertEqual(response.status_code, 200, response.text)
        from uuid import UUID

        from zhideck.models.portal import PortalApp
        with self.session_factory.begin() as db:
            db.delete(db.get(PortalApp, UUID(self.app_id)))
        continued = self.send(headers, app_id=None, conversation_id=response.json()["conversation_id"])
        self.assertIn(continued.status_code, (404, 409), continued.text)

    def test_old_default_history_remains_readable_when_delisted_apps_are_hidden(self):
        self.assertEqual(self.set_default_agent(self.assistant_id), 200)
        headers = self.emp()
        response = self.ask_without_an_app(headers)
        self.assertEqual(response.status_code, 200, response.text)
        cid = response.json()["conversation_id"]
        from uuid import UUID

        from zhideck.models.runtime import Run
        with self.session_factory.begin() as db:
            db.get(Conversation, UUID(cid)).portal_agent_snapshot = None
            self.assertIsNotNone(db.get(Run, UUID(response.json()["run_id"])).version_id)
        self.settings(delisted_history="hidden")
        headers = self.emp()  # Settings helper signs in as the administrator.
        rows = self.conversations(headers)
        self.assertIn(cid, [item["id"] for item in rows["items"]])
        self.assertTrue(next(item for item in rows["items"] if item["id"] == cid)["readonly"])
        messages = self.client.get(f"/api/v1/portal/me/conversations/{cid}/messages", headers=headers)
        self.assertEqual(messages.status_code, 200, messages.text)
        self.assertTrue(messages.json()["messages"])
        continued = self.ask_without_an_app(headers, conversation_id=cid)
        self.assertEqual(continued.status_code, 409, continued.text)

    def test_legacy_reference_does_not_switch_entry_before_mode_publication(self):
        self.settings(default_assistant_id=self.assistant_id)
        admin = self.login("admin")
        state = self.client.get("/api/v1/portal/agent", headers=admin).json()
        self.assertEqual(state["effective"]["mode"], "builtin")


def load_tests(loader, _tests, _pattern):
    import unittest
    return unittest.TestSuite(loader.loadTestsFromName(name, PortalBuiltinChatTests) for name in PortalBuiltinChatTests.__dict__ if name.startswith("test_"))
