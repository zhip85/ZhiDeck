"""T-124: white-label custom domains — CRUD, verification and the ingress certificate ask endpoint."""

import unittest
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from beework.api import custom_domains as api
from beework.config import settings
from beework.db import get_db
from beework.main import app
from beework.models import (
    AuditEvent,
    Base,
    Membership,
    Organization,
    Tenant,
    TenantCustomDomain,
    User,
)
from beework.security import hash_password
from isolation import disable_external_integrations, stub_public_dns

PASSWORD = "correct horse battery"
PATH = "/api/v1/tenant/custom-domain"
ASK = "/api/v1/public/custom-domain/ask"


class CustomDomainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        stub_public_dns()
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(cls.engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)

        def override_get_db():
            with cls.session_factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.clear()
        cls.engine.dispose()

    def setUp(self) -> None:
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        self.client = TestClient(app)
        with self.session_factory.begin() as db:
            acme = Tenant(name="Acme", slug="acme", plan="enterprise", seat_limit=20)
            other = Tenant(name="Other", slug="other", plan="enterprise", seat_limit=20)
            standard = Tenant(name="Standard", slug="standard", plan="standard", seat_limit=5)
            db.add_all([acme, other, standard])
            db.flush()
            acme_root = Organization(tenant_id=acme.id, name="Acme")
            other_root = Organization(tenant_id=other.id, name="Other")
            standard_root = Organization(tenant_id=standard.id, name="Standard")
            db.add_all([acme_root, other_root, standard_root])
            db.flush()

            def user(email: str, name: str) -> User:
                account = User(email=email, display_name=name, password_hash=hash_password(PASSWORD))
                db.add(account)
                db.flush()
                return account

            admin = user("admin@example.com", "Admin")
            viewer = user("viewer@example.com", "Viewer")
            other_admin = user("other@example.com", "Other Admin")
            standard_admin = user("standard@example.com", "Standard Admin")
            db.add_all([
                Membership(tenant_id=acme.id, user_id=admin.id, organization_id=acme_root.id, role="tenant_admin"),
                Membership(tenant_id=acme.id, user_id=viewer.id, organization_id=acme_root.id, role="viewer"),
                Membership(tenant_id=other.id, user_id=other_admin.id, organization_id=other_root.id, role="tenant_admin"),
                Membership(tenant_id=standard.id, user_id=standard_admin.id, organization_id=standard_root.id, role="tenant_admin"),
            ])
            self.ids = {"acme": str(acme.id), "other": str(other.id), "standard": str(standard.id)}

    def login(self, email: str, tenant: str) -> dict[str, str]:
        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        return {"X-CSRF-Token": self.client.cookies.get("beework_csrf"), "X-Tenant-ID": tenant}

    def put(self, headers: dict[str, str], domain: str, row_version: int | None = None):
        body = {"domain": domain}
        if row_version is not None:
            body["row_version"] = row_version
        return self.client.put(PATH, json=body, headers=headers)

    def test_bind_read_and_remove(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        response = self.put(headers, "AI.Example.com.")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual((data["domain"], data["status"], data["row_version"]), ("ai.example.com", "pending", 1))
        self.assertTrue(data["verification_token"])

        self.assertEqual(self.client.get(PATH, headers=headers).json()["domain"], "ai.example.com")
        updated = self.put(headers, "portal.example.com", data["row_version"])
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual((updated.json()["domain"], updated.json()["row_version"]), ("portal.example.com", 2))

        self.assertEqual(self.client.delete(PATH, headers=headers).status_code, 204)
        self.assertIsNone(self.client.get(PATH, headers=headers).json())
        with self.session_factory() as db:
            actions = set(db.scalars(select(AuditEvent.action)).all())
        self.assertTrue({"tenant.custom_domain_updated", "tenant.custom_domain_removed"} <= actions)

    def test_stale_row_version_is_a_conflict(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        self.assertEqual(self.put(headers, "ai.example.com").status_code, 200)
        self.put(headers, "ai.example.com", 1)
        stale = self.put(headers, "portal.example.com", 1)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["code"], "conflict.stale")

    def test_viewer_cannot_change_the_binding(self) -> None:
        response = self.put(self.login("viewer@example.com", self.ids["acme"]), "ai.example.com")
        self.assertEqual(response.status_code, 403, response.text)

    def test_another_tenant_cannot_take_the_same_domain(self) -> None:
        self.assertEqual(self.put(self.login("admin@example.com", self.ids["acme"]), "ai.example.com").status_code, 200)
        taken = self.put(self.login("other@example.com", self.ids["other"]), "ai.example.com")
        self.assertEqual(taken.status_code, 409, taken.text)
        self.assertEqual(taken.json()["code"], "custom_domain.taken")

    def test_plan_without_custom_domain_is_locked(self) -> None:
        response = self.put(self.login("standard@example.com", self.ids["standard"]), "ai.example.com")
        self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(response.json()["code"], "plan.feature_locked")

    def test_domain_must_be_a_bare_host_name(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        for value in ("https://ai.example.com", "ai.example.com/path", "192.168.1.1", "not a domain"):
            with self.subTest(value=value):
                response = self.put(headers, value)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "custom_domain.invalid")

    def test_verification_needs_a_configured_target(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        self.put(headers, "ai.example.com")
        with patch.object(settings, "custom_domain_target", ""):
            response = self.client.post(f"{PATH}/verify", headers=headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["code"], "custom_domain.target_not_configured")

    def test_update_without_row_version_is_refused(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        created = self.put(headers, "ai.example.com")  # first binding: no row_version needed
        self.assertEqual(created.status_code, 200, created.text)
        refused = self.put(headers, "portal.example.com")  # an existing row must carry the version
        self.assertEqual(refused.status_code, 422, refused.text)
        self.assertEqual(refused.json()["code"], "conflict.row_version_required")
        current = self.client.get(PATH, headers=headers).json()
        self.assertEqual((current["domain"], current["row_version"]), ("ai.example.com", 1))  # nothing was overwritten
        ok = self.put(headers, "portal.example.com", current["row_version"])
        self.assertEqual(ok.status_code, 200, ok.text)

    def test_verification_activates_the_binding_for_on_demand_tls(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        self.put(headers, "ai.example.com")
        with (
            patch.object(settings, "custom_domain_target", "console.example.com"),
            patch.object(api, "_resolve_addresses", return_value={"203.0.113.10"}),
        ):
            verified = self.client.post(f"{PATH}/verify", headers=headers)
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertEqual(verified.json()["status"], "active")
        self.assertIsNotNone(verified.json()["verified_at"])
        self.assertEqual(self.client.get(ASK, params={"domain": "ai.example.com"}).status_code, 204)
        self.assertEqual(self.client.get(ASK, params={"domain": "unknown.example.com"}).status_code, 404)
        with patch.object(api, "has_entitlement", return_value=False):
            self.assertEqual(self.client.get(ASK, params={"domain": "ai.example.com"}).status_code, 404)

    def test_dns_mismatch_keeps_the_binding_pending(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        self.put(headers, "ai.example.com")
        with (
            patch.object(settings, "custom_domain_target", "console.example.com"),
            patch.object(api, "_resolve_addresses", side_effect=[{"203.0.113.10"}, {"198.51.100.7"}]),
        ):
            response = self.client.post(f"{PATH}/verify", headers=headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["code"], "custom_domain.dns_mismatch")
        self.assertEqual(self.client.get(PATH, headers=headers).json()["status"], "pending")

    def test_other_tenants_never_see_the_binding(self) -> None:
        self.put(self.login("admin@example.com", self.ids["acme"]), "ai.example.com")
        other = self.login("other@example.com", self.ids["other"])
        self.assertIsNone(self.client.get(PATH, headers=other).json())
        self.assertEqual(self.client.get(ASK, params={"domain": "ai.example.com"}).status_code, 404)

    def test_the_platform_host_cannot_be_used(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        with patch.object(settings, "app_origin", "https://beework.example.com"):
            response = self.put(headers, "beework.example.com")
        self.assertEqual(response.status_code, 422, response.text)

    def test_a_downgraded_tenant_loses_the_binding(self) -> None:
        from beework.models.plans import TenantSubscription

        headers = self.login("admin@example.com", self.ids["acme"])
        self.assertEqual(self.put(headers, "ai.example.com").status_code, 200)
        with self.session_factory.begin() as db:
            db.scalar(select(TenantCustomDomain)).status = "active"
        self.assertEqual(self.client.get(PATH, headers=headers).status_code, 200)
        self.assertEqual(self.client.get(ASK, params={"domain": "ai.example.com"}).status_code, 204)

        with self.session_factory.begin() as db:  # the plan no longer includes the add-on
            db.get(Tenant, UUID(self.ids["acme"])).plan = "standard"
            for row in db.scalars(select(TenantSubscription).where(TenantSubscription.tenant_id == UUID(self.ids["acme"]))):
                db.delete(row)
        denied = self.client.get(PATH, headers=headers)
        self.assertEqual((denied.status_code, denied.json()["code"]), (403, "plan.feature_locked"))
        self.assertEqual(self.client.get(ASK, params={"domain": "ai.example.com"}).status_code, 404)
        self.assertEqual(self.client.delete(PATH, headers=headers).status_code, 204)  # the tenant can still unbind


if __name__ == "__main__":
    unittest.main()
