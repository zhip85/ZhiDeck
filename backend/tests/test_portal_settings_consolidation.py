"""The legacy default belongs to the AI publication, not portal experience saves."""
import unittest
from uuid import UUID, uuid4

from sqlalchemy import select

import test_assistants  # noqa: F401 -- initialize the shared application before portal fixtures
from test_portal_chat import PortalChatTests
from zhideck import portal_agent_settings as service
from zhideck.api.portal_chat import _default_agent
from zhideck.models import AuditEvent, Membership
from zhideck.models.assistants import Assistant
from zhideck.models.portal import PortalSettings


class PortalSettingsConsolidationTests(PortalChatTests):
    def save_ai(self, config):
        self.admin = self.login('admin')
        state = self.client.get('/api/v1/portal/agent', headers=self.admin).json()
        return self.client.put('/api/v1/portal/agent', headers=self.admin,
            json={'row_version': state['row_version'], 'config': config})

    def publish_ai(self, saved, rollback=None):
        return self.client.post('/api/v1/portal/agent/publish', headers=self.admin,
            json={'row_version': saved['row_version'], 'platform_version_id': saved['platform_version_id'], 'rollback_version_id': rollback})

    def test_selection_is_draft_until_published_and_survives_rollback(self):
        saved = self.save_ai({'mode': 'legacy_assistant', 'legacy_assistant_id': self.assistant_id})
        self.assertEqual(saved.status_code, 200, saved.text)
        with self.session_factory() as db:
            self.assertIsNone(service.effective(db, self.ids['tenant'])['legacy_assistant_id'])
        published = self.publish_ai(saved.json())
        self.assertEqual(published.status_code, 200, published.text)
        version = published.json()['live_version_id']
        with self.session_factory() as db:
            member = db.scalar(select(Membership).where(Membership.user_id == self.ids['emp1']))
            self.assertEqual(_default_agent(db, member), UUID(self.assistant_id))
            self.assertIsNone(db.get(PortalSettings, self.ids['tenant']))
            self.assertTrue(db.scalar(select(AuditEvent.id).where(AuditEvent.action == 'portal_agent.published')))
        self.assertEqual(self.ask_without_an_app(self.emp()).status_code, 200)
        saved = self.save_ai({'mode': 'builtin'})
        self.assertEqual(self.publish_ai(saved.json()).status_code, 200)
        state = self.client.get('/api/v1/portal/agent', headers=self.admin).json()
        reverted = self.publish_ai(state, version)
        self.assertEqual(reverted.status_code, 200, reverted.text)
        self.assertEqual(reverted.json()['effective']['legacy_assistant_id'], self.assistant_id)
        self.assertEqual(self.ask_without_an_app(self.emp()).status_code, 200)

    def test_legacy_fallback_is_frozen_on_publication(self):
        with self.session_factory.begin() as db:
            db.add(PortalSettings(tenant_id=self.ids['tenant'], default_assistant_id=UUID(self.assistant_id)))
        saved = self.save_ai({'mode': 'legacy_assistant'})
        published = self.publish_ai(saved.json())
        self.assertEqual(published.status_code, 200, published.text)
        with self.session_factory.begin() as db:
            db.get(PortalSettings, self.ids['tenant']).default_assistant_id = None
        with self.session_factory() as db:
            self.assertEqual(service.effective(db, self.ids['tenant'])['legacy_assistant_id'], self.assistant_id)

    def test_invalid_and_cross_tenant_selection_and_employee_write_are_rejected(self):
        unknown = str(uuid4())
        preview = self.client.post('/api/v1/portal/agent/preview', headers=self.admin, json={'row_version': 0, 'config': {'mode': 'builtin', 'legacy_assistant_id': unknown}})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertFalse(preview.json()['can_publish'])
        self.assertEqual(self.save_ai({'legacy_assistant_id': unknown}).status_code, 404)
        with self.session_factory.begin() as db:
            original = db.get(Assistant, UUID(self.assistant_id))
            original.status = 'draft'
        self.assertEqual(self.save_ai({'legacy_assistant_id': self.assistant_id}).status_code, 422)
        other = self.login('foreign', self.ids['other'])
        response = self.client.put('/api/v1/portal/agent', headers=other,
            json={'row_version': 0, 'config': {'legacy_assistant_id': self.assistant_id}})
        self.assertEqual(response.status_code, 404, response.text)
        response = self.client.put('/api/v1/portal/agent', headers=self.emp(),
            json={'row_version': 0, 'config': {'legacy_assistant_id': self.assistant_id}})
        self.assertEqual(response.status_code, 403)

    def test_experience_save_preserves_omitted_legacy_fields(self):
        with self.session_factory.begin() as db:
            db.add(PortalSettings(tenant_id=self.ids['tenant'], default_assistant_id=UUID(self.assistant_id), input_placeholder='old hint', answer_style='detailed', row_version=1))
        response = self.client.put('/api/v1/portal/settings', headers=self.admin,
            json={'row_version': 1, 'portal_name': 'Workspace'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['default_assistant_id'], self.assistant_id)
        self.assertEqual(response.json()['input_placeholder'], 'old hint')
        self.assertEqual(response.json()['answer_style'], 'detailed')


def load_tests(loader, _tests, _pattern):
    return unittest.TestSuite(loader.loadTestsFromName(name, PortalSettingsConsolidationTests)
        for name in PortalSettingsConsolidationTests.__dict__ if name.startswith('test_'))
