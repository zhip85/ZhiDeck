"""Platform resets a tenant administrator's password (and email): the administrator can then sign in with the new values."""

import unittest
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from beework.db import get_db
from beework.main import app
from beework.models import Base, Membership, Organization, User
from beework.security import hash_password
from isolation import disable_external_integrations

PLATFORM_PASSWORD = "platform admin safe password"


class TenantAdminResetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(cls.engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)

        def override():
            with cls.session_factory() as db:
                yield db

        app.dependency_overrides[get_db] = override
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.pop(get_db, None)
        cls.engine.dispose()

    def setUp(self) -> None:
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        with self.session_factory.begin() as db:
            db.add(User(email="platform@example.com", display_name="Platform", password_hash=hash_password(PLATFORM_PASSWORD), is_platform_admin=True))

    def login(self, email: str, password: str):
        self.client.cookies.clear()
        return self.client.post("/api/v1/auth/login", json={"email": email, "password": password})

    def platform_headers(self) -> dict[str, str]:
        self.assertEqual(self.login("platform@example.com", PLATFORM_PASSWORD).status_code, 200)
        return {"X-CSRF-Token": self.client.cookies.get("beework_csrf")}

    def create_tenant(self, headers, password: str = "initial admin password 1") -> dict:
        slug = f"co-{uuid4().hex[:6]}"
        response = self.client.post("/api/v1/platform/tenants", headers=headers, json={
            "name": "Co", "slug": slug, "seat_limit": 5, "admin_name": "Alex", "admin_email": f"alex@{slug}.example", "admin_password": password})
        self.assertEqual(response.status_code, 201, response.text)
        return {**response.json(), "email": f"alex@{slug}.example"}

    def test_a_reset_password_signs_the_administrator_in(self) -> None:
        headers = self.platform_headers()
        tenant = self.create_tenant(headers)
        self.assertEqual(self.login(tenant["email"], "initial admin password 1").status_code, 200)
        headers = self.platform_headers()
        patched = self.client.patch(f"/api/v1/platform/tenants/{tenant['id']}", headers=headers, json={"admin_password": "a brand new password 2"})
        self.assertEqual(patched.status_code, 200, patched.text)
        self.assertEqual(self.login(tenant["email"], "a brand new password 2").status_code, 200)
        self.assertEqual(self.login(tenant["email"], "initial admin password 1").status_code, 401)  # the old one is gone

    def test_changing_the_email_and_password_together(self) -> None:
        headers = self.platform_headers()
        tenant = self.create_tenant(headers)
        patched = self.client.patch(f"/api/v1/platform/tenants/{tenant['id']}", headers=headers, json={"admin_email": "New.Admin@Example.com", "admin_password": "a brand new password 2"})
        self.assertEqual(patched.status_code, 200, patched.text)
        response = self.login("new.admin@example.com", "a brand new password 2")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.login("New.Admin@Example.com", "a brand new password 2").status_code, 200)  # sign-in lower-cases the address

    def test_an_edit_that_leaves_the_password_empty_keeps_it(self) -> None:
        headers = self.platform_headers()
        tenant = self.create_tenant(headers)
        patched = self.client.patch(f"/api/v1/platform/tenants/{tenant['id']}", headers=headers, json={"name": "Renamed", "admin_password": ""})
        self.assertIn(patched.status_code, (200, 422), patched.text)
        self.assertEqual(self.login(tenant["email"], "initial admin password 1").status_code, 200)

    # --- one account that administers several workspaces ------------------------------------------------------------

    def two_workspaces_sharing_an_admin(self, headers):
        first = self.create_tenant(headers)
        second = self.create_tenant(headers)
        with self.session_factory.begin() as db:
            shared = db.scalar(select(User).where(User.email == first["email"]))
            organization = db.scalar(select(Organization).where(Organization.tenant_id == UUID(second["id"])))
            db.add(Membership(user_id=shared.id, tenant_id=UUID(second["id"]), organization_id=organization.id, role="tenant_admin", status="active"))
        return first, second

    def test_the_tenant_list_says_when_the_admin_account_is_shared(self) -> None:
        headers = self.platform_headers()
        first, second = self.two_workspaces_sharing_an_admin(headers)
        listed = {t["id"]: t for t in self.client.get("/api/v1/platform/tenants").json()}
        self.assertEqual(listed[first["id"]]["admin_shared_with"], ["Co"])  # the other workspace's name
        self.assertEqual(listed[second["id"]]["admin_shared_with"], [])  # the second workspace has its own first administrator

    def test_editing_a_shared_admin_in_one_workspace_never_changes_the_others(self) -> None:
        headers = self.platform_headers()
        first, second = self.two_workspaces_sharing_an_admin(headers)
        for body in ({"admin_email": "other@example.com"}, {"admin_password": "a brand new password 2"}, {"admin_name": "Renamed"}):
            refused = self.client.patch(f"/api/v1/platform/tenants/{first['id']}", headers=headers, json=body)
            self.assertEqual(refused.status_code, 409, (body, refused.text))
            self.assertEqual(refused.json()["code"], "tenant.admin_shared")
            self.assertIn("独立的管理员账号", refused.json()["detail"])
        self.assertEqual(self.login(first["email"], "initial admin password 1").status_code, 200)  # nothing changed

    def test_a_new_email_and_password_give_the_workspace_its_own_admin_account(self) -> None:
        headers = self.platform_headers()
        first, second = self.two_workspaces_sharing_an_admin(headers)
        patched = self.client.patch(f"/api/v1/platform/tenants/{first['id']}", headers=headers, json={"admin_email": "own@example.com", "admin_password": "a brand new password 2", "admin_name": "Own Admin"})
        self.assertEqual(patched.status_code, 200, patched.text)
        self.assertEqual((patched.json()["admin_email"], patched.json()["admin_shared_with"]), ("own@example.com", []))
        own = self.login("own@example.com", "a brand new password 2")
        self.assertEqual(own.status_code, 200, own.text)
        self.assertEqual([m["name"] for m in own.json()["memberships"]], ["Co"])  # only its own workspace
        old = self.login(first["email"], "initial admin password 1")  # the shared account still works, for the other workspace
        self.assertEqual(old.status_code, 200, old.text)
        self.assertEqual(len(old.json()["memberships"]), 1)
        self.platform_headers()
        listed = {t["id"]: t for t in self.client.get("/api/v1/platform/tenants").json()}
        self.assertEqual((listed[first["id"]]["admin_email"], listed[second["id"]]["admin_email"]), ("own@example.com", second["email"]))

    def test_the_new_admin_email_must_not_be_taken(self) -> None:
        headers = self.platform_headers()
        first, second = self.two_workspaces_sharing_an_admin(headers)
        taken = self.client.patch(f"/api/v1/platform/tenants/{first['id']}", headers=headers, json={"admin_email": "platform@example.com", "admin_password": "a brand new password 2"})
        self.assertEqual(taken.status_code, 409, taken.text)


if __name__ == "__main__":
    unittest.main()
