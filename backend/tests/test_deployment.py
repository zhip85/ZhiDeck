import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from pydantic import ValidationError

from zhideck.bootstrap_production import bootstrap_platform_admin
from zhideck.config import Settings
from zhideck.config import settings as _settings


class ProductionSettingsTests(unittest.TestCase):
    def values(self) -> dict[str, object]:
        return {
            "environment": "production",
            "auth_secret": "a" * 32,
            "model_credentials_secret": "m" * 32,
            "auth_cookie_secure": True,
            "app_origin": "https://beework.example.com",
            "bootstrap_platform_admin_password": "strong-initial-password",
        }

    def test_production_settings_accept_secure_values(self) -> None:
        settings = Settings(**self.values())
        self.assertEqual(settings.environment, "production")

    def test_production_rejects_the_development_platform_password(self) -> None:
        values = self.values() | {"bootstrap_platform_admin_password": "BeeWork-Platform-2026!"}
        with self.assertRaises(ValidationError):
            Settings(**values)

    def test_production_rejects_a_short_platform_password(self) -> None:
        values = self.values() | {"bootstrap_platform_admin_password": "too-short"}
        with self.assertRaises(ValidationError):
            Settings(**values)

    def test_production_rejects_example_placeholders(self) -> None:
        secret_fields = (
            "auth_secret",
            "model_credentials_secret",
            "bootstrap_platform_admin_password",
            "litellm_master_key",
            "metrics_token",
        )
        for field in secret_fields:
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Settings(**(self.values() | {field: "CHANGE_ME_AT_LEAST_32_RANDOM_CHARACTERS"}))


class ProductionBootstrapTests(unittest.TestCase):
    @patch("zhideck.bootstrap_production.SessionLocal")
    def test_existing_non_platform_user_is_not_elevated(self, session_local: MagicMock) -> None:
        user = SimpleNamespace(is_platform_admin=False)
        db = session_local.begin.return_value.__enter__.return_value
        db.scalar.return_value = user

        with self.assertRaisesRegex(RuntimeError, "refusing to grant"):
            bootstrap_platform_admin()

        self.assertFalse(user.is_platform_admin)

    @patch("zhideck.bootstrap_production.SessionLocal")
    def test_existing_platform_admin_is_idempotent(self, session_local: MagicMock) -> None:
        user = SimpleNamespace(is_platform_admin=True)
        db = session_local.begin.return_value.__enter__.return_value
        db.scalar.return_value = user

        bootstrap_platform_admin()

        db.add.assert_not_called()



class PrivateDeploymentSwitchTests(unittest.TestCase):
    def production_values(self) -> dict[str, object]:
        return {
            "environment": "production",
            "auth_secret": "a" * 32,
            "model_credentials_secret": "m" * 32,
            "auth_cookie_secure": True,
            "app_origin": "https://beework.example.com",
            "bootstrap_platform_admin_password": "strong-initial-password",
            "litellm_master_key": "lm-test-key",
            "metrics_token": "metrics-test-token",
            "multi_tenant_enabled": False,
            "billing_enabled": False,
            "bootstrap_admin_password": "a-real-tenant-password",
        }

    def test_invalid_internal_network_is_rejected_at_startup(self) -> None:
        with self.assertRaises(ValidationError):
            Settings(environment="development", internal_network_allowlist="10.0.0.0/8,not-a-network")

    def test_single_tenant_install_requires_a_real_tenant_admin_password(self) -> None:
        values = self.production_values() | {"bootstrap_admin_password": "too-short"}
        with self.assertRaises(ValidationError) as caught:
            Settings(**values)
        self.assertIn("BOOTSTRAP_ADMIN_PASSWORD", str(caught.exception))

    def test_single_tenant_install_rejects_the_development_password(self) -> None:
        values = self.production_values() | {"bootstrap_admin_password": "Beework-Dev-2026!"}
        with self.assertRaises(ValidationError) as caught:
            Settings(**values)
        self.assertIn("BOOTSTRAP_ADMIN_PASSWORD", str(caught.exception))

    def test_single_tenant_install_requires_an_administrator_email(self) -> None:
        values = self.production_values() | {"bootstrap_admin_email": "  "}
        with self.assertRaises(ValidationError) as caught:
            Settings(**values)
        self.assertIn("BOOTSTRAP_ADMIN_EMAIL", str(caught.exception))

    def test_single_tenant_install_accepts_a_strong_password(self) -> None:
        settings = Settings(**self.production_values())
        self.assertFalse(settings.multi_tenant_enabled)
        self.assertFalse(settings.billing_enabled)


class DeploymentGuardTests(unittest.TestCase):
    def test_disabled_modules_raise_404(self) -> None:
        from zhideck.deployment import require_billing, require_multi_tenant
        from zhideck.errors import ApiError

        with patch.object(_settings, "multi_tenant_enabled", False), patch.object(_settings, "billing_enabled", False):
            for guard in (require_multi_tenant, require_billing):
                with self.assertRaises(ApiError) as caught:
                    guard()
                self.assertEqual(caught.exception.status_code, 404)


class InternalAllowlistTests(unittest.TestCase):
    def test_only_explicit_networks_are_allowed(self) -> None:
        from zhideck.deployment import address_is_allowed_internal, internal_allowlist

        with patch.object(_settings, "internal_network_allowlist", "10.0.0.0/8, 192.168.1.0/24"):
            self.assertEqual(len(internal_allowlist()), 2)
            self.assertTrue(address_is_allowed_internal("10.2.3.4"))
            self.assertTrue(address_is_allowed_internal("192.168.1.7"))
            self.assertFalse(address_is_allowed_internal("192.168.2.7"))
            self.assertFalse(address_is_allowed_internal("93.184.216.34"))
        with patch.object(_settings, "internal_network_allowlist", ""):
            self.assertFalse(address_is_allowed_internal("10.2.3.4"))



class SingleTenantBootstrapTests(unittest.TestCase):
    def setUp(self) -> None:
        from sqlalchemy import create_engine, event
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        from zhideck.models import Base

        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)

    def test_it_creates_one_fixed_tenant_with_an_enterprise_subscription(self) -> None:
        from sqlalchemy import func, select

        from zhideck.bootstrap_production import bootstrap_single_tenant
        from zhideck.entitlements import QUOTA_KEYS
        from zhideck.models import Membership, Tenant, User
        from zhideck.models.plans import TenantSubscription

        with (
            patch("zhideck.bootstrap_production.SessionLocal", self.sessions),
            patch.object(_settings, "multi_tenant_enabled", False),
            patch.object(_settings, "single_tenant_name", "In-house"),
            patch.object(_settings, "single_tenant_slug", "in-house"),
            patch.object(_settings, "bootstrap_admin_email", "owner@example.com"),
            patch.object(_settings, "bootstrap_admin_name", "Owner"),
            patch.object(_settings, "bootstrap_admin_password", "a-real-tenant-password"),
        ):
            bootstrap_single_tenant()
            bootstrap_single_tenant()

        with self.sessions() as db:
            tenant = db.scalar(select(Tenant).where(Tenant.slug == "in-house"))
            user = db.scalar(select(User).where(User.email == "owner@example.com"))
            membership = db.scalar(select(Membership).where(Membership.tenant_id == tenant.id, Membership.user_id == user.id))
            subscription = db.scalar(
                select(TenantSubscription).where(
                    TenantSubscription.tenant_id == tenant.id,
                    TenantSubscription.is_current.is_(True),
                )
            )
            self.assertIsNotNone(tenant)
            self.assertIsNotNone(user)
            self.assertEqual(membership.role, "tenant_admin")
            self.assertEqual(tenant.plan, "enterprise")
            self.assertEqual(subscription.quotas, {key: None for key in QUOTA_KEYS})
            self.assertEqual(subscription.overage_policy, {key: "soft" for key in QUOTA_KEYS})
            self.assertEqual(db.scalar(select(func.count()).select_from(TenantSubscription)), 1)

    def test_it_replaces_a_non_enterprise_subscription_snapshot(self) -> None:
        from sqlalchemy import func, select

        from zhideck.bootstrap_production import bootstrap_single_tenant
        from zhideck.entitlements import create_subscription, ensure_default_plans, has_entitlement
        from zhideck.models import Tenant
        from zhideck.models.plans import TenantSubscription

        with self.sessions.begin() as db:
            ensure_default_plans(db)
            tenant = Tenant(name="In-house", slug="in-house", plan="standard", seat_limit=5)
            db.add(tenant)
            db.flush()
            create_subscription(db, tenant)
            self.assertFalse(has_entitlement(db, tenant.id, "custom_domain"))

        with (
            patch("zhideck.bootstrap_production.SessionLocal", self.sessions),
            patch.object(_settings, "multi_tenant_enabled", False),
            patch.object(_settings, "single_tenant_name", "In-house"),
            patch.object(_settings, "single_tenant_slug", "in-house"),
            patch.object(_settings, "bootstrap_admin_email", "owner@example.com"),
            patch.object(_settings, "bootstrap_admin_name", "Owner"),
            patch.object(_settings, "bootstrap_admin_password", "a-real-tenant-password"),
        ):
            bootstrap_single_tenant()
            bootstrap_single_tenant()

        with self.sessions() as db:
            tenant = db.scalar(select(Tenant).where(Tenant.slug == "in-house"))
            self.assertEqual(tenant.plan, "enterprise")
            self.assertTrue(has_entitlement(db, tenant.id, "custom_domain"))
            current = db.scalar(
                select(func.count()).select_from(TenantSubscription).where(TenantSubscription.is_current.is_(True))
            )
            self.assertEqual(current, 1)
            self.assertEqual(db.scalar(select(func.count()).select_from(TenantSubscription)), 2)

    def test_it_does_nothing_when_multi_tenancy_stays_on(self) -> None:
        from sqlalchemy import func, select

        from zhideck.bootstrap_production import bootstrap_single_tenant
        from zhideck.models import Tenant

        with (
            patch("zhideck.bootstrap_production.SessionLocal", self.sessions),
            patch.object(_settings, "multi_tenant_enabled", True),
        ):
            bootstrap_single_tenant()

        with self.sessions() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(Tenant)), 0)


class DeploymentRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine, event
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        from zhideck.db import get_db
        from zhideck.main import app

        cls.app = app
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(cls.engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        cls.sessions = sessionmaker(bind=cls.engine, expire_on_commit=False)

        def override_get_db():
            with cls.sessions() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.app.dependency_overrides.clear()
        cls.engine.dispose()

    def setUp(self) -> None:
        from zhideck.models import Base, Membership, Organization, Tenant, User
        from zhideck.security import hash_password

        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        with self.sessions.begin() as db:
            tenant = Tenant(name="Acme", slug="acme", plan="enterprise", seat_limit=10)
            platform = User(
                email="platform@example.com", display_name="Platform",
                password_hash=hash_password("platform admin safe password"), is_platform_admin=True,
            )
            admin = User(
                email="admin@example.com", display_name="Admin",
                password_hash=hash_password("correct horse battery"),
            )
            db.add_all([tenant, platform, admin])
            db.flush()
            org = Organization(tenant_id=tenant.id, name=tenant.name)
            db.add(org)
            db.flush()
            db.add(Membership(tenant_id=tenant.id, user_id=admin.id, organization_id=org.id, role="tenant_admin"))
            self.tenant_id = str(tenant.id)
        self.client.cookies.clear()

    def login(self, email: str, password: str, tenant: str | None = None) -> dict[str, str]:
        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/login", json={"email": email, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        headers = {"X-CSRF-Token": self.client.cookies.get("beework_csrf")}
        if tenant:
            headers["X-Tenant-ID"] = tenant
        return headers

    def test_platform_tenant_routes_are_404_when_multi_tenancy_is_off(self) -> None:
        headers = self.login("platform@example.com", "platform admin safe password")
        with patch.object(_settings, "multi_tenant_enabled", True):
            self.assertEqual(self.client.get("/api/v1/platform/tenants", headers=headers).status_code, 200)
        with patch.object(_settings, "multi_tenant_enabled", False):
            response = self.client.get("/api/v1/platform/tenants", headers=headers)
        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(response.json()["code"], "not_found")

    def test_billing_routes_are_404_when_billing_is_off(self) -> None:
        headers = self.login("admin@example.com", "correct horse battery", self.tenant_id)
        with patch.object(_settings, "billing_enabled", True):
            self.assertEqual(self.client.get("/api/v1/tenant/subscription", headers=headers).status_code, 200)
        with patch.object(_settings, "billing_enabled", False):
            for path in ("/api/v1/tenant/subscription", "/api/v1/tenant/billing/usage"):
                with self.subTest(path=path):
                    response = self.client.get(path, headers=headers)
                    self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(self.client.get("/api/v1/tenant/usage", headers=headers).status_code, 200)


if __name__ == "__main__":
    unittest.main()
