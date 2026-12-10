"""Employee home (T-185): the enterprise-AI notice reaches tenant admins and cannot be spammed."""

import unittest
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select

import test_assistants
from zhideck.models import Membership, Organization, User, utc_now
from zhideck.models.notifications import InAppNotification
from zhideck.security import hash_password


class PortalModelConfigNoticeTests(test_assistants.AssistantTests):
    def setUp(self) -> None:
        super().setUp()
        with self.session_factory.begin() as db:
            tenant_id = UUID(self.ids["tenant"])
            root = db.scalar(select(Organization).where(Organization.tenant_id == tenant_id, Organization.name == "Acme"))
            account = User(email="emp@example.com", display_name="Emp One", password_hash=hash_password(test_assistants.PASSWORD))
            db.add(account)
            db.flush()
            db.add(Membership(tenant_id=tenant_id, user_id=account.id, organization_id=root.id, role="employee"))
            self.employee_id = account.id
        self.admin = self.login("admin@example.com")
        self.staff = self.login("emp@example.com")

    def notices(self) -> list[InAppNotification]:
        with self.session_factory() as db:
            return list(db.scalars(select(InAppNotification).order_by(InAppNotification.created_at)))

    def test_notice_reaches_tenant_admins_with_an_in_app_link(self) -> None:
        response = self.client.post("/api/v1/portal/me/model-config/notice", json={}, headers=self.staff)
        self.assertEqual(response.status_code, 204, response.text)
        rows = self.notices()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].type, "portal.model_config_requested")
        self.assertEqual(rows[0].title, "Emp One 请求配置企业 AI 模型")
        self.assertEqual(rows[0].link, "/platform/portal-agent")
        self.assertEqual(rows[0].params["employee_id"], str(self.employee_id))
        with self.session_factory() as db:
            admin = db.scalar(select(User).where(User.email == "admin@example.com"))
            other_admin = db.scalar(select(User).where(User.email == "other@example.com"))
        self.assertEqual(rows[0].recipient_id, admin.id)  # only this tenant's admins
        self.assertNotEqual(rows[0].recipient_id, other_admin.id)

    def test_repeated_clicks_within_a_day_do_not_create_more_notifications(self) -> None:
        for _ in range(3):
            self.assertEqual(self.client.post("/api/v1/portal/me/model-config/notice", json={}, headers=self.staff).status_code, 204)
        self.assertEqual(len(self.notices()), 1)

    def test_a_later_request_is_allowed_again(self) -> None:
        self.assertEqual(self.client.post("/api/v1/portal/me/model-config/notice", json={}, headers=self.staff).status_code, 204)
        with self.session_factory.begin() as db:
            for row in db.scalars(select(InAppNotification)):
                row.created_at = utc_now() - timedelta(hours=25)
        self.assertEqual(self.client.post("/api/v1/portal/me/model-config/notice", json={}, headers=self.staff).status_code, 204)
        self.assertEqual(len(self.notices()), 2)


if __name__ == "__main__":
    unittest.main()
