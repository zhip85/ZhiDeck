"""BC-02-C acceptance tests, including the 08-D outbound request contract."""

from functools import partial
from unittest import mock
from uuid import UUID, uuid4

import httpx
from sqlalchemy import select

import test_assistants
from zhideck import model_secrets
from zhideck.config import settings
from zhideck.integrations import toa
from zhideck.models import AuditEvent, Membership, Tenant, TenantRole, User
from zhideck.models.app_management import AppMount
from zhideck.models.app_registry import RegisteredApp
from zhideck.security import hash_password

PLATFORM = "platform@example.com"
ADMIN = "admin@example.com"
OPERATOR = "builder@example.com"  # Assigned the built-in operator role in this fixture.
TENANT_PATH = "/api/v1/app-management/toa"
TOKEN = "toa-contract-fixture-token"


class AppManagementTests(test_assistants.AssistantTests):
    def setUp(self) -> None:
        super().setUp()
        with self.session_factory.begin() as db:
            platform = User(
                email=PLATFORM, display_name="Platform",
                password_hash=hash_password(test_assistants.PASSWORD), is_platform_admin=True,
            )
            app = RegisteredApp(app_key="toa", name="ToA")
            db.add_all([platform, app])
            db.flush()
            self.app_id = str(app.id)
            db.add(Membership(
                tenant_id=UUID(self.ids["tenant"]), user_id=platform.id,
                organization_id=UUID(self.ids["root"]), role="tenant_admin",
            ))
            db.scalar(select(Membership).join(User).where(User.email == OPERATOR)).role = "operator"
            sales_role = db.scalar(select(TenantRole).where(TenantRole.name == "Sales builders"))
            sales_role.permissions = {**sales_role.permissions, "toa": ["view", "edit"]}

    def mount(self, enabled=True, version=0, tenant=None, *, email=PLATFORM):
        return self.client.put(
            f"/api/v1/platform/tenants/{tenant or self.ids['tenant']}/app-management/toa",
            json={"enabled": enabled, "row_version": version}, headers=self.login(email),
        )

    def bind(self, version=1, institution="institution-A", token=TOKEN, *, email=ADMIN, tenant=None, **extra):
        return self.client.put(
            TENANT_PATH,
            json={"institution_id": institution, "service_bearer": token, "row_version": version, **extra},
            headers=self.login(email, tenant),
        )

    def view(self, email=ADMIN, tenant=None):
        return self.client.get(TENANT_PATH, headers=self.login(email, tenant))

    def test_mount_visibility_write_permissions_and_tenant_isolation(self):
        self.assertEqual(self.view().status_code, 404)
        self.assertEqual(self.mount(email=ADMIN).status_code, 403)
        self.assertEqual(self.mount(tenant=uuid4()).status_code, 404)
        self.assertEqual(self.mount(enabled="yes").status_code, 422)
        self.assertEqual(self.mount().json(), {"app_status": "active", "enabled": True, "row_version": 1})
        self.assertEqual(self.view(OPERATOR).json(), {"institution_id": None, "row_version": 1})
        for email in ("viewer@example.com", "sales@example.com", PLATFORM):
            self.assertEqual(self.view(email).status_code, 403, email)
        self.assertEqual(self.view(ADMIN, self.ids["other"]).status_code, 404)
        self.assertEqual(self.view("other@example.com", self.ids["other"]).status_code, 404)
        with self.session_factory() as db:
            events = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "app_mount.enabled")))
        self.assertCountEqual([event.tenant_id for event in events], [None, UUID(self.ids["tenant"])])

    def test_bind_writes_tenant_encrypted_token_and_only_tenant_audit(self):
        self.assertEqual(self.mount().status_code, 200)
        response = self.bind()
        self.assertEqual(response.json(), {"institution_id": "institution-A", "row_version": 2})
        self.assertNotIn(TOKEN, response.text)
        self.assertNotIn(TOKEN, self.view(OPERATOR).text)
        path = f"/api/v1/platform/tenants/{self.ids['tenant']}/app-management/toa"
        platform = self.client.get(path, headers=self.login(PLATFORM))
        self.assertEqual(platform.json(), {"app_status": "active", "enabled": True, "row_version": 2})
        self.assertNotIn("institution-A", self.mount(version=1).text)
        with self.session_factory() as db:
            mount = db.scalar(select(AppMount))
            self.assertTrue(mount.bearer_encrypted.startswith(model_secrets.PREFIX))
            self.assertEqual(model_secrets.decrypt_secret(db, mount.bearer_encrypted), TOKEN)
            event, = db.scalars(select(AuditEvent).where(AuditEvent.action == "toa.binding.updated"))
            self.assertEqual(str(event.tenant_id), self.ids["tenant"])
            self.assertEqual(event.details, {"app_id": self.app_id, "app_key": "toa"})

    def test_bind_validation_is_secret_safe(self):
        self.mount()
        for kwargs in (
            {"token": TOKEN + "\r\n"},
            {"token": {"nested": TOKEN}},
            {"institution": ".."},
            {"institution": "wrong/route"},
            {"unexpected": TOKEN},
            {TOKEN: "unexpected field name"},
        ):
            with self.subTest(kwargs=kwargs):
                result = self.bind(**kwargs)
                self.assertEqual(result.status_code, 422)
                self.assertNotIn(TOKEN, result.text)
        bad_json = self.client.put(
            TENANT_PATH, content=f'{{"service_bearer":"{TOKEN}"',
            headers={**self.login(ADMIN), "Content-Type": "application/json"},
        )
        self.assertEqual(bad_json.status_code, 422)
        self.assertNotIn(TOKEN, bad_json.text)

    def test_bind_rejects_wrong_tenant_role_csrf_and_stale_version(self):
        self.mount()
        for email in (OPERATOR, "sales@example.com", PLATFORM):
            self.assertEqual(self.bind(email=email).status_code, 403, email)
        self.assertEqual(self.bind(tenant=self.ids["other"]).status_code, 404)
        request = {"institution_id": "institution-A", "service_bearer": TOKEN, "row_version": 1}
        self.login(ADMIN)
        self.assertEqual(self.client.put(TENANT_PATH, json=request).status_code, 403)
        self.assertEqual(self.bind().status_code, 200)
        self.assertEqual(self.bind().status_code, 409)
        with self.session_factory.begin() as db:
            db.get(Tenant, UUID(self.ids["tenant"])).status = "read_only"
        self.assertEqual(self.bind(version=2).status_code, 403)
        self.assertEqual(self.view().status_code, 200)

    def test_duplicate_institution_cannot_map_to_two_tenants(self):
        self.mount()
        self.mount(tenant=self.ids["other"])
        self.bind()
        result = self.bind(email="other@example.com", tenant=self.ids["other"])
        self.assertEqual(result.status_code, 409)
        self.assertNotIn(self.ids["tenant"], result.text)
        self.assertEqual(self.view("other@example.com", self.ids["other"]).json()["institution_id"], None)

    def test_disable_clears_token_and_reenable_requires_rebinding(self):
        self.mount()
        self.bind()
        self.assertEqual(self.mount(enabled=False, version=2).status_code, 200)
        self.assertEqual(self.view().status_code, 404)
        self.assertEqual(self.bind(version=3).status_code, 404)
        self.assertEqual(self.mount(version=3).status_code, 200)
        self.assertIsNone(self.view().json()["institution_id"])
        self.assertEqual(self.bind(version=2).status_code, 409)
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(AppMount)).bearer_encrypted)

    def test_application_offline_unmounts_and_clears_binding(self):
        self.mount()
        self.bind()
        self.mount(tenant=self.ids["other"])
        offline = self.client.post(f"/api/v1/platform/apps/{self.app_id}/offline", json={}, headers=self.login(PLATFORM))
        self.assertEqual(offline.status_code, 200, offline.text)
        self.assertEqual(self.view(OPERATOR).status_code, 404)
        self.assertEqual(self.view("other@example.com", self.ids["other"]).status_code, 404)
        self.assertEqual(self.mount(version=3).status_code, 409)
        with self.session_factory() as db:
            for mount in db.scalars(select(AppMount)):
                self.assertFalse(mount.enabled)
                self.assertIsNone(mount.bearer_encrypted)
            self.assertEqual(len(list(db.scalars(select(AuditEvent).where(AuditEvent.action == "app_mount.disabled")))), 2)

    def test_metrics_resolves_tenant_binding_and_forwards_only_contract_filters(self):
        self.mount()
        self.bind(institution="institution A")
        self.mount(tenant=self.ids["other"])
        self.bind(institution="institution-B", token="other-token", email="other@example.com", tenant=self.ids["other"])
        real_client = httpx.Client
        requests = []

        def upstream(request):
            requests.append(request)
            institution = request.url.path.split("/")[3]
            return httpx.Response(200, json={"scope": {"org_id": institution}, "months": []})

        with (
            mock.patch.object(settings, "toa_base_url", "https://toa.example.test"),
            mock.patch.object(toa.httpx, "Client", side_effect=lambda **kw: real_client(transport=httpx.MockTransport(upstream), **kw)),
        ):
            headers = self.login(OPERATOR)
            for metric in ("usage", "renewal-difference", "upsell-conversion"):
                response = self.client.get(
                    f"{TENANT_PATH}/metrics/{metric}",
                    params={"month": "2026-11", "team_id": "team", "institution_id": "institution-B"},
                    headers={**headers, "Authorization": "Bearer caller-token"},
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(response.json()["scope"]["org_id"], "institution A")
                self.assertEqual(requests[-1].url.raw_path, f"/v1/ops/institution%20A/metrics/{metric}?month=2026-11&team_id=team".encode())
                self.assertEqual(requests[-1].headers["Authorization"], f"Bearer {TOKEN}")
                self.assertNotIn(TOKEN, response.text)
            other = self.login("other@example.com", self.ids["other"])
            self.assertEqual(self.client.get(f"{TENANT_PATH}/metrics/usage?month=2026-11", headers=other).status_code, 200)
            self.assertEqual(requests[-1].headers["Authorization"], "Bearer other-token")
            self.assertEqual(requests[-1].url.path, "/v1/ops/institution-B/metrics/usage")
        self.assertEqual(len(requests), 4)

    def test_metrics_denial_and_upstream_error_never_expose_bearer(self):
        self.mount()
        path = f"{TENANT_PATH}/metrics/usage?month=2026-11"
        with mock.patch.object(toa, "query_metrics") as query:
            self.assertEqual(self.client.get(path, headers=self.login(ADMIN)).status_code, 409)
            self.assertEqual(self.client.get(path, headers=self.login("viewer@example.com")).status_code, 403)
            self.assertEqual(self.client.get(path, headers=self.login(ADMIN, self.ids["other"])).status_code, 404)
            query.assert_not_called()
        self.bind()
        real_client = httpx.Client
        for status in (302, 403, 404, 422, 500, 200):
            with self.subTest(status=status):
                upstream = httpx.MockTransport(lambda request, code=status: httpx.Response(
                    code, json={"detail": TOKEN, "scope": {"org_id": "wrong"}, "months": []},
                    headers={"Location": "https://redirect.example.test"},
                ))
                with (
                    mock.patch.object(settings, "toa_base_url", "https://toa.example.test"),
                    mock.patch.object(toa.httpx, "Client", side_effect=partial(real_client, transport=upstream)),
                ):
                    result = self.client.get(path, headers=self.login(ADMIN))
                self.assertEqual(result.status_code, status if status in (404, 422) else 502)
                self.assertNotIn(TOKEN, result.text)

    def test_operation_lookup_merges_scoped_evidence_and_redacts_upstream_fields(self):
        self.mount()
        self.bind()
        self.mount(tenant=self.ids["other"])
        self.bind(institution="institution-B", token="other-token", email="other@example.com", tenant=self.ids["other"])

        operation_id = uuid4().hex
        trace_id = uuid4().hex
        marker = "PRIVATE_NAME_13801234567_POLICY"
        at = "2026-12-13T04:00:00Z"
        call_id = "call-" + operation_id
        run = {"app_id": self.app_id, "correlation_id": operation_id}
        with self.session_factory.begin() as db:
            for tenant, details in (
                (self.ids["tenant"], {**run, "call_id": call_id, "status": "completed", "trace_id": trace_id, "draft": marker}),
                (self.ids["other"], {**run, "call_id": "foreign", "status": "completed"}),
                (self.ids["tenant"], {**run, "app_id": str(uuid4()), "call_id": "different-app", "status": "completed"}),
                (self.ids["tenant"], {**run, "correlation_id": uuid4().hex, "call_id": "different-operation", "status": "completed"}),
            ):
                db.add(AuditEvent(tenant_id=UUID(tenant), action="app_call.scene", details=details))

        path = f"{TENANT_PATH}/operations/{operation_id}"
        real_client = httpx.Client
        upstream_requests = []

        def upstream(request):
            upstream_requests.append(request)
            if request.url.host == "langfuse.example.test":
                self.assertEqual(request.url.params["traceId"], trace_id)
                self.assertEqual(request.url.params["fields"], "core,basic,time")
                return httpx.Response(200, json={
                    "data": [{
                        "id": "a" * 16, "traceId": trace_id, "startTime": at,
                        "level": "DEFAULT", "output": marker, "statusMessage": marker, "name": marker,
                    }], "meta": {"cursor": None},
                })
            if request.url.path.startswith("/v1/ops/institution-B/"):
                return httpx.Response(404, json={"detail": marker})
            self.assertEqual(request.url.path, f"/v1/ops/institution-A/operations/{operation_id}")
            self.assertEqual(request.headers["Authorization"], f"Bearer {TOKEN}")
            return httpx.Response(200, json={"operation_id": operation_id, "events": [
                {"event_id": uuid4().hex, "event_type": kind, "status": status,
                 "occurred_at": at, "call_id": call_id, "body": marker, **fields}
                for kind, status, fields in (
                    ("frontend_renewal", "accepted", {}),
                    ("script_review", "blocked", {"reason_code": "draft_schema_rejected"}),
                    ("followup_persisted", "recorded", {}),
                    ("task_updated", "completed", {}),
                )
            ]})

        transport = httpx.MockTransport(upstream)
        with (
            mock.patch.object(settings, "toa_base_url", "https://toa.example.test"),
            mock.patch.object(settings, "langfuse_host", "https://langfuse.example.test"),
            mock.patch.object(settings, "langfuse_public_key", "test-pk"),
            mock.patch.object(settings, "langfuse_secret_key", "test-sk"),
            mock.patch.object(toa.httpx, "Client", side_effect=lambda **kwargs: real_client(**{**kwargs, "transport": transport})),
        ):
            for email in ("viewer@example.com", "sales@example.com", PLATFORM):
                self.assertEqual(self.client.get(path, headers=self.login(email)).status_code, 403)
            self.assertEqual(self.client.get(path, headers=self.login(ADMIN, self.ids["other"])).status_code, 404)
            malformed = self.client.get(f"{TENANT_PATH}/operations/{marker}", headers=self.login(ADMIN))
            self.assertEqual(malformed.status_code, 422)
            self.assertNotIn(marker, malformed.text)
            self.assertFalse(upstream_requests)
            other_headers = self.login("other@example.com", self.ids["other"])
            other = self.client.get(path, headers=other_headers)
            self.assertEqual(other.status_code, 404)
            self.assertNotIn(marker, other.text)
            self.assertEqual(len(upstream_requests), 1)

            response = self.client.get(path, headers=self.login(OPERATOR))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            result = response.json()
            self.assertEqual(result["operation_id"], operation_id)
            self.assertEqual([item["event_type"] for item in result["events"]], [
                "frontend_renewal", "script_review", "followup_persisted", "task_updated",
            ])
            self.assertEqual(result["events"][1]["reason_code"], "draft_schema_rejected")
            audit, = result["runtime_audit"]
            trace, = result["runtime_traces"]
            self.assertEqual((audit["call_id"], audit["trace_id"]), (call_id, trace_id))
            self.assertEqual((trace["call_id"], trace["trace_id"]), (call_id, trace_id))
            for secret in (marker, TOKEN, "different-app", "foreign", "different-operation"):
                self.assertNotIn(secret, response.text)

    def test_operation_lookup_returns_explicit_error_for_incomplete_runtime_evidence(self):
        from zhideck.api import toa_operations
        from zhideck.schemas.toa_operations import ToAOperation

        self.mount()
        operation_id = uuid4().hex
        path = f"{TENANT_PATH}/operations/{operation_id}"
        headers = self.login(ADMIN)
        self.assertEqual(self.client.get(path, headers=headers).status_code, 404)
        self.bind()
        record = ToAOperation.model_validate({
            "operation_id": operation_id, "events": [{
                "event_id": operation_id, "event_type": "frontend_renewal",
                "status": "accepted", "occurred_at": "2026-12-13T04:00:00Z",
                "call_id": "call-A",
            }],
        })
        with mock.patch.object(toa, "query_operation", return_value=record):
            self.assertEqual(self.client.get(path, headers=headers).status_code, 502)
            with self.session_factory.begin() as db:
                db.add(AuditEvent(tenant_id=UUID(self.ids["tenant"]), action="app_call.scene", details={
                    "app_id": self.app_id, "correlation_id": operation_id, "call_id": "call-A",
                    "status": "completed", "trace_id": uuid4().hex,
                }))
            for obs in ([], [{"traceId": uuid4().hex}]):
                with mock.patch.object(toa_operations, "fetch_observations", return_value=obs):
                    result = self.client.get(path, headers=headers)
                    self.assertEqual(result.status_code, 502, result.text)
                    self.assertEqual(result.json()["code"], "toa.runtime_evidence_unavailable")

            record.events[0].call_id = None
            other_id = uuid4().hex
            record.operation_id = other_id
            with mock.patch.object(toa_operations, "fetch_observations") as fetch:
                result = self.client.get(f"{TENANT_PATH}/operations/{other_id}", headers=headers)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["runtime_audit"], [])
                self.assertEqual(result.json()["runtime_traces"], [])
                fetch.assert_not_called()
