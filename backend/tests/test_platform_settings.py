import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from isolation import disable_external_integrations
from zhideck.config import settings
from zhideck.db import get_db
from zhideck.main import app
from zhideck.models import AuditEvent, Base, Membership, Organization, Tenant, User
from zhideck.models.platform_settings import PlatformSettings
from zhideck.security import hash_password

PATH = "/api/v1/platform/settings"
PASSWORD = "test platform settings password"


class PlatformSettingsTests(unittest.TestCase):
    def setUp(self):
        disable_external_integrations()
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.session = sessionmaker(bind=engine)
        with self.session.begin() as db:
            tenant = Tenant(name="Local", slug="local", plan="enterprise")
            other = Tenant(name="Other", slug="other", plan="enterprise")
            admin = User(email="platform@example.com", display_name="Platform", password_hash=hash_password(PASSWORD), is_platform_admin=True)
            member = User(email="tenant@example.com", display_name="Tenant", password_hash=hash_password(PASSWORD))
            db.add_all([tenant, other, admin, member, PlatformSettings(id=1, sidebar_cards={})])
            db.flush()
            org = Organization(tenant_id=tenant.id, name="Local")
            db.add(org)
            db.flush()
            db.add(Membership(tenant_id=tenant.id, user_id=member.id, organization_id=org.id, role="tenant_admin"))
            self.other_tenant_id = str(other.id)

        def override_db():
            with self.session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.login("platform")

    def login(self, account):
        self.client.cookies.clear()
        result = self.client.post("/api/v1/auth/login", json={"email": f"{account}@example.com", "password": PASSWORD})
        self.assertEqual(result.status_code, 200, result.text)

    def csrf(self):
        return {"X-CSRF-Token": self.client.cookies["zhideck_csrf"]}

    def audits(self):
        with self.session() as db:
            return list(db.scalars(select(AuditEvent).where(AuditEvent.action == "platform.settings_updated")))

    def test_defaults_persistence_audit_and_stale_write(self):
        with patch.object(settings, "help_center_url", "https://docs.example.com/legacy"):
            initial = self.client.get(PATH).json()
            cards = initial["sidebar_cards"]
            self.assertEqual(cards["help_center_url"], "https://docs.example.com/legacy")
            self.assertEqual(cards["promotion_url"], "/capabilities")
            cards.update(promotion_title="  最新活动  ", promotion_url="/capabilities?tab=all",
                         help_enabled=False, help_center_url="")
            saved = self.client.put(PATH, json=initial, headers=self.csrf())
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()["row_version"], 2)
            self.assertEqual(saved.json()["sidebar_cards"]["promotion_title"], "最新活动")
            self.assertEqual(self.client.put(PATH, json=initial, headers=self.csrf()).status_code, 409)
            self.assertEqual(self.client.get(PATH).json(), saved.json())
            self.login("tenant")
            user = self.client.get("/api/v1/auth/me").json()
            self.assertEqual(user["sidebar_cards"], saved.json()["sidebar_cards"])
            self.assertEqual(user["help_center_url"], "")
        audit, = self.audits()
        self.assertIsNone(audit.tenant_id)
        self.assertIsNotNone(audit.actor_user_id)
        self.assertIn("promotion_title", audit.details["fields"])

    def test_validation_keeps_settings_and_audit_unchanged(self):
        initial = self.client.get(PATH).json()
        for field, value in (
            ("promotion_url", "//external.example.com"),
            ("promotion_url", "/\\external.example.com"),
            ("promotion_url", "javascript:alert(1)"),
            ("promotion_title", "长" * 81),
            ("help_center_url", "https://user:password@example.com"),
            ("help_center_url", "/capabilities"),
        ):
            with self.subTest(field=field, value=value):
                payload = {**initial, "sidebar_cards": {**initial["sidebar_cards"], field: value}}
                result = self.client.put(PATH, json=payload, headers=self.csrf())
                self.assertEqual(result.status_code, 422, result.text)
        self.assertEqual(self.client.get(PATH).json(), initial)
        self.assertEqual(self.audits(), [])

    def test_permissions_and_tenant_boundary(self):
        initial = self.client.get(PATH).json()
        self.assertEqual(self.client.put(PATH, json=initial).status_code, 403)
        self.login("tenant")
        self.assertEqual(self.client.get(PATH).status_code, 403)
        self.assertEqual(self.client.put(PATH, json=initial, headers=self.csrf()).status_code, 403)
        self.assertEqual(self.client.put(PATH, json=initial, headers={**self.csrf(), "X-Tenant-ID": self.other_tenant_id}).status_code, 403)
        # The singleton has no tenant-scoped resource URL.
        self.assertEqual(self.client.put(f"{PATH}/{self.other_tenant_id}", json=initial, headers=self.csrf()).status_code, 404)
        self.assertEqual(self.audits(), [])
