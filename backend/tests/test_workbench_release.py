"""T-203/BC-01-E-MVP: Workbench release registry, minimum version and the version gate (AC-BC01E-1)."""

import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from beework import entitlements
from beework.db import get_db
from beework.main import app
from beework.models import AuditEvent, Base, Membership, Organization, Tenant, User
from beework.models.workbench_release import WorkbenchHandshake
from beework.security import hash_password
from beework.workbench_release import normalize_version, parse_version
from isolation import disable_external_integrations, stub_public_dns

PASSWORD = "correct horse battery"
BASE = "/api/v1/platform/workbench"
CHECK = "/api/v1/workbench/version-check"


class WorkbenchReleaseTests(unittest.TestCase):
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
        raw = self.engine.raw_connection()
        raw.cursor().execute("PRAGMA foreign_keys=OFF")
        raw.close()
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        self.client = TestClient(app)
        self.tenants = {}
        with self.session_factory.begin() as db:
            platform = User(email="platform@example.com", display_name="Platform", password_hash=hash_password(PASSWORD), is_platform_admin=True)
            db.add(platform)
            for slug in ("acme", "globex"):
                tenant = Tenant(name=slug.title(), slug=slug, plan="standard", seat_limit=3)
                admin = User(email=f"{slug}@example.com", display_name=slug, password_hash=hash_password(PASSWORD))
                db.add_all([tenant, admin])
                db.flush()
                org = Organization(tenant_id=tenant.id, name=tenant.name)
                db.add(org)
                db.flush()
                db.add(Membership(tenant_id=tenant.id, user_id=admin.id, organization_id=org.id, role="tenant_admin"))
                entitlements.create_subscription(db, tenant, seats=3)
                self.tenants[slug] = tenant.id

    def login(self, email: str, tenant: str = "acme") -> dict[str, str]:
        response = self.client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        return {"X-CSRF-Token": self.client.cookies.get("beework_csrf"), "X-Tenant-ID": str(self.tenants[tenant])}

    def register(self, headers, version, **extra):
        body = {"version": version, "download_url": f"https://downloads.example.com/workbench-{version}.dmg", **extra}
        return self.client.post(f"{BASE}/releases", json=body, headers=headers)

    def set_min(self, headers, version, row_version):
        return self.client.put(f"{BASE}/min-version", json={"min_version": version, "row_version": row_version}, headers=headers)

    def audits(self, action):
        with self.session_factory() as db:
            return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.created_at)))

    # -- version helpers ---------------------------------------------------------------------------------

    def test_versions_compare_numerically_and_reject_other_formats(self):
        self.assertLess(parse_version("1.9.0"), parse_version("1.10.0"))
        self.assertEqual(normalize_version(" 2.0.1 "), "2.0.1")
        for bad in ("1.2", "v1.2.0", "1.2.0-beta", "01.2.0", "1.2.x", ""):
            with self.assertRaises(ValueError, msg=bad):
                normalize_version(bad)

    # -- release registry ----------------------------------------------------------------------------------

    def test_register_release_success_audit_duplicate_and_validation(self):
        headers = self.login("platform@example.com")
        created = self.register(headers, "1.0.0", sha256="a" * 64, notes=" 首包 ")
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual((created.json()["version"], created.json()["notes"]), ("1.0.0", "首包"))
        audit = self.audits("workbench_release.registered")
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0].details, {"version": "1.0.0"})
        self.assertIsNone(audit[0].tenant_id)
        self.assertEqual(self.register(headers, "1.0.0").status_code, 409)
        self.assertEqual(len(self.audits("workbench_release.registered")), 1)
        for bad in (
            {"version": "1.0", "download_url": "https://d.example.com/a"},
            {"version": "1.1.0", "download_url": "http://d.example.com/a"},
            {"version": "1.1.0", "download_url": "https://localhost/a"},
            {"version": "1.1.0", "download_url": "https://d.example.com/a", "sha256": "xyz"},
        ):
            self.assertEqual(self.client.post(f"{BASE}/releases", json=bad, headers=headers).status_code, 422, bad)
        listed = self.client.get(f"{BASE}/releases", headers=headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual([item["version"] for item in listed.json()["items"]], ["1.0.0"])
        self.assertEqual(listed.json()["total"], 1)

    def test_registry_and_policy_are_platform_only(self):
        platform = self.login("platform@example.com")
        self.assertEqual(self.register(platform, "1.0.0").status_code, 201)
        self.client.cookies.clear()
        body = {"version": "1.1.0", "download_url": "https://d.example.com/a"}
        self.assertEqual(self.client.get(f"{BASE}/releases").status_code, 401)
        self.assertEqual(self.client.post(f"{BASE}/releases", json=body).status_code, 401)
        tenant_admin = self.login("acme@example.com")
        self.assertEqual(self.client.get(f"{BASE}/releases", headers=tenant_admin).status_code, 403)
        self.assertEqual(self.register(tenant_admin, "1.1.0").status_code, 403)
        self.assertEqual(self.client.get(f"{BASE}/min-version", headers=tenant_admin).status_code, 403)
        self.assertEqual(self.set_min(tenant_admin, "1.0.0", 0).status_code, 403)
        self.assertEqual(self.client.get(f"{BASE}/handshakes", headers=tenant_admin).status_code, 403)
        self.assertEqual(self.audits("workbench_min_version.updated"), [])
        # A platform admin still needs the CSRF header on writes.
        self.login("platform@example.com")
        self.assertEqual(self.client.post(f"{BASE}/releases", json=body).status_code, 403)

    # -- minimum version ---------------------------------------------------------------------------------

    def test_min_version_requires_registered_release_and_audits_old_and_new(self):
        headers = self.login("platform@example.com")
        empty = self.client.get(f"{BASE}/min-version", headers=headers).json()
        self.assertEqual((empty["min_version"], empty["row_version"], empty["latest_version"]), (None, 0, None))
        self.assertEqual(self.set_min(headers, "1.0.0", 0).status_code, 422)  # not registered
        self.assertEqual(self.client.put(f"{BASE}/min-version", json={"min_version": "x", "row_version": 0}, headers=headers).status_code, 422)
        self.register(headers, "1.0.0")
        self.register(headers, "1.2.0")
        first = self.set_min(headers, "1.0.0", 0)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual((first.json()["min_version"], first.json()["row_version"], first.json()["latest_version"]), ("1.0.0", 1, "1.2.0"))
        second = self.set_min(headers, "1.2.0", 1)
        self.assertEqual((second.json()["min_version"], second.json()["row_version"]), ("1.2.0", 2))
        self.assertEqual(self.set_min(headers, "1.0.0", 1).status_code, 409)  # stale row_version
        self.assertEqual(self.set_min(headers, "1.2.0", 0).status_code, 409)  # stale create
        audits = self.audits("workbench_min_version.updated")
        self.assertEqual([a.details for a in audits], [
            {"old_min_version": "", "new_min_version": "1.0.0"},
            {"old_min_version": "1.0.0", "new_min_version": "1.2.0"},
        ])

    # -- AC-BC01E-1 ----------------------------------------------------------------------------------------

    def test_version_gate_blocks_below_minimum_and_allows_equal_with_two_handshake_records(self):
        platform = self.login("platform@example.com")
        for version in ("1.1.0", "1.2.0", "1.10.0"):
            self.assertEqual(self.register(platform, version).status_code, 201)
        self.assertEqual(self.set_min(platform, "1.2.0", 0).status_code, 200)
        headers = self.login("acme@example.com")

        low = self.client.post(CHECK, json={"client_version": "1.1.0", "device_ref": "dev-1"}, headers=headers)
        self.assertEqual(low.status_code, 200, low.text)
        self.assertEqual(low.json()["decision"], "upgrade_required")
        self.assertEqual(low.json()["min_version"], "1.2.0")
        self.assertEqual(low.json()["latest_version"], "1.10.0")
        self.assertEqual(low.json()["upgrade_url"], "https://downloads.example.com/workbench-1.10.0.dmg")

        equal = self.client.post(CHECK, json={"client_version": "1.2.0", "device_ref": "dev-1"}, headers=headers)
        self.assertEqual(equal.json()["decision"], "allow")
        self.assertIsNone(equal.json()["upgrade_url"])
        above = self.client.post(CHECK, json={"client_version": "1.10.0"}, headers=headers)
        self.assertEqual(above.json()["decision"], "allow")

        platform = self.login("platform@example.com")
        records = self.client.get(f"{BASE}/handshakes", headers=platform).json()
        self.assertEqual(records["total"], 3)
        self.assertEqual([(r["client_version"], r["decision"]) for r in reversed(records["items"])], [
            ("1.1.0", "upgrade_required"), ("1.2.0", "allow"), ("1.10.0", "allow"),
        ])
        self.assertTrue(all(r["min_version"] == "1.2.0" for r in records["items"]))
        self.assertEqual(records["items"][-1]["device_ref"], "dev-1")
        blocked = self.client.get(f"{BASE}/handshakes?decision=upgrade_required", headers=platform).json()
        self.assertEqual(blocked["total"], 1)

    def test_raising_the_minimum_blocks_a_version_that_was_allowed(self):
        platform = self.login("platform@example.com")
        self.register(platform, "1.0.0")
        self.register(platform, "1.1.0")
        self.set_min(platform, "1.0.0", 0)
        headers = self.login("acme@example.com")
        self.assertEqual(self.client.post(CHECK, json={"client_version": "1.0.0"}, headers=headers).json()["decision"], "allow")
        platform = self.login("platform@example.com")
        self.assertEqual(self.set_min(platform, "1.1.0", 1).status_code, 200)
        headers = self.login("acme@example.com")
        self.assertEqual(self.client.post(CHECK, json={"client_version": "1.0.0"}, headers=headers).json()["decision"], "upgrade_required")

    def test_no_minimum_configured_allows_every_valid_version(self):
        headers = self.login("acme@example.com")
        result = self.client.post(CHECK, json={"client_version": "0.0.1"}, headers=headers)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual((result.json()["decision"], result.json()["min_version"], result.json()["latest_version"]), ("allow", None, None))

    def test_version_check_validation_auth_and_tenant_isolation(self):
        self.assertEqual(self.client.post(CHECK, json={"client_version": "1.0.0"}).status_code, 401)
        headers = self.login("acme@example.com")
        for bad in ({"client_version": "latest"}, {"client_version": "1.0"}, {"client_version": ""}, {}):
            self.assertEqual(self.client.post(CHECK, json=bad, headers=headers).status_code, 422, bad)
        self.assertEqual(self.client.post(CHECK, json={"client_version": "1.0.0"}, headers={"X-Tenant-ID": headers["X-Tenant-ID"]}).status_code, 403)  # no CSRF
        # A member of acme cannot check in on behalf of globex.
        foreign = {**headers, "X-Tenant-ID": str(self.tenants["globex"])}
        self.assertIn(self.client.post(CHECK, json={"client_version": "1.0.0"}, headers=foreign).status_code, (403, 404))
        with self.session_factory() as db:
            self.assertEqual(list(db.scalars(select(WorkbenchHandshake))), [])  # rejected calls store nothing
        self.assertEqual(self.client.post(CHECK, json={"client_version": "1.0.0"}, headers=headers).status_code, 200)
        with self.session_factory() as db:
            rows = list(db.scalars(select(WorkbenchHandshake)))
            self.assertEqual([r.tenant_id for r in rows], [self.tenants["acme"]])
        platform = self.login("platform@example.com")
        only_globex = self.client.get(f"{BASE}/handshakes?tenant_id={self.tenants['globex']}", headers=platform).json()
        self.assertEqual(only_globex["total"], 0)
        only_acme = self.client.get(f"{BASE}/handshakes?tenant_id={self.tenants['acme']}", headers=platform).json()
        self.assertEqual(only_acme["total"], 1)


if __name__ == "__main__":
    unittest.main()
