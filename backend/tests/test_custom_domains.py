"""T-124: white-label custom domains — CRUD, verification and the ingress certificate ask endpoint."""

import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from isolation import disable_external_integrations, stub_public_dns
from zhideck.api import custom_domains as api
from zhideck.config import settings
from zhideck.db import get_db
from zhideck.main import app
from zhideck.models import (
    AuditEvent,
    Base,
    Membership,
    Organization,
    Tenant,
    TenantCustomDomain,
    User,
)
from zhideck.security import hash_password

PASSWORD = "correct horse battery"
PATH = "/api/v1/tenant/custom-domain"
ASK = "/api/v1/public/custom-domain/ask"
CONTEXT = "/api/v1/public/custom-domain/context"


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

    def put(
        self,
        headers: dict[str, str],
        domain: str,
        row_version: int | None = None,
        *,
        origin: str | None = None,
    ):
        body = {"domain": domain}
        if row_version is not None:
            body["row_version"] = row_version
        request_headers = {**headers, **({"Origin": origin} if origin else {})}
        return self.client.put(PATH, json=body, headers=request_headers)

    def test_bind_read_and_remove(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        response = self.put(headers, "AI.Example.com.")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual((data["domain"], data["status"], data["row_version"]), ("ai.example.com", "pending", 1))
        self.assertTrue(data["verification_token"])
        self.assertEqual(data["dns_record_name"], "_beework-verification.ai.example.com")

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
        bound = self.put(headers, "ai.example.com")
        token = bound.json()["verification_token"]
        with (
            patch.object(settings, "custom_domain_target", "console.example.com"),
            patch.object(api, "_resolve_addresses", return_value={"203.0.113.10"}),
            patch.object(api, "_resolve_txt", return_value={token}),
        ):
            verified = self.client.post(f"{PATH}/verify", headers=headers)
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertEqual(verified.json()["status"], "active")
        self.assertIsNotNone(verified.json()["verified_at"])
        self.assertEqual(self.client.get(ASK, params={"domain": "ai.example.com"}).status_code, 204)
        self.assertEqual(self.client.get(ASK, params={"domain": "unknown.example.com"}).status_code, 404)
        context = self.client.get(CONTEXT, headers={"Host": "ai.example.com"})
        self.assertEqual(context.status_code, 200, context.text)
        self.assertEqual(context.json()["tenant_id"], self.ids["acme"])
        allowed = self.put(headers, "ai.example.com", verified.json()["row_version"], origin="https://ai.example.com")
        self.assertEqual(allowed.status_code, 200, allowed.text)
        with patch.object(api, "has_entitlement", return_value=False):
            self.assertEqual(self.client.get(ASK, params={"domain": "ai.example.com"}).status_code, 404)

    def test_context_is_null_without_an_active_binding(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        bound = self.put(headers, "ai.example.com")
        self.assertEqual(bound.status_code, 200, bound.text)
        self.assertEqual(bound.json()["status"], "pending")
        self.client.cookies.clear()

        for host in ("console.example.com", "ai.example.com"):
            with self.subTest(host=host):
                response = self.client.get(CONTEXT, headers={"Host": host})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIsNone(response.json())

    def test_verification_needs_the_txt_record(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        self.put(headers, "ai.example.com")
        with (
            patch.object(settings, "custom_domain_target", "console.example.com"),
            patch.object(api, "_resolve_addresses", return_value={"203.0.113.10"}),
            patch.object(api, "_resolve_txt", return_value=set()),
        ):
            response = self.client.post(f"{PATH}/verify", headers=headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["code"], "custom_domain.txt_missing")
        self.assertEqual(self.client.get(PATH, headers=headers).json()["status"], "pending")

    def test_the_deployment_target_cannot_be_used(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        with patch.object(settings, "custom_domain_target", "console.example.com"):
            response = self.put(headers, "console.example.com")
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["code"], "custom_domain.invalid")

    def activate(self, tenant: str, domain: str) -> None:
        with self.session_factory.begin() as db:
            db.add(TenantCustomDomain(
                tenant_id=UUID(tenant), domain=domain, status="active", verification_token="seeded-token", updated_by="test",
            ))

    def test_a_white_label_host_selects_its_tenant(self) -> None:
        with self.session_factory.begin() as db:
            admin = db.scalar(select(User).where(User.email == "admin@example.com"))
            other_root = db.scalar(select(Organization).where(Organization.tenant_id == UUID(self.ids["other"])))
            db.add(Membership(tenant_id=other_root.tenant_id, user_id=admin.id, organization_id=other_root.id, role="tenant_admin"))
        headers = self.login("admin@example.com", self.ids["acme"])
        self.activate(self.ids["acme"], "ai.example.com")
        host = {"Host": "ai.example.com"}
        bare = {key: value for key, value in headers.items() if key != "X-Tenant-ID"}
        # Two workspaces and no X-Tenant-ID: the platform host cannot tell which one, the white-label host can.
        self.assertEqual(self.client.get(PATH, headers=bare).status_code, 400)
        self.assertEqual(self.client.get(PATH, headers={**bare, **host}).status_code, 200)
        self.assertEqual(self.client.get(PATH, headers={**headers, **host}).status_code, 200)
        # A client cannot steer a request that arrived on the white-label host to another tenant.
        steered = self.client.get(PATH, headers={**headers, **host, "X-Tenant-ID": self.ids["other"]})
        self.assertEqual(steered.status_code, 403, steered.text)
        workbench = "/api/v1/workbench/policy"
        self.assertEqual(self.client.get(workbench, headers={**bare, **host}).status_code, 200)
        inaccessible = self.client.get(workbench, headers={**headers, **host, "X-Tenant-ID": self.ids["other"]})
        unknown = self.client.get(workbench, headers={**headers, **host, "X-Tenant-ID": str(uuid4())})
        self.assertEqual((inaccessible.status_code, inaccessible.json()), (404, unknown.json()))
        self.assertEqual(unknown.status_code, 404)
        # A pending binding resolves nothing.
        with self.session_factory.begin() as db:
            row = db.scalar(select(TenantCustomDomain))
            row.status = "pending"
        self.assertEqual(self.client.get(PATH, headers={**bare, **host}).status_code, 400)

    def test_a_white_label_origin_needs_an_active_binding(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        origin = "https://ai.example.com"
        self.assertEqual(self.put(headers, "ai.example.com", origin=origin).status_code, 403)
        bound = self.put(headers, "ai.example.com")
        self.assertEqual(bound.status_code, 200, bound.text)
        version = bound.json()["row_version"]
        self.assertEqual(self.put(headers, "ai.example.com", version, origin=origin).status_code, 403)  # still pending
        with self.session_factory.begin() as db:
            row = db.scalar(select(TenantCustomDomain))
            row.status = "active"
        allowed = self.put(headers, "ai.example.com", version, origin=origin)
        self.assertEqual(allowed.status_code, 200, allowed.text)
        version = allowed.json()["row_version"]
        self.assertEqual(self.put(headers, "ai.example.com", version, origin="https://evil.example.com").status_code, 403)
        self.assertEqual(self.put(headers, "ai.example.com", version, origin="http://ai.example.com").status_code, 403)

    def test_a_wrong_txt_value_does_not_verify(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        self.put(headers, "ai.example.com")
        with (
            patch.object(settings, "custom_domain_target", "console.example.com"),
            patch.object(api, "_resolve_addresses", return_value={"203.0.113.10"}),
            patch.object(api, "_resolve_txt", return_value={"another-tenants-token"}),
        ):
            response = self.client.post(f"{PATH}/verify", headers=headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["code"], "custom_domain.txt_missing")

    def test_reserved_hosts_cannot_be_bound(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        with patch.object(settings, "public_api_url", "https://api.example.org"):
            self.assertEqual(self.put(headers, "api.example.org").status_code, 422)
        self.assertEqual(self.put(headers, "localhost").status_code, 422)

    def test_changing_the_domain_issues_a_new_token(self) -> None:
        headers = self.login("admin@example.com", self.ids["acme"])
        first = self.put(headers, "ai.example.com").json()
        second = self.put(headers, "portal.example.com", first["row_version"]).json()
        self.assertNotEqual(first["verification_token"], second["verification_token"])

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
        from zhideck.models.plans import TenantSubscription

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
