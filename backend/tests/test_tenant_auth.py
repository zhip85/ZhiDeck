import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, event, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from isolation import disable_external_integrations, stub_public_dns
from zhideck.audit_maintenance import prune_expired_audit_events, verify_audit_chain
from zhideck.auth import ACCESS_COOKIE, CSRF_COOKIE, LEGACY_ACCESS_COOKIE, LEGACY_CSRF_COOKIE
from zhideck.config import Settings, settings
from zhideck.db import get_db
from zhideck.main import app
from zhideck.model_secrets import decrypt_secret
from zhideck.models import (
    AuditEvent,
    AuthSession,
    Base,
    MemberInvitation,
    Membership,
    Organization,
    PlatformModel,
    PlatformModelTenant,
    Tenant,
    TenantModelEnvironment,
    User,
)
from zhideck.models.app_registry import AppCredential, RegisteredApp
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation, Message
from zhideck.models.device_tasks import DeviceTask, WorkbenchDevice
from zhideck.models.glossary import IndustryGlossary, PlatformTerm
from zhideck.models.jobs import Job, RunEvent
from zhideck.models.knowledge import KnowledgeBase
from zhideck.models.mail import MailDelivery
from zhideck.models.platform_settings import PlatformSettings
from zhideck.models.runtime import Run
from zhideck.models.tenant_provisioning import TenantProvisioning
from zhideck.models.workbench_policy import PolicyCeiling
from zhideck.models.workbench_release import WorkbenchHandshake
from zhideck.security import hash_password


class TenantAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        stub_public_dns()
        cls.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(cls.engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        cls.session_factory = sessionmaker(
            bind=cls.engine,
            expire_on_commit=False,
        )

        def override_get_db():
            with cls.session_factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.clear()
        cls.engine.dispose()

    def setUp(self) -> None:
        connection = self.engine.raw_connection()
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=OFF")
        connection.commit()
        cursor.close()
        connection.close()
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        connection = self.engine.raw_connection()
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        connection.commit()
        cursor.close()
        connection.close()
        self.client = TestClient(app)
        with self.session_factory.begin() as db:
            tenant = Tenant(name="Acme", slug="acme")
            other_tenant = Tenant(name="Other", slug="other")
            admin = User(
                email="admin@example.com",
                display_name="Admin",
                password_hash=hash_password("correct horse battery"),
                is_platform_admin=False,
            )
            platform_admin = User(
                email="platform@example.com",
                display_name="Platform Admin",
                password_hash=hash_password("platform admin safe password"),
                is_platform_admin=True,
            )
            member = User(
                email="member@example.com",
                display_name="Member",
                password_hash=hash_password("another correct battery"),
            )
            db.add_all([tenant, other_tenant, admin, platform_admin, member])
            db.flush()
            organization = Organization(tenant_id=tenant.id, name=tenant.name)
            other_organization = Organization(
                tenant_id=other_tenant.id,
                name=other_tenant.name,
            )
            db.add_all([organization, other_organization])
            db.flush()
            db.add_all(
                [
                    Membership(
                        tenant_id=tenant.id,
                        user_id=admin.id,
                        organization_id=organization.id,
                        role="tenant_admin",
                    ),
                    Membership(
                        tenant_id=tenant.id,
                        user_id=member.id,
                        organization_id=organization.id,
                        role="viewer",
                    ),
                ]
            )
            self.tenant_id = str(tenant.id)
            self.other_tenant_id = str(other_tenant.id)
            self.organization_id = str(organization.id)
            self.other_organization_id = str(other_organization.id)
            self.admin_id = str(admin.id)
            self.member_id = str(member.id)

    def login(
        self,
        email: str = "admin@example.com",
        password: str = "correct horse battery",
    ) -> None:
        response = self.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def test_login_sets_http_only_session_and_returns_tenants(self) -> None:
        response = self.client.post(
            "/api/v1/auth/login",
            json={
                "email": "admin@example.com",
                "password": "correct horse battery",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("httponly", response.headers["set-cookie"].lower())
        self.assertEqual(response.json()["memberships"][0]["slug"], "acme")
        self.assertIn(ACCESS_COOKIE, self.client.cookies)

    def legacy_login(self) -> tuple[str, str]:
        self.login()
        session = self.client.cookies[ACCESS_COOKIE]
        csrf = self.client.cookies[CSRF_COOKIE]
        self.client.cookies.clear()
        self.client.cookies.set(LEGACY_ACCESS_COOKIE, session, domain="testserver.local")
        self.client.cookies.set(LEGACY_CSRF_COOKIE, csrf, domain="testserver.local")
        return session, csrf

    def test_legacy_cookie_pair_migrates_without_new_session_or_extended_lifetime(self) -> None:
        session, csrf = self.legacy_login()
        with self.session_factory() as db:
            auth_session = db.scalar(select(AuthSession))
            auth_session.expires_at = datetime.now(UTC) + timedelta(minutes=3)
            db.commit()

        with mock.patch.object(settings, "auth_cookie_secure", True):
            response = self.client.get("/api/v1/auth/me")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        headers = response.headers.get_list("set-cookie")
        access_header = next(header for header in headers if header.startswith(f"{ACCESS_COOKIE}="))
        csrf_header = next(header for header in headers if header.startswith(f"{CSRF_COOKIE}="))
        self.assertIn(f"{ACCESS_COOKIE}={session}", access_header)
        self.assertIn(f"{CSRF_COOKIE}={csrf}", csrf_header)
        for header in (access_header, csrf_header):
            self.assertIn("Path=/", header)
            self.assertIn("SameSite=strict", header)
            self.assertIn("Secure", header)
            self.assertLessEqual(int(header.split("Max-Age=")[1].split(";")[0]), 180)
        self.assertIn("HttpOnly", access_header)
        self.assertNotIn("HttpOnly", csrf_header)
        self.assertNotIn(LEGACY_ACCESS_COOKIE, self.client.cookies)
        self.assertNotIn(LEGACY_CSRF_COOKIE, self.client.cookies)
        with self.session_factory() as db:
            self.assertEqual(len(db.scalars(select(AuthSession)).all()), 1)

    def test_legacy_cookie_pair_can_write_before_migration(self) -> None:
        session, csrf = self.legacy_login()
        path = "/api/v1/auth/me/preferences"
        denied = self.client.patch(path, json={"locale": "en"}, headers={"X-CSRF-Token": "wrong"})
        self.assertEqual(denied.status_code, 403)
        self.assertNotIn("set-cookie", denied.headers)

        saved = self.client.patch(path, json={"locale": "en"}, headers={"X-CSRF-Token": csrf})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.client.cookies[ACCESS_COOKIE], session)
        self.assertEqual(self.client.cookies[CSRF_COOKIE], csrf)
        self.assertEqual(self.client.get("/api/v1/auth/me").json()["locale"], "en")

    def test_new_cookie_pair_prevents_fallback_to_old_session_or_csrf(self) -> None:
        self.legacy_login()
        self.client.cookies.set(ACCESS_COOKIE, "invalid-new-session", domain="testserver.local")
        response = self.client.get("/api/v1/auth/me")
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("set-cookie", response.headers)

        self.login()
        self.client.cookies.set(LEGACY_CSRF_COOKIE, "old-csrf", domain="testserver.local")
        response = self.client.patch(
            "/api/v1/auth/me/preferences", json={"locale": "en"}, headers={"X-CSRF-Token": "old-csrf"}
        )
        self.assertEqual(response.status_code, 403)

    def test_legacy_logout_revokes_session_and_clears_both_cookie_pairs(self) -> None:
        session, csrf = self.legacy_login()
        response = self.client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
        self.assertEqual(response.status_code, 204, response.text)
        headers = response.headers.get_list("set-cookie")
        for name in (ACCESS_COOKIE, CSRF_COOKIE, LEGACY_ACCESS_COOKIE, LEGACY_CSRF_COOKIE):
            self.assertTrue(any(header.startswith(f"{name}=") and "Max-Age=0" in header for header in headers))
            self.assertNotIn(name, self.client.cookies)
        self.client.cookies.set(LEGACY_ACCESS_COOKIE, session, domain="testserver.local")
        self.client.cookies.set(LEGACY_CSRF_COOKIE, csrf, domain="testserver.local")
        response = self.client.get("/api/v1/auth/me")
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("set-cookie", response.headers)

    def test_locale_preference_is_saved_audited_and_validated(self) -> None:
        anonymous = self.client.patch("/api/v1/auth/me/preferences", json={"locale": "en"})
        self.assertEqual(anonymous.status_code, 403)
        self.login()
        self.assertIsNone(self.client.get("/api/v1/auth/me").json()["locale"])
        csrf = {"X-CSRF-Token": self.client.cookies.get("zhideck_csrf")}

        missing_csrf = self.client.patch("/api/v1/auth/me/preferences", json={"locale": "en"})
        self.assertEqual(missing_csrf.status_code, 403)
        invalid = self.client.patch(
            "/api/v1/auth/me/preferences", json={"locale": "fr"}, headers=csrf
        )
        self.assertEqual(invalid.status_code, 422)

        saved = self.client.patch(
            "/api/v1/auth/me/preferences", json={"locale": "en"}, headers=csrf
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["locale"], "en")
        self.assertEqual(self.client.get("/api/v1/auth/me").json()["locale"], "en")
        with self.session_factory() as db:
            events = db.scalars(
                select(AuditEvent).where(AuditEvent.action == "auth.preferences_updated")
            ).all()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].details, {"locale": "en"})

    def test_sidebar_preference_is_per_user_and_preserves_locale(self) -> None:
        self.login()
        csrf = {"X-CSRF-Token": self.client.cookies.get("zhideck_csrf")}
        self.assertFalse(self.client.get("/api/v1/auth/me").json()["sidebar_collapsed"])
        for invalid in ({}, {"sidebar_collapsed": None}, {"sidebar_collapsed": "true"}):
            response = self.client.patch("/api/v1/auth/me/preferences", json=invalid, headers=csrf)
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(
            self.client.patch("/api/v1/auth/me/preferences", json={"sidebar_collapsed": True}).status_code,
            403,
        )
        locale = self.client.patch("/api/v1/auth/me/preferences", json={"locale": "en"}, headers=csrf)
        self.assertEqual(locale.status_code, 200, locale.text)
        saved = self.client.patch("/api/v1/auth/me/preferences", json={"sidebar_collapsed": True}, headers=csrf)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["sidebar_collapsed"])
        self.assertEqual(saved.json()["locale"], "en")
        self.assertTrue(self.client.get("/api/v1/auth/me").json()["sidebar_collapsed"])
        with self.session_factory() as db:
            events = db.scalars(
                select(AuditEvent).where(AuditEvent.action == "auth.preferences_updated")
            ).all()
            self.assertTrue(any(event_.details == {"sidebar_collapsed": "true"} for event_ in events))
        self.login("member@example.com", "another correct battery")
        self.assertFalse(self.client.get("/api/v1/auth/me").json()["sidebar_collapsed"])
        self.login()
        self.assertTrue(self.client.get("/api/v1/auth/me").json()["sidebar_collapsed"])

    def test_configured_help_center_is_returned_to_signed_in_users(self) -> None:
        with mock.patch.object(settings, "help_center_url", "https://help.example.com/guide"):
            self.login()
            self.assertEqual(
                self.client.get("/api/v1/auth/me").json()["help_center_url"],
                "https://help.example.com/guide",
            )
        for invalid in ("javascript:alert(1)", "https://user:password@example.com/"):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                Settings(_env_file=None, help_center_url=invalid)

    def test_runtime_demo_requires_login(self) -> None:
        denied = self.client.post("/api/v1/runtime/demo", json={"message": "hello"})
        self.assertEqual(denied.status_code, 401)

        self.login()
        allowed = self.client.post(
            "/api/v1/runtime/demo",
            json={"message": "hello"},
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(allowed.json()["result"], "LangGraph is ready: hello")

    def test_run_event_stream_is_tenant_scoped(self) -> None:
        own_run, foreign_run = uuid4(), uuid4()
        with self.session_factory.begin() as db:
            for run_id, tenant_id, organization_id in (
                (own_run, self.tenant_id, self.organization_id),
                (foreign_run, self.other_tenant_id, self.other_organization_id),
            ):
                assistant = Assistant(
                    tenant_id=UUID(tenant_id), organization_id=UUID(organization_id), name="Runner"
                )
                db.add(assistant)
                db.flush()
                db.add(Run(id=run_id, tenant_id=UUID(tenant_id), assistant_id=assistant.id))
                for seq, kind in enumerate(("queued", "token", "done"), start=1):
                    db.add(
                        RunEvent(
                            run_id=run_id,
                            tenant_id=UUID(tenant_id),
                            seq=seq,
                            type=kind,
                            data={"seq": seq},
                        )
                    )
        headers = {"X-Tenant-ID": self.tenant_id}
        anonymous = self.client.get(f"/api/v1/runs/{own_run}/events", headers=headers)
        self.assertEqual(anonymous.status_code, 401)

        self.login()
        streamed = self.client.get(f"/api/v1/runs/{own_run}/events", headers=headers)
        self.assertEqual(streamed.status_code, 200, streamed.text)
        self.assertEqual(streamed.headers["content-type"].split(";")[0], "text/event-stream")
        self.assertEqual(
            [line for line in streamed.text.splitlines() if line.startswith("event:")],
            ["event: queued", "event: token", "event: done"],
        )
        resumed = self.client.get(f"/api/v1/runs/{own_run}/events?after_seq=2", headers=headers)
        self.assertEqual([line for line in resumed.text.splitlines() if line.startswith("id:")], ["id: 3"])

        # Another tenant's run, and a run that does not exist, look identical: 404.
        foreign = self.client.get(f"/api/v1/runs/{foreign_run}/events", headers=headers)
        self.assertEqual(foreign.status_code, 404)
        self.assertEqual(foreign.json()["code"], "not_found")
        unknown = self.client.get(f"/api/v1/runs/{uuid4()}/events", headers=headers)
        self.assertEqual(unknown.status_code, 404)

    def test_bc01c_platform_reads_never_return_seeded_tenant_content(self) -> None:
        marker = f"private-{uuid4().hex}"
        tenant_id, organization_id, admin_id = map(UUID, (self.tenant_id, self.organization_id, self.admin_id))
        with self.session_factory.begin() as db:
            db.add(PlatformSettings(id=1, sidebar_cards={}))  # Normally seeded by Alembic.
            assistant = Assistant(tenant_id=tenant_id, organization_id=organization_id, name="Private agent",
                                  draft_config={"system_prompt": marker})
            device = WorkbenchDevice(tenant_id=tenant_id, user_id=admin_id, name=marker)
            registered = RegisteredApp(app_key="bc01c-scan", name="BC-01-C scan")
            glossary = IndustryGlossary(name="BC-01-C scan", industry_code="test")
            provisioning = TenantProvisioning(tenant_id=tenant_id, requested_by=admin_id, config={"private": marker})
            knowledge = KnowledgeBase(tenant_id=tenant_id, organization_id=organization_id, name=marker, description=marker)
            db.add_all([assistant, device, registered, glossary, provisioning, knowledge])
            db.flush()
            conversation = Conversation(tenant_id=tenant_id, assistant_id=assistant.id, title=marker)
            run = Run(tenant_id=tenant_id, assistant_id=assistant.id, input={"prompt": marker})
            task = DeviceTask(tenant_id=tenant_id, device_id=device.id, user_id=admin_id, source="portal",
                              device_seq=1, status="queued", state_machine_version="1", kind="file.read",
                              params={"path": marker}, confirm_level="L0", action_digest="a" * 64,
                              request_digest="b" * 64, idempotency_key=marker, expires_at=datetime.now(UTC))
            job = Job(kind="runtime.execute", tenant_id=tenant_id, payload={"prompt": marker},
                      locked_by=marker, last_error=marker, idempotency_key=marker, status="dead", attempts=5)
            db.add_all([conversation, run, task, job])
            db.flush()
            db.add_all([
                Message(tenant_id=tenant_id, conversation_id=conversation.id, seq=1, role="user", content=marker),
                RunEvent(tenant_id=tenant_id, run_id=run.id, seq=1, type="token", data={"body": marker}),
                AuditEvent(tenant_id=tenant_id, action="job.private", description=marker, details={"body": marker}),
                MailDelivery(tenant_id=tenant_id, job_id=job.id, template="member_invitation", status="failed",
                             recipient_masked="a***@example.com", recipient_hash="0" * 64, error=marker),
                WorkbenchHandshake(tenant_id=tenant_id, user_id=admin_id, client_version="1.0.0", decision="allow", device_ref=marker),
                AppCredential(tenant_id=tenant_id, app_id=registered.id, channel_id="test",
                              key_hash="0" * 64, masked="app…test"),
                PlatformTerm(glossary_id=glossary.id, term="Example", term_key="example"),
                PolicyCeiling(scope=str(tenant_id), document={"allowed_actions": [], "allowed_directories": []}),
            ])
            path_values = {
                "tenant_id": self.tenant_id, "app_id": str(registered.id), "glossary_id": str(glossary.id),
                "provision_id": str(provisioning.id), "scope": self.tenant_id, "app_key": "toa",
            }
            tenant_paths = [
                f"/conversations/{conversation.id}", f"/device-tasks/{task.id}", "/audit/events",
                f"/runs/{run.id}/events", f"/assistants/{assistant.id}", f"/knowledge-bases/{knowledge.id}",
            ]
            job_id = str(job.id)

        self.login(email="platform@example.com", password="platform admin safe password")
        routes = [path for path, methods in app.openapi()["paths"].items()
                  if path.startswith("/api/v1/platform/") and "get" in methods]
        self.assertGreaterEqual(len(routes), 45)
        for path in routes:
            with self.subTest(path=path):
                response = self.client.get(path.format_map(path_values))
                self.assertEqual(response.status_code, 200, response.text)
                self.assertNotIn(marker, response.text)
        print(f"BC-01-C: {len(routes)} platform GET routes returned 200, 0 marker occurrences")

        jobs = self.client.get("/api/v1/platform/jobs").json()["items"]
        matching_job = next(item for item in jobs if item["id"] == job_id)
        self.assertEqual(matching_job["failure_code"], "attempts_exhausted")
        deliveries = self.client.get("/api/v1/platform/mail/deliveries").json()["items"]
        self.assertEqual(deliveries[0]["error"], "delivery_failed")
        for path in tenant_paths:
            with self.subTest(tenant_path=path):
                response = self.client.get(f"/api/v1{path}", headers={"X-Tenant-ID": self.tenant_id})
                self.assertEqual(response.status_code, 403, response.text)
                self.assertNotIn(marker, response.text)

        # Positive controls: the same seeded resources expose their content to the tenant that owns them.
        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers()).raise_for_status()
        self.login()
        for path in (f"/conversations/{conversation.id}", f"/device-tasks/{task.id}", "/audit/events"):
            with self.subTest(tenant_positive_control=path):
                response = self.client.get(f"/api/v1{path}", headers={"X-Tenant-ID": self.tenant_id})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn(marker, response.text)

    def test_bc01c_tenant_management_rejects_foreign_tenant_headers_on_reads_and_writes(self) -> None:
        self.login()
        own = {"X-Tenant-ID": self.tenant_id}
        paths = ("/roles", "/roles/catalog", "/organizations", "/members", "/audit/events", "/audit/events/export",
                 "/audit/integrity", "/devices/license", "/devices", "/workbench/policy", "/workbench/policy/changes")
        for path in paths:
            self.assertEqual(self.client.get(f"/api/v1{path}", headers=own).status_code, 200, path)
        missing = str(uuid4())
        operations = [("GET", path) for path in paths] + [
            ("POST", "/roles"), ("PUT", f"/roles/{missing}"), ("DELETE", f"/roles/{missing}"),
            ("POST", "/organizations"), ("PATCH", f"/organizations/{missing}"), ("DELETE", f"/organizations/{missing}"),
            ("PATCH", f"/members/{self.member_id}/role"), ("POST", "/devices"),
            ("POST", f"/devices/{missing}/revoke"), ("PUT", "/workbench/policy"),
            ("POST", f"/workbench/devices/{missing}/offline-grants/revoke"),
        ]
        for method, path in operations:
            with self.subTest(method=method, path=path):
                rejected = []
                for tenant_id in (self.other_tenant_id, missing):
                    response = self.client.request(method, f"/api/v1{path}", json={} if method != "GET" else None,
                                                   headers=self.csrf_headers() | {"X-Tenant-ID": tenant_id})
                    self.assertEqual(response.status_code, 404, response.text)
                    rejected.append(response.json())
                self.assertEqual(*rejected)

    def test_bc01c_audit_projection_filters_and_exports_only_metadata(self) -> None:
        marker = f"private-{uuid4().hex}"
        tenant_id = UUID(self.tenant_id)
        with self.session_factory.begin() as db:
            db.add_all([
                AuditEvent(action="job.retried", description=marker, details={"body": marker}, source_ip=marker),
                AuditEvent(tenant_id=tenant_id, action="job.private", description=marker, details={"body": marker}),
            ])
        self.login(email="platform@example.com", password="platform admin safe password")
        keys = {"id", "action", "category", "result", "created_at", "actor_user_id"}
        list_path = "/api/v1/platform/audit/events"
        result = self.client.get(list_path, params={"search": "job.retried"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["total"], 1)
        self.assertEqual(result.json()["events"][0].keys(), keys)
        self.assertEqual(self.client.get(list_path, params={"search": marker}).json()["total"], 0)
        csv_response = self.client.get(f"{list_path}/export", params={"search": "job.retried"})
        self.assertEqual(csv_response.status_code, 200, csv_response.text)
        self.assertIn("job.retried", csv_response.text)
        history = self.client.get(f"/api/v1/platform/tenants/{tenant_id}/operation-history")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual([item["action"] for item in history.json()["items"]], ["job.private"])
        self.assertEqual(history.json()["items"][0].keys(), keys)
        for response in (result, csv_response, history):
            self.assertNotIn(marker, response.text)

    def test_platform_jobs_are_platform_only_and_retry_is_audited(self) -> None:
        with self.session_factory.begin() as db:
            job = Job(kind="noop.echo", payload={}, status="dead", attempts=5)
            db.add(job)
            db.flush()
            job_id = str(job.id)

        self.login()
        denied = self.client.get("/api/v1/platform/jobs")
        self.assertEqual(denied.status_code, 403, denied.text)

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(email="platform@example.com", password="platform admin safe password")
        listed = self.client.get("/api/v1/platform/jobs")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["total"], 1)
        self.assertEqual(self.client.get("/api/v1/platform/jobs?status=queued,dead").json()["total"], 1)  # several statuses at once
        self.assertEqual(self.client.get("/api/v1/platform/jobs?status=queued,running").json()["total"], 0)
        retried = self.client.post(
            f"/api/v1/platform/jobs/{job_id}/retry", headers=self.csrf_headers()
        )
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["status"], "queued")
        with self.session_factory() as db:
            self.assertEqual(db.get(Job, UUID(job_id)).status, "queued")
            self.assertEqual(
                db.scalar(select(AuditEvent.action).where(AuditEvent.action == "job.retried")),
                "job.retried",
            )

    def test_audit_list_filters_and_export_permissions(self) -> None:
        self.login()
        created = self.client.post(
            "/api/v1/organizations",
            json={"name": "审计测试部门"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(created.status_code, 201, created.text)

        events = self.client.get(
            "/api/v1/audit/events",
            params={"category": "members_permissions", "search": "审计测试部门"},
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(events.status_code, 200, events.text)
        payload = events.json()
        self.assertEqual(payload["total"], 1, payload)
        self.assertEqual(payload["events"][0]["category"], "members_permissions")
        self.assertEqual(payload["events"][0]["description"], "创建组织：审计测试部门")
        self.assertEqual(payload["events"][0]["actor_email"], "admin@example.com")
        self.assertIsNotNone(payload["events"][0]["source_ip"])
        integrity = self.client.get(
            "/api/v1/audit/integrity",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(integrity.status_code, 200, integrity.text)
        self.assertTrue(integrity.json()["is_valid"])

        export = self.client.get(
            "/api/v1/audit/events/export",
            params={"category": "members_permissions", "search": "审计测试部门"},
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(export.status_code, 200, export.text)
        self.assertIn("text/csv", export.headers["content-type"])
        self.assertIn("创建组织", export.content.decode("utf-8-sig"))

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(email="member@example.com", password="another correct battery")
        denied = self.client.get(
            "/api/v1/audit/events",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(denied.status_code, 403)

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        with self.session_factory.begin() as db:
            auditor = User(
                email="auditor@example.com",
                display_name="Auditor",
                password_hash=hash_password("auditor correct battery"),
            )
            db.add(auditor)
            db.flush()
            db.add(
                Membership(
                    tenant_id=UUID(self.tenant_id),
                    user_id=auditor.id,
                    organization_id=UUID(self.organization_id),
                    role="auditor",
                )
            )
        self.login(email="auditor@example.com", password="auditor correct battery")
        allowed = self.client.get(
            "/api/v1/audit/events",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        organizations = self.client.get(
            "/api/v1/organizations",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        wrong_tenant = self.client.get(
            "/api/v1/audit/events",
            headers={"X-Tenant-ID": self.other_tenant_id},
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(organizations.status_code, 403)
        self.assertEqual(wrong_tenant.status_code, 404)

    def test_audit_events_cannot_be_updated_or_deleted_through_orm(self) -> None:
        with self.session_factory() as db:
            entry = AuditEvent(
                tenant_id=UUID(self.tenant_id),
                actor_user_id=UUID(self.admin_id),
                action="organization.created",
                details={"name": "部门"},
            )
            db.add(entry)
            db.commit()
            entry.description = "被篡改"
            with self.assertRaisesRegex(ValueError, "append-only"):
                db.commit()
            db.rollback()
            db.delete(entry)
            with self.assertRaisesRegex(ValueError, "append-only"):
                db.commit()

    def test_audit_chain_detects_tampering_and_retention_keeps_checkpoint(self) -> None:
        chain_scope = f"tenant:{self.tenant_id}"
        now = datetime.now(UTC)
        with self.session_factory() as db:
            db.add_all(
                [
                    AuditEvent(
                        tenant_id=UUID(self.tenant_id),
                        actor_user_id=UUID(self.admin_id),
                        action="organization.created",
                        details={"name": "過期 1"},
                        created_at=now - timedelta(days=400),
                    ),
                    AuditEvent(
                        tenant_id=UUID(self.tenant_id),
                        actor_user_id=UUID(self.admin_id),
                        action="organization.created",
                        details={"name": "過期 2"},
                        created_at=now - timedelta(days=390),
                    ),
                ]
            )
            db.commit()
            db.add(
                AuditEvent(
                    tenant_id=UUID(self.tenant_id),
                    actor_user_id=UUID(self.admin_id),
                    action="organization.created",
                    details={"name": "近期"},
                    created_at=now - timedelta(days=2),
                )
            )
            db.commit()
            self.assertTrue(verify_audit_chain(db, chain_scope)["is_valid"])
            pruned = prune_expired_audit_events(db, now=now)
            self.assertEqual(pruned, 2)
            valid = verify_audit_chain(db, chain_scope)
            self.assertTrue(valid["is_valid"], valid)
            self.assertEqual(valid["checked_events"], 1)
            self.assertEqual(valid["through_sequence"], 3)
            db.execute(
                update(AuditEvent)
                .where(AuditEvent.chain_scope == chain_scope)
                .values(description="伪造变更")
            )
            db.commit()
            tampered = verify_audit_chain(db, chain_scope)
            self.assertFalse(tampered["is_valid"], tampered)

    def test_platform_audit_is_separate_and_platform_only(self) -> None:
        self.login(
            email="platform@example.com",
            password="platform admin safe password",
        )
        events = self.client.get("/api/v1/platform/audit/events")
        export = self.client.get("/api/v1/platform/audit/events/export")
        tenant_audit = self.client.get(
            "/api/v1/audit/events",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        integrity = self.client.get("/api/v1/platform/audit/integrity")
        self.assertEqual(events.status_code, 200, events.text)
        self.assertGreaterEqual(events.json()["total"], 1)
        self.assertEqual(events.json()["events"][0]["action"], "auth.login")
        self.assertEqual(export.status_code, 200, export.text)
        self.assertIn("text/csv", export.headers["content-type"])
        self.assertEqual(tenant_audit.status_code, 403)
        self.assertEqual(integrity.status_code, 200, integrity.text)
        self.assertEqual(integrity.json()["chain_scope"], "platform")

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login()
        denied = self.client.get("/api/v1/platform/audit/events")
        self.assertEqual(denied.status_code, 403)

    def test_platform_model_catalog_encrypts_credentials_and_is_platform_only(self) -> None:
        payload = {
            "display_name": "Qwen Test",
            "provider": "alibaba_qwen",
            "model_type": "chat",
            "availability": "allowlist",
            "input_price_per_million": "0.500000",
            "output_price_per_million": "1.000000",
            "input_points_per_thousand": "1.000000",
            "output_points_per_thousand": "2.000000",
            "status": "healthy",
            "provider_model_id": "qwen-test-model",
            "endpoint_url": "https://models.example.test/v1",
            "api_key": "test-provider-secret",
            "region": "ap_singapore",
            "context_window": 32768,
            "max_output_tokens": 4096,
            "default_temperature": "0.70",
            "rpm_limit": 120,
            "allowlist_tenant_ids": [self.tenant_id],
        }
        self.login()
        denied = self.client.get("/api/v1/platform/models")
        self.assertEqual(denied.status_code, 403)
        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())

        self.login(
            email="platform@example.com",
            password="platform admin safe password",
        )
        created = self.client.post(
            "/api/v1/platform/models",
            json=payload,
            headers=self.csrf_headers(),
        )
        self.assertEqual(created.status_code, 201, created.text)
        model_response = created.json()
        model_id = model_response["id"]
        self.assertTrue(model_response["credential_configured"])
        self.assertTrue(model_response["api_key_masked"].endswith("cret"))
        self.assertNotIn("api_key", model_response)
        self.assertNotIn("encrypted_api_key", model_response)
        self.assertEqual(model_response["allowlist_tenant_ids"], [self.tenant_id])
        # No gateway is configured in unit tests: the catalog still saves, flagged as unsynced.
        self.assertEqual(model_response["gateway_sync_status"], "not_configured")
        test_without_gateway = self.client.post(
            f"/api/v1/platform/models/{model_id}/test",
            json={"access_only": True},
            headers=self.csrf_headers(),
        )
        self.assertEqual(test_without_gateway.status_code, 409, test_without_gateway.text)
        with self.session_factory() as db:
            stored = db.get(PlatformModel, UUID(model_id))
            self.assertIsNotNone(stored)
            self.assertNotEqual(stored.encrypted_api_key, payload["api_key"])
            encrypted_key = stored.encrypted_api_key
            self.assertEqual(decrypt_secret(db, encrypted_key), payload["api_key"])

        updated_payload = {key: value for key, value in payload.items() if key != "api_key"}
        updated_payload["status"] = "disabled"
        updated = self.client.put(
            f"/api/v1/platform/models/{model_id}",
            json=updated_payload,
            headers=self.csrf_headers(),
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["status"], "disabled")
        with self.session_factory() as db:
            stored = db.get(PlatformModel, UUID(model_id))
            self.assertEqual(stored.encrypted_api_key, encrypted_key)
            self.assertEqual(decrypt_secret(db, stored.encrypted_api_key), payload["api_key"])
        self.assertEqual(
            self.client.get(
                "/api/v1/platform/models",
                params={"status": "disabled"},
            ).json()["models"][0]["id"],
            model_id,
        )
        invalid_endpoint = self.client.post(
            "/api/v1/platform/models",
            json={**payload, "display_name": "Unsafe Endpoint", "endpoint_url": "http://127.0.0.1"},
            headers=self.csrf_headers(),
        )
        self.assertEqual(invalid_endpoint.status_code, 422)

    def test_tenant_model_environment_filters_and_saves_defaults(self) -> None:
        def make_model(name: str, model_type: str, **overrides) -> PlatformModel:
            values = {
                "display_name": name,
                "provider": "private",
                "model_type": model_type,
                "availability": "all_plans",
                "input_price_per_million": "1",
                "output_price_per_million": "2",
                "input_points_per_thousand": "1",
                "output_points_per_thousand": "2",
                "status": "healthy",
                "provider_model_id": name.lower().replace(" ", "-"),
                "endpoint_url": "https://models.example.test/v1",
                "encrypted_api_key": "encrypted-provider-secret",
                "api_key_last_four": "cret",
                "region": "ap_singapore",
            }
            values.update(overrides)
            return PlatformModel(**values)

        with self.session_factory.begin() as db:
            chat = make_model("Available Chat", "chat")
            embedding = make_model("Available Embedding", "embedding")
            rerank = make_model("Available Rerank", "rerank")
            wrong_region = make_model("Wrong Region", "chat", region="eu_west")
            unavailable_plan = make_model(
                "Professional Only", "chat", availability="professional_plus"
            )
            canary = make_model("Canary Model", "chat", status="canary")
            db.add_all([chat, embedding, rerank, wrong_region, unavailable_plan, canary])
            db.flush()
            ids = {
                "chat": str(chat.id),
                "embedding": str(embedding.id),
                "rerank": str(rerank.id),
                "wrong_region": str(wrong_region.id),
                "unavailable_plan": str(unavailable_plan.id),
                "canary": str(canary.id),
            }

        self.login()
        headers = {"X-Tenant-ID": self.tenant_id}
        initial = self.client.get(
            "/api/v1/tenant/model-environments/production",
            headers=headers,
        )
        self.assertEqual(initial.status_code, 200, initial.text)
        initial_data = initial.json()
        self.assertEqual(initial_data["plan"], "standard")
        self.assertEqual(initial_data["region"], "ap_singapore")
        self.assertEqual(initial_data["version"], 0)
        available_ids = {model["id"] for model in initial_data["models"]}
        self.assertEqual(
            available_ids,
            {ids["chat"], ids["embedding"], ids["rerank"]},
        )
        self.assertNotIn("encrypted_api_key", initial.text)
        self.assertNotIn("endpoint_url", initial.text)

        saved = self.client.put(
            "/api/v1/tenant/model-environments/production",
            json={
                "expected_version": 0,
                "enabled_model_ids": [ids["chat"], ids["embedding"], ids["rerank"]],
                "default_model_ids": {
                    "chat": ids["chat"],
                    "embedding": ids["embedding"],
                    "rerank": ids["rerank"],
                },
            },
            headers=self.csrf_headers() | headers,
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["version"], 1)
        self.assertEqual(saved.json()["default_model_ids"]["chat"], ids["chat"])
        self.assertEqual(saved.json()["available_environments"], ["production"])

        standard_staging = self.client.get(
            "/api/v1/tenant/model-environments/staging",
            headers=headers,
        )
        self.assertEqual(standard_staging.status_code, 403, standard_staging.text)
        with self.session_factory.begin() as db:
            from zhideck.entitlements import change_subscription

            change_subscription(db, db.get(Tenant, UUID(self.tenant_id)), "enterprise")
        enterprise_staging = self.client.get(
            "/api/v1/tenant/model-environments/staging",
            headers=headers,
        )
        self.assertEqual(enterprise_staging.status_code, 200, enterprise_staging.text)
        self.assertEqual(
            enterprise_staging.json()["available_environments"],
            ["development", "staging", "production"],
        )

        stale_update = self.client.put(
            "/api/v1/tenant/model-environments/production",
            json={
                "expected_version": 0,
                "enabled_model_ids": [ids["chat"]],
                "default_model_ids": {
                    "chat": ids["chat"],
                    "embedding": None,
                    "rerank": None,
                },
            },
            headers=self.csrf_headers() | headers,
        )
        wrong_default_type = self.client.put(
            "/api/v1/tenant/model-environments/staging",
            json={
                "expected_version": 0,
                "enabled_model_ids": [ids["chat"], ids["embedding"]],
                "default_model_ids": {
                    "chat": ids["chat"],
                    "embedding": ids["chat"],
                    "rerank": None,
                },
            },
            headers=self.csrf_headers() | headers,
        )
        other_tenant_model = make_model(
            "Other Tenant Model", "chat", availability="allowlist"
        )
        with self.session_factory.begin() as db:
            db.add(other_tenant_model)
            db.flush()
            db.add(
                PlatformModelTenant(
                    model_id=other_tenant_model.id,
                    tenant_id=UUID(self.other_tenant_id),
                )
            )
            foreign_id = str(other_tenant_model.id)
        foreign_selection = self.client.put(
            "/api/v1/tenant/model-environments/staging",
            json={
                "expected_version": 0,
                "enabled_model_ids": [foreign_id],
                "default_model_ids": {
                    "chat": foreign_id,
                    "embedding": None,
                    "rerank": None,
                },
            },
            headers=self.csrf_headers() | headers,
        )
        self.assertEqual(stale_update.status_code, 409)
        self.assertEqual(wrong_default_type.status_code, 422)
        self.assertEqual(foreign_selection.status_code, 422)

        with self.session_factory.begin() as db:
            environment = db.scalar(
                select(TenantModelEnvironment).where(
                    TenantModelEnvironment.tenant_id == UUID(self.tenant_id),
                    TenantModelEnvironment.environment == "production",
                )
            )
            self.assertEqual(environment.version, 1)

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(email="member@example.com", password="another correct battery")
        denied = self.client.put(
            "/api/v1/tenant/model-environments/staging",
            json={
                "expected_version": 0,
                "enabled_model_ids": [],
                "default_model_ids": {
                    "chat": None,
                    "embedding": None,
                    "rerank": None,
                },
            },
            headers=self.csrf_headers() | headers,
        )
        self.assertEqual(denied.status_code, 403)

    def test_auditor_cannot_read_model_settings(self) -> None:
        # PRD 6.1: auditors see audit and governance settings, not models / BYOK.
        with self.session_factory.begin() as db:
            membership = db.scalar(
                select(Membership).where(Membership.user_id == UUID(self.member_id))
            )
            membership.role = "auditor"
        self.login(email="member@example.com", password="another correct battery")
        headers = {"X-Tenant-ID": self.tenant_id}
        me = self.client.get("/api/v1/auth/me").json()
        self.assertNotIn("models:view", me["memberships"][0]["permissions"])
        self.assertEqual(
            self.client.get("/api/v1/tenant/model-environments/production", headers=headers).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/v1/audit/events", headers=headers).status_code, 200)

    def test_invalid_password_is_rejected(self) -> None:
        response = self.client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "wrong password"},
        )

        self.assertEqual(response.status_code, 401)
        self.login()
        failed_logins = self.client.get(
            "/api/v1/audit/events",
            params={"category": "security", "result": "failure"},
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(failed_logins.status_code, 200, failed_logins.text)
        self.assertEqual(failed_logins.json()["total"], 1)
        self.assertEqual(failed_logins.json()["events"][0]["description"], "登录失败：admin@example.com")

    def test_member_list_is_scoped_and_role_protected(self) -> None:
        self.login(
            email="member@example.com",
            password="another correct battery",
        )
        denied = self.client.get(
            "/api/v1/members",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        wrong_tenant = self.client.get(
            "/api/v1/members",
            headers={"X-Tenant-ID": self.other_tenant_id},
        )
        platform_list = self.client.get("/api/v1/platform/tenants")
        platform_overview = self.client.get("/api/v1/platform/overview")
        platform_audit = self.client.get("/api/v1/platform/audit/events")
        platform_audit_export = self.client.get("/api/v1/platform/audit/events/export")

        self.assertEqual(denied.status_code, 403)
        self.assertEqual(wrong_tenant.status_code, 404)
        self.assertEqual(platform_list.status_code, 403)
        self.assertEqual(platform_overview.status_code, 403)
        self.assertEqual(platform_audit.status_code, 403)
        self.assertEqual(platform_audit_export.status_code, 403)
        organizations = self.client.get(
            "/api/v1/organizations",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(organizations.status_code, 403)

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login()
        allowed = self.client.get(
            "/api/v1/members",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(len(allowed.json()["members"]), 2)
        role_updated = self.client.patch(
            f"/api/v1/members/{self.member_id}/role",
            json={"role": "auditor"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        invalid_role = self.client.patch(
            f"/api/v1/members/{self.member_id}/role",
            json={"role": "approver"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(role_updated.status_code, 200, role_updated.text)
        self.assertEqual(role_updated.json()["role"], "auditor")
        self.assertEqual(role_updated.json()["organization_id"], self.organization_id)
        self.assertEqual(invalid_role.status_code, 422)

    def test_csrf_and_self_role_change_protection(self) -> None:
        self.login()
        denied = self.client.patch(
            f"/api/v1/members/{self.admin_id}/role",
            json={"role": "member"},
            headers={"X-Tenant-ID": self.tenant_id},
        )
        protected = self.client.patch(
            f"/api/v1/members/{self.admin_id}/role",
            json={"role": "viewer"},
            headers={
                **self.csrf_headers(),
                "X-Tenant-ID": self.tenant_id,
            },
        )

        self.assertEqual(denied.status_code, 403)
        self.assertEqual(protected.status_code, 409)
        self.assertEqual(protected.json()["detail"], "不能修改自己的角色")
        self.assertEqual(
            self.client.get("/api/v1/auth/me").status_code,
            200,
        )

    @mock.patch.object(settings, "tenant_lifecycle_review", True)  # the two-person review is optional (PLT-052)
    def test_tenant_creation_rejects_reserved_subdomains_before_writing(self) -> None:
        self.login(email="platform@example.com", password="platform admin safe password")
        for slug in ("www", "api", "admin", "app", "a" * 64):
            response = self.client.post(
                "/api/v1/platform/tenants",
                json={"name": "Reserved", "slug": slug, "seat_limit": 10,
                      "admin_email": "reserved@example.com", "admin_name": "Reserved Admin",
                      "admin_password": "a-long-safe-password"},
                headers=self.csrf_headers(),
            )
            self.assertEqual(response.status_code, 422, response.text)
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(Tenant.id).where(Tenant.name == "Reserved")))
            self.assertIsNone(db.scalar(select(User.id).where(User.email == "reserved@example.com")))

    @mock.patch.object(settings, "tenant_lifecycle_review", True)
    def test_platform_admin_can_create_tenant(self) -> None:
        self.login(
            email="platform@example.com",
            password="platform admin safe password",
        )
        rejected = self.client.post(
            "/api/v1/platform/tenants",
            json={
                "name": "Rejected",
                "slug": "rejected-tenant",
                "seat_limit": 8,
                "admin_email": "rejected-admin@example.com",
                "admin_name": "Rejected Admin",
                "admin_password": "a-long-safe-password",
            },
            headers={
                **self.csrf_headers(),
                "Origin": "https://attacker.invalid",
            },
        )
        response = self.client.post(
            "/api/v1/platform/tenants",
            json={
                "name": "New Customer",
                "slug": "new-customer",
                "seat_limit": 12,
                "admin_email": "new-admin@example.com",
                "admin_name": "New Admin",
                "admin_password": "a-long-safe-password",
            },
            headers=self.csrf_headers(),
        )

        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["admin_email"], "new-admin@example.com")
        self.assertEqual(response.json()["member_count"], 1)
        self.assertEqual(response.json()["seat_limit"], 12)
        tenants = self.client.get("/api/v1/platform/tenants")
        self.assertEqual(tenants.status_code, 200)
        self.assertEqual(
            {tenant["slug"] for tenant in tenants.json()},
            {"acme", "new-customer", "other"},
        )
        new_tenant = next(
            item for item in tenants.json() if item["slug"] == "new-customer"
        )
        self.assertEqual(new_tenant["admin_name"], "New Admin")
        self.assertEqual(new_tenant["member_count"], 1)
        self.assertEqual(new_tenant["seat_limit"], 12)
        overview = self.client.get("/api/v1/platform/overview")
        self.assertEqual(overview.status_code, 200)
        self.assertEqual(overview.json()["tenant_count"], 3)

        with self.session_factory.begin() as db:
            db.add(
                User(
                    email="reviewer@example.com",
                    display_name="Platform Reviewer",
                    password_hash=hash_password("platform reviewer safe password"),
                    is_platform_admin=True,
                )
            )
        lifecycle_url = f"/api/v1/platform/tenants/{new_tenant['id']}/lifecycle"
        missing_reason = self.client.post(
            lifecycle_url, json={"action": "suspend"}, headers=self.csrf_headers()
        )
        self.assertEqual(missing_reason.status_code, 422, missing_reason.text)
        requested = self.client.post(
            lifecycle_url,
            json={"action": "suspend", "reason": "合同到期"},
            headers=self.csrf_headers(),
        )
        self.assertEqual(requested.status_code, 202, requested.text)
        self.assertEqual(requested.json()["tenant"]["status"], "active")
        operation_id = requested.json()["operation"]["id"]
        self_review = self.client.post(
            f"/api/v1/platform/operations/{operation_id}/approve",
            json={},
            headers=self.csrf_headers(),
        )
        self.assertEqual(self_review.status_code, 403, self_review.text)
        invalid_action = self.client.post(
            lifecycle_url, json={"action": "record_payment"}, headers=self.csrf_headers()
        )
        self.assertEqual(invalid_action.status_code, 409, invalid_action.text)

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(email="reviewer@example.com", password="platform reviewer safe password")
        pending = self.client.get("/api/v1/platform/operations", params={"status": "pending"})
        self.assertEqual([item["id"] for item in pending.json()], [operation_id])
        approved = self.client.post(
            f"/api/v1/platform/operations/{operation_id}/approve",
            json={"comment": "已核实"},
            headers=self.csrf_headers(),
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "succeeded")
        tenants_after = {item["slug"]: item for item in self.client.get("/api/v1/platform/tenants").json()}
        self.assertEqual(tenants_after["new-customer"]["status"], "suspended")
        self.assertEqual(
            {item["action"] for item in tenants_after["new-customer"]["available_actions"]},
            {"restore", "schedule_deletion"},
        )

        # PER-004: a suspended tenant's administrator may sign in to view and export only.
        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(email="new-admin@example.com", password="a-long-safe-password")
        suspended_me = self.client.get("/api/v1/auth/me").json()
        self.assertEqual(suspended_me["memberships"][0]["access_mode"], "read_only")
        new_tenant_headers = {"X-Tenant-ID": new_tenant["id"]}
        self.assertEqual(
            self.client.get("/api/v1/audit/events", headers=new_tenant_headers).status_code,
            200,
        )
        blocked_write = self.client.post(
            "/api/v1/organizations",
            json={"name": "新部门"},
            headers=self.csrf_headers() | new_tenant_headers,
        )
        self.assertEqual(blocked_write.status_code, 403, blocked_write.text)

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(email="platform@example.com", password="platform admin safe password")
        reactivated = self.client.post(
            lifecycle_url, json={"action": "restore"}, headers=self.csrf_headers()
        )
        self.assertEqual(reactivated.status_code, 200, reactivated.text)
        self.assertEqual(reactivated.json()["tenant"]["status"], "active")
        platform_audit = self.client.get(
            "/api/v1/platform/audit/events",
            params={"search": "tenant."},
        )
        self.assertEqual(platform_audit.status_code, 200, platform_audit.text)
        actions = {item["action"] for item in platform_audit.json()["events"]}
        self.assertTrue({"tenant.created", "tenant.status_changed", "tenant.lifecycle_requested"} <= actions, actions)

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(
            email="new-admin@example.com",
            password="a-long-safe-password",
        )
        enterprise_user = self.client.get("/api/v1/auth/me")
        self.assertEqual(enterprise_user.status_code, 200)
        self.assertFalse(enterprise_user.json()["is_platform_admin"])
        self.assertEqual(
            enterprise_user.json()["memberships"][0]["slug"],
            "new-customer",
        )
        self.assertEqual(
            self.client.get("/api/v1/platform/tenants").status_code,
            403,
        )

    def test_platform_and_enterprise_admin_identities_are_separate(self) -> None:
        self.login()
        enterprise_user = self.client.get("/api/v1/auth/me").json()
        self.assertFalse(enterprise_user["is_platform_admin"])
        self.assertEqual(
            self.client.get("/api/v1/platform/overview").status_code,
            403,
        )
        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())

        self.login(
            email="platform@example.com",
            password="platform admin safe password",
        )
        platform_user = self.client.get("/api/v1/auth/me").json()
        self.assertTrue(platform_user["is_platform_admin"])
        self.assertEqual(platform_user["memberships"], [])
        self.assertEqual(
            self.client.get("/api/v1/platform/overview").status_code,
            200,
        )

    def test_organization_tree_and_member_scope_are_tenant_isolated(self) -> None:
        self.login()
        created = self.client.post(
            "/api/v1/organizations",
            json={"name": "工程部", "parent_id": self.organization_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )

        self.assertEqual(created.status_code, 201, created.text)
        department_id = created.json()["id"]
        self.assertEqual(created.json()["depth"], 1)
        self.assertEqual(created.json()["member_count"], 0)

        moved = self.client.patch(
            f"/api/v1/members/{self.member_id}/organization",
            json={"organization_id": department_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(moved.json()["organization_id"], department_id)

        organizations = self.client.get(
            "/api/v1/organizations",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(organizations.status_code, 200)
        department = next(
            item
            for item in organizations.json()["organizations"]
            if item["id"] == department_id
        )
        self.assertEqual(department["member_count"], 1)

        foreign_move = self.client.patch(
            f"/api/v1/members/{self.member_id}/organization",
            json={"organization_id": self.other_organization_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        wrong_tenant_list = self.client.get(
            "/api/v1/organizations",
            headers={"X-Tenant-ID": self.other_tenant_id},
        )
        self.assertEqual(foreign_move.status_code, 404)
        self.assertEqual(wrong_tenant_list.status_code, 404)

    def test_member_invitation_seats_acceptance_and_one_time_token(self) -> None:
        with self.session_factory.begin() as db:
            db.get(Tenant, UUID(self.tenant_id)).seat_limit = 3
        self.login()
        created = self.client.post(
            "/api/v1/members/invitations",
            json={
                "emails": ["invitee@example.com"],
                "role": "builder",
                "organization_id": self.organization_id,
            },
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(created.status_code, 201, created.text)
        invitation = created.json()["invitations"][0]
        self.assertEqual(created.json()["seats_used"], 3)
        self.assertIn("token=", invitation["invitation_url"])
        token = invitation["invitation_url"].split("token=", 1)[1]
        with self.session_factory() as db:
            stored_invite = db.get(MemberInvitation, UUID(invitation["id"]))
            self.assertNotEqual(stored_invite.token_hash, token)
            self.assertNotIn(token, stored_invite.token_hash)

        at_limit = self.client.post(
            "/api/v1/members/invitations",
            json={
                "emails": ["another@example.com"],
                "role": "viewer",
                "organization_id": self.organization_id,
            },
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(at_limit.status_code, 409)
        self.assertIn("席位已满", at_limit.json()["detail"])

        accepted_client = TestClient(app)
        accepted = accepted_client.post(
            "/api/v1/members/invitations/accept",
            json={
                "token": token,
                "display_name": "Invitee",
                "password": "a-strong-invite-password",
            },
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["memberships"][0]["slug"], "acme")
        self.assertEqual(accepted_client.get("/api/v1/auth/me").status_code, 200)
        replayed = accepted_client.post(
            "/api/v1/members/invitations/accept",
            json={
                "token": token,
                "display_name": "Invitee",
                "password": "a-strong-invite-password",
            },
        )
        self.assertEqual(replayed.status_code, 410)
        member_list = self.client.get(
            "/api/v1/members",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(member_list.status_code, 200)
        self.assertEqual(member_list.json()["seats_used"], 3)
        self.assertEqual(
            next(
                item for item in member_list.json()["members"]
                if item["email"] == "invitee@example.com"
            )["status"],
            "active",
        )
        inbox = self.client.get("/api/v1/notifications", headers={"X-Tenant-ID": self.tenant_id}).json()
        joined = [item for item in inbox["items"] if item["type"] == "member.joined"]
        self.assertEqual((len(joined), joined[0]["params"]["name"], joined[0]["link"]), (1, "Invitee", "/members"))

    def test_invitation_resend_revokes_previous_link_and_invite_can_be_revoked(self) -> None:
        self.login()
        created = self.client.post(
            "/api/v1/members/invitations",
            json={
                "emails": ["invitee@example.com"],
                "role": "viewer",
                "organization_id": self.organization_id,
            },
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(created.status_code, 201, created.text)
        original = created.json()["invitations"][0]
        original_token = original["invitation_url"].split("token=", 1)[1]
        resent = self.client.post(
            f"/api/v1/members/invitations/{original['id']}/resend",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(resent.status_code, 200, resent.text)
        new_token = resent.json()["invitation_url"].split("token=", 1)[1]
        self.assertNotEqual(original_token, new_token)
        invalidated = TestClient(app).post(
            "/api/v1/members/invitations/accept",
            json={
                "token": original_token,
                "display_name": "Invitee",
                "password": "a-strong-invite-password",
            },
        )
        self.assertEqual(invalidated.status_code, 410)
        revoked = self.client.delete(
            f"/api/v1/members/invitations/{original['id']}",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(revoked.status_code, 204)
        denied = TestClient(app).post(
            "/api/v1/members/invitations/accept",
            json={
                "token": new_token,
                "display_name": "Invitee",
                "password": "a-strong-invite-password",
            },
        )
        self.assertEqual(denied.status_code, 410)

    def test_expired_invitation_is_rejected_and_can_be_resent(self) -> None:
        self.login()
        created = self.client.post(
            "/api/v1/members/invitations",
            json={
                "emails": ["expired@example.com"],
                "role": "viewer",
                "organization_id": self.organization_id,
            },
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(created.status_code, 201, created.text)
        invitation = created.json()["invitations"][0]
        token = invitation["invitation_url"].split("token=", 1)[1]
        with self.session_factory.begin() as db:
            stored_invite = db.get(MemberInvitation, UUID(invitation["id"]))
            stored_invite.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        listed = self.client.get(
            "/api/v1/members",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(listed.json()["invitations"][0]["status"], "expired")
        expired = TestClient(app).post(
            "/api/v1/members/invitations/accept",
            json={
                "token": token,
                "display_name": "Expired Invitee",
                "password": "a-strong-invite-password",
            },
        )
        self.assertEqual(expired.status_code, 410)
        resent = self.client.post(
            f"/api/v1/members/invitations/{invitation['id']}/resend",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(resent.status_code, 200, resent.text)
        self.assertEqual(resent.json()["status"], "pending")

    def test_suspend_restore_remove_members_and_revoke_sessions(self) -> None:
        member_client = TestClient(app)
        member_login = member_client.post(
            "/api/v1/auth/login",
            json={
                "email": "member@example.com",
                "password": "another correct battery",
            },
        )
        self.assertEqual(member_login.status_code, 200, member_login.text)
        self.login()

        suspended = self.client.patch(
            f"/api/v1/members/{self.member_id}/status",
            json={"status": "suspended"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(suspended.status_code, 200, suspended.text)
        self.assertEqual(suspended.json()["status"], "suspended")
        self.assertEqual(member_client.get("/api/v1/auth/me").status_code, 401)
        self.assertEqual(
            self.client.get(
                "/api/v1/members",
                headers={"X-Tenant-ID": self.tenant_id},
            ).json()["seats_used"],
            1,
        )

        restored = self.client.patch(
            f"/api/v1/members/{self.member_id}/status",
            json={"status": "active"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        member_client.post(
            "/api/v1/auth/login",
            json={
                "email": "member@example.com",
                "password": "another correct battery",
            },
        )
        removed = self.client.delete(
            f"/api/v1/members/{self.member_id}",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(member_client.get("/api/v1/auth/me").status_code, 401)

    def test_last_active_tenant_admin_cannot_be_demoted_suspended_or_removed(self) -> None:
        self.login()
        demoted = self.client.patch(
            f"/api/v1/members/{self.admin_id}/role",
            json={"role": "viewer"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        suspended = self.client.patch(
            f"/api/v1/members/{self.admin_id}/status",
            json={"status": "suspended"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        removed = self.client.delete(
            f"/api/v1/members/{self.admin_id}",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(demoted.status_code, 409)
        self.assertEqual(suspended.status_code, 409)
        self.assertEqual(removed.status_code, 409)

    def test_custom_role_permissions_scope_and_assignment_lifecycle(self) -> None:
        self.login()
        department = self.client.post(
            "/api/v1/organizations",
            json={"name": "产品部", "parent_id": self.organization_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(department.status_code, 201, department.text)
        department_id = department.json()["id"]
        invalid_scope = self.client.post(
            "/api/v1/roles",
            json={
                "name": "外租户角色",
                "scope": "organization",
                "scope_organization_id": self.other_organization_id,
                "permissions": {
                    "knowledge": ["view"],
                    "settings": ["view"],
                    "organizations": ["view"],
                },
            },
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        created = self.client.post(
            "/api/v1/roles",
            json={
                "name": "知识审阅员",
                "description": "仅查看产品部知识库",
                "scope": "organization",
                "scope_organization_id": department_id,
                "permissions": {
                    "knowledge": ["view"],
                    "settings": ["view"],
                    "organizations": ["view"],
                },
            },
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(invalid_scope.status_code, 404)
        self.assertEqual(created.status_code, 201, created.text)
        role_id = created.json()["id"]
        self.assertEqual(created.json()["key"], f"custom:{role_id}")

        out_of_scope_assignment = self.client.patch(
            f"/api/v1/members/{self.member_id}/role",
            json={"role": "custom", "custom_role_id": role_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(out_of_scope_assignment.status_code, 409)

        moved = self.client.patch(
            f"/api/v1/members/{self.member_id}/organization",
            json={"organization_id": department_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        assigned = self.client.patch(
            f"/api/v1/members/{self.member_id}/role",
            json={"role": "custom", "custom_role_id": role_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(assigned.status_code, 200, assigned.text)
        self.assertEqual(assigned.json()["role"], "custom")
        self.assertEqual(assigned.json()["custom_role_name"], "知识审阅员")

        delete_assigned = self.client.delete(
            f"/api/v1/roles/{role_id}",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        disable_assigned = self.client.put(
            f"/api/v1/roles/{role_id}",
            json={
                "name": "知识审阅员",
                "description": "仅查看产品部知识库",
                "scope": "organization",
                "scope_organization_id": department_id,
                "permissions": {
                    "knowledge": ["view"],
                    "settings": ["view"],
                    "organizations": ["view"],
                },
                "is_active": False,
            },
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        move_out_of_scope = self.client.patch(
            f"/api/v1/members/{self.member_id}/organization",
            json={"organization_id": self.organization_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(delete_assigned.status_code, 409)
        self.assertEqual(disable_assigned.status_code, 409)
        self.assertEqual(move_out_of_scope.status_code, 409)

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(email="member@example.com", password="another correct battery")
        current_user = self.client.get("/api/v1/auth/me").json()
        member_tenant = current_user["memberships"][0]
        self.assertEqual(member_tenant["role"], "custom")
        self.assertEqual(member_tenant["custom_role_name"], "知识审阅员")
        self.assertEqual(
            member_tenant["permissions"],
            ["knowledge:view", "organizations:view", "settings:view"],
        )
        scoped_organizations = self.client.get(
            "/api/v1/organizations",
            headers={"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(scoped_organizations.status_code, 200, scoped_organizations.text)
        self.assertEqual(
            [item["id"] for item in scoped_organizations.json()["organizations"]],
            [department_id],
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/members",
                headers={"X-Tenant-ID": self.tenant_id},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/roles",
                headers={"X-Tenant-ID": self.tenant_id},
            ).status_code,
            403,
        )

        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login()
        reassigned = self.client.patch(
            f"/api/v1/members/{self.member_id}/role",
            json={"role": "viewer"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        deleted = self.client.delete(
            f"/api/v1/roles/{role_id}",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(reassigned.status_code, 200, reassigned.text)
        self.assertEqual(deleted.status_code, 204)

    def test_root_and_nonempty_organizations_cannot_be_deleted(self) -> None:
        self.login()
        root_delete = self.client.delete(
            f"/api/v1/organizations/{self.organization_id}",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        created = self.client.post(
            "/api/v1/organizations",
            json={"name": "客服部"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(root_delete.status_code, 409)
        department_id = created.json()["id"]
        moved = self.client.patch(
            f"/api/v1/members/{self.member_id}/organization",
            json={"organization_id": department_id},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        occupied_delete = self.client.delete(
            f"/api/v1/organizations/{department_id}",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        empty_department = self.client.post(
            "/api/v1/organizations",
            json={"name": "暂存部"},
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        empty_delete = self.client.delete(
            f"/api/v1/organizations/{empty_department.json()['id']}",
            headers=self.csrf_headers() | {"X-Tenant-ID": self.tenant_id},
        )
        self.assertEqual(occupied_delete.status_code, 409)
        self.assertEqual(empty_delete.status_code, 204)

    def test_database_rejects_cross_tenant_organization_references(self) -> None:
        with self.assertRaises(IntegrityError):
            with self.session_factory.begin() as db:
                user = User(
                    email="foreign@example.com",
                    display_name="Foreign",
                    password_hash=hash_password("correct horse battery"),
                )
                db.add(user)
                db.flush()
                db.add(
                    Membership(
                        tenant_id=UUID(self.tenant_id),
                        user_id=user.id,
                        organization_id=UUID(self.other_organization_id),
                        role="viewer",
                    )
                )
                db.flush()

    def test_lifecycle_changes_apply_directly_without_review_by_default(self) -> None:
        self.assertFalse(settings.tenant_lifecycle_review)
        self.login(email="platform@example.com", password="platform admin safe password")
        url = f"/api/v1/platform/tenants/{self.other_tenant_id}/lifecycle"
        listed = {t["slug"]: t for t in self.client.get("/api/v1/platform/tenants").json()}
        self.assertEqual({a["requires_review"] for a in listed["other"]["available_actions"]}, {False})
        suspended = self.client.post(url, json={"action": "suspend", "reason": "合同到期"}, headers=self.csrf_headers())
        self.assertEqual(suspended.status_code, 200, suspended.text)
        self.assertEqual((suspended.json()["tenant"]["status"], suspended.json()["operation"]), ("suspended", None))
        deleting = self.client.post(url, json={"action": "schedule_deletion"}, headers=self.csrf_headers())
        self.assertEqual((deleting.status_code, deleting.json()["tenant"]["status"]), (200, "pending_deletion"))
        self.assertEqual(self.client.get("/api/v1/platform/operations", params={"status": "pending"}).json(), [])

    def test_platform_admin_edits_name_plan_and_seats(self) -> None:
        self.login(email="platform@example.com", password="platform admin safe password")
        url = f"/api/v1/platform/tenants/{self.tenant_id}"
        edited = self.client.patch(
            url, json={"name": "Acme Renamed", "plan": "professional", "seat_limit": 25}, headers=self.csrf_headers()
        )
        self.assertEqual(edited.status_code, 200, edited.text)
        body = edited.json()
        self.assertEqual((body["name"], body["plan"], body["seat_limit"], body["slug"], body["region"]), ("Acme Renamed", "professional", 25, "acme", "ap_singapore"))
        subscription = self.client.get(f"/api/v1/platform/tenants/{self.tenant_id}/subscription").json()
        self.assertEqual((subscription["plan_code"], subscription["quotas"]["seats"]), ("professional", 25))
        with self.session_factory() as db:
            audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "tenant.updated", AuditEvent.tenant_id.is_(None)))
            self.assertIn("Acme Renamed", audit.details["name"])
            self.assertEqual(audit.details["seat_limit"], "10 → 25")
            # The root organization is what the tenant side shows as the company name: it follows the rename.
            roots = db.scalars(select(Organization.name).where(Organization.tenant_id == UUID(self.tenant_id), Organization.parent_id.is_(None))).all()
            self.assertEqual(list(roots), ["Acme Renamed"])
        # Only the name: nothing else is touched and no new subscription is written.
        renamed = self.client.patch(url, json={"name": "Acme Again"}, headers=self.csrf_headers())
        self.assertEqual((renamed.json()["plan"], renamed.json()["seat_limit"]), ("professional", 25))

    def test_tenant_edit_validation_permissions_and_isolation(self) -> None:
        url = f"/api/v1/platform/tenants/{self.tenant_id}"
        self.login()  # a tenant admin is not a platform admin
        self.assertEqual(self.client.patch(url, json={"name": "Hacked"}, headers=self.csrf_headers()).status_code, 403)
        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        self.login(email="platform@example.com", password="platform admin safe password")
        self.assertEqual(self.client.patch(url, json={"name": "x"}).status_code, 403)  # no CSRF token
        for body in ({"name": "a"}, {"seat_limit": 0}, {"plan": "gold"}):
            self.assertEqual(self.client.patch(url, json=body, headers=self.csrf_headers()).status_code, 422, body)
        too_low = self.client.patch(url, json={"seat_limit": 1}, headers=self.csrf_headers())  # two members already
        self.assertEqual(too_low.status_code, 422, too_low.text)
        self.assertIn("席位", too_low.json()["detail"])
        missing = self.client.patch(f"/api/v1/platform/tenants/{uuid4()}", json={"name": "Nobody"}, headers=self.csrf_headers())
        self.assertEqual(missing.status_code, 404)
        with self.session_factory.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == UUID(self.other_tenant_id)).values(status="deleted"))
        gone = self.client.patch(f"/api/v1/platform/tenants/{self.other_tenant_id}", json={"name": "Revive"}, headers=self.csrf_headers())
        self.assertEqual(gone.status_code, 409)

    def test_loopback_origins_are_interchangeable_in_development_only(self) -> None:
        self.assertTrue(settings.origin_allowed(None))
        self.assertTrue(settings.origin_allowed("http://localhost:5173"))
        self.assertTrue(settings.origin_allowed("http://127.0.0.1:5173/"))
        self.assertFalse(settings.origin_allowed("http://127.0.0.1:9999"))
        self.assertFalse(settings.origin_allowed("http://evil.example.com:5173"))
        with mock.patch.object(settings, "environment", "production"):
            self.assertFalse(settings.origin_allowed("http://127.0.0.1:5173"))
            self.assertTrue(settings.origin_allowed("http://localhost:5173"))

    def test_logout_works_from_either_loopback_origin(self) -> None:
        self.login()
        out = self.client.post("/api/v1/auth/logout", headers={**self.csrf_headers(), "Origin": "http://127.0.0.1:5173"})
        self.assertEqual(out.status_code, 204, out.text)
        self.login()
        bad = self.client.post("/api/v1/auth/logout", headers={**self.csrf_headers(), "Origin": "http://evil.example.com"})
        self.assertEqual(bad.status_code, 403)

    def test_platform_admin_edits_unlocked_fields(self) -> None:
        self.login(email="platform@example.com", password="platform admin safe password")
        url = f"/api/v1/platform/tenants/{self.tenant_id}"
        edited = self.client.patch(
            url,
            json={"slug": "acme-renamed", "admin_name": "New Owner",
                  "admin_password": "a-brand-new-password"},
            headers=self.csrf_headers(),
        )
        self.assertEqual(edited.status_code, 200, edited.text)
        body = edited.json()
        self.assertEqual((body["slug"], body["admin_name"], body["admin_email"]), ("acme-renamed", "New Owner", "admin@example.com"))
        with self.session_factory() as db:
            audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "tenant.updated", AuditEvent.tenant_id.is_(None)))
            self.assertEqual(audit.details["admin_password"], "已重置")
            self.assertNotIn("a-brand-new-password", str(audit.details))
        # Resetting the password retains the primary administrator's address.
        self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
        old = self.client.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": "correct horse battery"})
        self.assertEqual(old.status_code, 401)
        self.login(email="admin@example.com", password="a-brand-new-password")

    def test_edit_rejects_taken_slug_taken_email_and_trial_date_outside_trial(self) -> None:
        self.login(email="platform@example.com", password="platform admin safe password")
        url = f"/api/v1/platform/tenants/{self.tenant_id}"
        self.assertEqual(self.client.patch(url, json={"slug": "other"}, headers=self.csrf_headers()).status_code, 409)
        self.assertEqual(self.client.patch(url, json={"admin_email": "member@example.com"}, headers=self.csrf_headers()).status_code, 409)
        self.assertEqual(self.client.patch(url, json={"admin_password": "short"}, headers=self.csrf_headers()).status_code, 422)
        self.assertEqual(self.client.patch(url, json={"slug": "Bad Slug"}, headers=self.csrf_headers()).status_code, 422)
        late = (datetime.now(UTC) + timedelta(days=30)).isoformat()
        self.assertEqual(self.client.patch(url, json={"trial_ends_at": late}, headers=self.csrf_headers()).status_code, 409)
        with self.session_factory.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == UUID(self.tenant_id)).values(status="trial"))
        moved = self.client.patch(url, json={"trial_ends_at": late}, headers=self.csrf_headers())
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertTrue(moved.json()["trial_ends_at"].startswith(late[:10]))

    def test_admin_of_a_platform_created_tenant_can_create_a_knowledge_base(self) -> None:
        self.login(email="platform@example.com", password="platform admin safe password")
        for slug, provisioning in (("fresh-formal", "formal"), ("fresh-trial", "trial")):
            created = self.client.post(
                "/api/v1/platform/tenants",
                json={"name": slug, "slug": slug, "seat_limit": 5, "admin_email": f"{slug}@example.com", "admin_name": "Fresh Admin",
                      "admin_password": "a-long-safe-password", "provisioning": provisioning},
                headers=self.csrf_headers(),
            )
            self.assertEqual(created.status_code, 201, created.text)
            tenant_id = created.json()["id"]
            self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
            self.login(email=f"{slug}@example.com", password="a-long-safe-password")
            me = self.client.get("/api/v1/auth/me").json()["memberships"][0]
            self.assertIn("knowledge:edit", me["permissions"], slug)
            self.assertEqual(me["access_mode"], "full", slug)
            kb = self.client.post(
                "/api/v1/knowledge-bases", json={"name": "新库", "kb_type": "standard"},
                headers=self.csrf_headers() | {"X-Tenant-ID": tenant_id},
            )
            self.assertEqual(kb.status_code, 201, f"{slug}: {kb.text}")
            self.client.post("/api/v1/auth/logout", headers=self.csrf_headers())
            self.login(email="platform@example.com", password="platform admin safe password")

    def csrf_headers(self) -> dict[str, str]:
        csrf_token = self.client.cookies.get("zhideck_csrf")
        self.assertIsNotNone(csrf_token)
        return {"X-CSRF-Token": csrf_token}


if __name__ == "__main__":
    unittest.main()
