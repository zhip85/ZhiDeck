"""BC-02-C acceptance tests, including the 08-D outbound request contract."""

import json
from functools import partial
from unittest import mock
from uuid import UUID, uuid4

import httpx
from pydantic import SecretStr
from sqlalchemy import delete, select

import test_assistants
from zhideck import model_secrets
from zhideck.config import settings
from zhideck.errors import ApiError
from zhideck.integrations import devauto, toa
from zhideck.models import AuditEvent, Membership, Tenant, TenantRole, User, utc_now
from zhideck.models.app_management import AppMount
from zhideck.models.app_registry import RegisteredApp
from zhideck.schemas.devauto import DevAutoSnapshot, QueueStatus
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

    def mount(self, enabled=True, version=0, tenant=None, *, email=PLATFORM, retry=False):
        return self.client.put(
            f"/api/v1/platform/tenants/{tenant or self.ids['tenant']}/app-management/toa",
            json={"enabled": enabled, "row_version": version, "retry_binding": retry}, headers=self.login(email),
        )

    def bind(self, version=1, institution="institution-A", token=TOKEN, *, email=ADMIN, tenant=None, **extra):
        return self.client.put(
            TENANT_PATH,
            json={"institution_id": institution, "service_bearer": token, "row_version": version, **extra},
            headers=self.login(email, tenant),
        )

    def view(self, email=ADMIN, tenant=None):
        return self.client.get(TENANT_PATH, headers=self.login(email, tenant))

    def test_devauto_registers_and_toggles_only_the_selected_tenant(self):
        path = f"/api/v1/platform/tenants/{self.ids['tenant']}/app-management/devauto"
        other = f"/api/v1/platform/tenants/{self.ids['other']}/app-management/devauto"
        headers = self.login(PLATFORM)
        self.assertEqual(self.client.get(path, headers=headers).json()["app_status"], "unregistered")
        with mock.patch.object(toa, "configured_binding") as toa_binding:
            enabled = self.client.put(path, json={"enabled": True, "row_version": 0}, headers=headers)
            toa_binding.assert_not_called()
        self.assertEqual(enabled.json(), {"app_status": "active", "enabled": True, "bound": False, "row_version": 1})
        self.assertEqual(self.client.get(path, headers=headers).json(), enabled.json())
        self.assertEqual(self.client.get(other, headers=headers).json()["enabled"], False)
        self.assertEqual(self.client.put(path, json={"enabled": True, "row_version": 0}, headers=headers).status_code, 409)
        self.assertEqual(self.client.put(other, json={"enabled": True, "row_version": 0}, headers=headers).status_code, 200)
        disabled = self.client.put(path, json={"enabled": False, "row_version": 1}, headers=headers)
        self.assertEqual(disabled.json()["enabled"], False)
        self.assertEqual(disabled.json()["row_version"], 2)
        self.assertTrue(self.client.get(other, headers=headers).json()["enabled"])
        self.assertEqual(self.view().status_code, 404)  # DevAuto does not enable ToA.
        with self.session_factory() as db:
            app, = db.scalars(select(RegisteredApp).where(RegisteredApp.app_key == "devauto"))
            self.assertEqual(app.name, "DevAuto")
            events = db.scalars(select(AuditEvent).where(AuditEvent.action.like("app%")))
            actions = [(event.action, str(event.tenant_id) if event.tenant_id else None)
                       for event in events if event.details.get("app_key") == "devauto"]
            self.assertCountEqual(actions, [
                ("app.created", None),
                ("app_mount.enabled", None), ("app_mount.enabled", self.ids["tenant"]),
                ("app_mount.enabled", None), ("app_mount.enabled", self.ids["other"]),
                ("app_mount.disabled", None), ("app_mount.disabled", self.ids["tenant"]),
            ])

    def test_devauto_first_enable_rejects_invalid_or_unauthorized_writes_atomically(self):
        path = f"/api/v1/platform/tenants/{self.ids['tenant']}/app-management/devauto"
        other = f"/api/v1/platform/tenants/{self.ids['other']}/app-management/devauto"
        missing = f"/api/v1/platform/tenants/{uuid4()}/app-management/devauto"
        with self.session_factory.begin() as db:
            db.get(Tenant, UUID(self.ids["other"])).status = "read_only"
        payload = {"enabled": True, "row_version": 0}
        tenant_headers = self.login(ADMIN)
        self.assertEqual(self.client.get(path, headers=tenant_headers).status_code, 403)
        self.assertEqual(self.client.put(path, json=payload, headers=tenant_headers).status_code, 403)
        self.assertEqual(self.client.put(other, json=payload, headers=tenant_headers).status_code, 403)
        platform_headers = self.login(PLATFORM)
        self.assertEqual(self.client.put(path, json=payload).status_code, 403)
        self.assertEqual(self.client.put(path, json={**payload, "enabled": "yes"}, headers=platform_headers).status_code, 422)
        self.assertEqual(self.client.put(path, json={**payload, "retry_binding": True}, headers=platform_headers).status_code, 422)
        self.assertEqual(self.client.put(missing, json=payload, headers=platform_headers).status_code, 404)
        self.assertEqual(self.client.put(other, json=payload, headers=platform_headers).status_code, 409)
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(RegisteredApp).where(RegisteredApp.app_key == "devauto")))
            self.assertIsNone(db.scalar(select(AppMount)))
            self.assertIsNone(db.scalar(select(AuditEvent).where(AuditEvent.action == "app.created")))

    def test_first_enable_registers_toa_once_and_only_mounts_the_selected_tenant(self):
        with self.session_factory.begin() as db:
            db.execute(delete(RegisteredApp))
        path = f"/api/v1/platform/tenants/{self.ids['tenant']}/app-management/toa"
        self.assertEqual(
            self.client.get(path, headers=self.login(PLATFORM)).json(),
            {"app_status": "unregistered", "enabled": False, "bound": False, "row_version": 0},
        )
        self.assertEqual(self.mount().json(), {"app_status": "active", "enabled": True, "bound": False, "row_version": 1})
        self.assertEqual(self.view().status_code, 200)
        self.assertEqual(self.view("other@example.com", self.ids["other"]).status_code, 404)
        self.assertEqual(self.mount(version=1).status_code, 200)
        self.assertEqual(self.mount().status_code, 409)
        self.assertEqual(self.mount(tenant=self.ids["other"]).status_code, 200)
        with self.session_factory() as db:
            app, = db.scalars(select(RegisteredApp))
            self.assertEqual((app.app_key, app.name), ("toa", "ToA"))
            self.assertEqual(len(list(db.scalars(select(AppMount).where(AppMount.app_id == app.id)))), 2)
            event, = db.scalars(select(AuditEvent).where(AuditEvent.action == "app.created"))
            self.assertEqual(event.details["app_id"], str(app.id))
            self.assertEqual(len(list(db.scalars(select(AuditEvent).where(AuditEvent.action == "app_mount.enabled")))), 4)

    def test_first_enable_leaves_no_registration_on_failure(self):
        with self.session_factory.begin() as db:
            db.execute(delete(RegisteredApp))
            db.get(Tenant, UUID(self.ids["other"])).status = "read_only"
        self.assertEqual(self.mount(email=ADMIN).status_code, 403)
        self.assertEqual(self.mount(enabled="yes").status_code, 422)
        self.assertEqual(self.mount(tenant=uuid4()).status_code, 404)
        self.assertEqual(self.mount(tenant=self.ids["other"]).status_code, 409)
        self.assertEqual(self.mount(version=1).status_code, 409)
        self.assertEqual(self.mount(enabled=False).status_code, 409)
        path = f"/api/v1/platform/tenants/{self.ids['tenant']}/app-management/toa"
        self.login(PLATFORM)
        self.assertEqual(self.client.put(path, json={"enabled": True, "row_version": 0}).status_code, 403)
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(RegisteredApp)))
            self.assertIsNone(db.scalar(select(AppMount)))
            self.assertIsNone(db.scalar(select(AuditEvent).where(AuditEvent.action == "app.created")))

    def test_first_enable_does_not_take_over_another_app_named_toa(self):
        with self.session_factory.begin() as db:
            db.get(RegisteredApp, UUID(self.app_id)).app_key = "other-app"
        result = self.mount()
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.json()["code"], "app.name_taken")
        with self.session_factory() as db:
            app, = db.scalars(select(RegisteredApp))
            self.assertEqual(app.app_key, "other-app")
            self.assertIsNone(db.scalar(select(AppMount)))

    def test_mount_visibility_write_permissions_and_tenant_isolation(self):
        self.assertEqual(self.view().status_code, 404)
        self.assertEqual(self.mount(email=ADMIN).status_code, 403)
        self.assertEqual(self.mount(tenant=uuid4()).status_code, 404)
        self.assertEqual(self.mount(enabled="yes").status_code, 422)
        self.assertEqual(self.mount().json(), {"app_status": "active", "enabled": True, "bound": False, "row_version": 1})
        self.assertEqual(self.view(OPERATOR).json(), {"institution_id": None, "row_version": 1})
        for email in ("viewer@example.com", "sales@example.com", PLATFORM):
            self.assertEqual(self.view(email).status_code, 403, email)
        self.assertEqual(self.view(ADMIN, self.ids["other"]).status_code, 404)
        self.assertEqual(self.view("other@example.com", self.ids["other"]).status_code, 404)
        with self.session_factory() as db:
            events = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "app_mount.enabled")))
        self.assertCountEqual([event.tenant_id for event in events], [None, UUID(self.ids["tenant"])])

    def test_configured_binding_on_enable_and_reenable(self):
        with self.session_factory.begin() as db:
            db.execute(delete(RegisteredApp))
        raw = SecretStr(json.dumps({
            self.ids["tenant"]: {"institution_id": "institution-A", "service_bearer": TOKEN},
            self.ids["other"]: {"institution_id": "institution-A", "service_bearer": TOKEN},
        }))
        scope = {"org_id": "institution-A", "team_id": None, "agent_id": None}
        with mock.patch.object(settings, "toa_tenant_bindings", raw), mock.patch.object(
            toa, "query_metrics", return_value={"scope": scope, "months": []},
        ) as query:
            self.assertTrue(self.mount().json()["bound"])
            self.assertEqual(self.view().json(), {"institution_id": "institution-A", "row_version": 1})
            self.assertEqual(self.view(ADMIN, self.ids["other"]).status_code, 404)
            denied = self.mount(tenant=self.ids["other"])
            self.assertEqual(denied.json()["code"], "toa.binding_conflict")
            self.assertEqual(self.view("other@example.com", self.ids["other"]).status_code, 404)
            for metric in ("usage", "renewal-difference", "upsell-conversion"):
                response = self.client.get(
                    f"{TENANT_PATH}/metrics/{metric}?month=2026-12", headers=self.login(ADMIN),
                )
                query.assert_called_with("institution-A", TOKEN, metric, {"month": "2026-12"})
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(TOKEN, response.text)
            self.assertTrue(self.mount(False, 1).json()["bound"])
            self.assertTrue(self.mount(version=2).json()["bound"])
        with self.session_factory() as db:
            mount = db.scalar(select(AppMount))
            self.assertEqual(model_secrets.decrypt_secret(db, mount.bearer_encrypted), TOKEN)
            events = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "toa.binding.updated")))
            self.assertCountEqual([event.tenant_id for event in events], [None, mount.tenant_id])
            for event in events:
                self.assertNotIn(TOKEN, str(event.details))
                self.assertNotIn("institution-A", str(event.details))

    def test_retry_binding_for_previously_enabled_mount(self):
        self.assertEqual(self.mount().status_code, 200)
        self.assertEqual(self.mount(version=1, retry=True).json()["code"], "toa.binding_unconfigured")
        raw = SecretStr(json.dumps({
            self.ids["tenant"]: {"institution_id": "institution-A", "service_bearer": TOKEN},
        }))
        with mock.patch.object(settings, "toa_tenant_bindings", raw), mock.patch.object(toa, "query_metrics") as query:
            query.return_value = {"scope": {"org_id": "institution-A", "team_id": "team-A"}, "months": []}
            self.assertEqual(self.mount(version=1, retry=True).json()["code"], "toa.binding_scope_invalid")
            self.assertEqual(self.view().json(), {"institution_id": None, "row_version": 1})
            query.return_value["scope"]["team_id"] = None
            self.assertEqual(self.mount(version=1, retry=True, email=ADMIN).status_code, 403)
            self.assertEqual(self.mount(version=0, retry=True).status_code, 409)
            self.assertTrue(self.mount(version=1, retry=True).json()["bound"])
            query.reset_mock()
            self.assertTrue(self.mount(version=2, retry=True).json()["bound"])
            query.assert_not_called()

    def test_invalid_deployment_binding_rolls_back_registration_and_hides_secret(self):
        with self.session_factory.begin() as db:
            db.execute(delete(RegisteredApp))
        with mock.patch.object(settings, "toa_tenant_bindings", SecretStr(TOKEN)):
            response = self.mount()
        self.assertEqual(response.json()["code"], "toa.binding_config_invalid")
        self.assertNotIn(TOKEN, response.text)
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(RegisteredApp)))
            self.assertIsNone(db.scalar(select(AppMount)))

    def test_bind_writes_tenant_encrypted_token_and_only_tenant_audit(self):
        self.assertEqual(self.mount().status_code, 200)
        response = self.bind()
        self.assertEqual(response.json(), {"institution_id": "institution-A", "row_version": 2})
        self.assertNotIn(TOKEN, response.text)
        self.assertNotIn(TOKEN, self.view(OPERATOR).text)
        path = f"/api/v1/platform/tenants/{self.ids['tenant']}/app-management/toa"
        platform = self.client.get(path, headers=self.login(PLATFORM))
        self.assertEqual(platform.json(), {"app_status": "active", "enabled": True, "bound": True, "row_version": 2})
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

    def test_disable_preserves_token_and_reenable_restores_access(self):
        self.mount()
        self.bind()
        self.assertEqual(self.mount(enabled=False, version=2).status_code, 200)
        self.assertEqual(self.view().status_code, 404)
        self.assertEqual(self.bind(version=3).status_code, 404)
        self.assertEqual(self.mount(version=3).status_code, 200)
        self.assertEqual(self.view().json()["institution_id"], "institution-A")
        self.assertEqual(self.bind(version=2).status_code, 409)
        with self.session_factory() as db:
            self.assertEqual(model_secrets.decrypt_secret(db, db.scalar(select(AppMount)).bearer_encrypted), TOKEN)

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

    def marketplace(self, action=None, version=0, *, tenant=None, email=PLATFORM, authorize=False, audit=False):
        path = f"/api/v1/platform/tenants/{tenant or self.ids['tenant']}/app-management/toa/marketplace"
        headers = self.login(email)
        if action is None:
            return self.client.get(path + ("/audit" if audit else ""), headers=headers)
        return self.client.post(
            path, headers=headers, json={"action": action, "row_version": version, "authorize": authorize},
        )

    def test_marketplace_catalog_permissions_and_coming_soon_enforced(self):
        base = "/api/v1/platform/marketplace"
        app_key = "wechat-official-account"
        with self.session_factory.begin() as db:
            db.add(RegisteredApp(app_key=app_key, name="WeChat", release_version="1.0"))
        self.assertEqual(self.client.get(base).status_code, 401)
        self.assertEqual(self.client.get(base, headers=self.login(ADMIN)).status_code, 403)
        headers = self.login(PLATFORM)
        catalog = self.client.get(base, headers=headers)
        result = {app["app_key"]: app for app in catalog.json()}
        self.assertEqual(set(result), {"toa", "devauto", app_key})
        self.assertEqual(result["toa"]["category"], "operations")
        self.assertEqual(result["devauto"]["availability"], "installable")
        self.assertEqual(result[app_key]["availability"], "coming_soon")
        self.assertEqual(result[app_key]["release_version"], "1.0")
        self.assertEqual(self.client.get(f"{base}/{app_key}", headers=headers).json(), result[app_key])
        self.assertEqual(self.client.get(f"{base}/missing", headers=headers).status_code, 404)
        path = f"/api/v1/platform/tenants/{self.ids['tenant']}/app-management/{app_key}/marketplace"
        refused = self.client.post(path, headers=headers, json={"action": "install", "row_version": 0, "authorize": True})
        self.assertEqual(refused.json()["code"], "marketplace.coming_soon")
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(AppMount).join(RegisteredApp).where(RegisteredApp.app_key == app_key)))

    def test_devauto_marketplace_install_checks_assignment_and_metrics_before_writing(self):
        tenant = UUID(self.ids["tenant"])
        base = "/api/v1/platform/tenants"
        suffix = "/app-management/devauto/marketplace"
        path = f"{base}/{tenant}{suffix}"
        payload = {"action": "install", "row_version": 0, "authorize": True}
        self.assertEqual(self.client.post(path, headers=self.login(ADMIN), json=payload).status_code, 403)
        headers = self.login(PLATFORM)
        self.assertEqual(self.client.post(path, headers=headers, json={**payload, "authorize": False}).status_code, 422)
        self.assertEqual(self.client.post(path, headers={}, json=payload).status_code, 403)
        self.assertEqual(self.client.post(f"{base}/{uuid4()}{suffix}", headers=headers, json=payload).status_code, 404)
        queue = QueueStatus(lane="primary", queued=0, running=1, done=1)
        snapshot = DevAutoSnapshot(
            tenant_id=tenant, observed_at=utc_now(), queues=[queue, queue], tasks=[],
            confirmations=None, confirmation_pending=None, stale_running=0,
        )
        with (
            mock.patch.object(settings, "devauto_tenant_id", tenant),
            mock.patch.object(settings, "devauto_snapshot_url", "http://devauto/snapshot"),
            mock.patch.object(devauto, "read_overview", side_effect=devauto.DevAutoUnavailable) as overview,
        ):
            foreign = self.client.post(f"{base}/{self.ids['other']}{suffix}", headers=headers, json=payload)
            self.assertEqual(foreign.json()["code"], "devauto.binding_unconfigured")
            overview.assert_not_called()
            self.assertEqual(self.client.post(path, headers=headers, json=payload).status_code, 503)
            overview.side_effect = None
            overview.return_value = snapshot
            self.assertEqual(self.client.post(path, headers=headers, json=payload).status_code, 502)
            self.assertFalse(self.client.get(path, headers=headers).json()["installed"])
            self.assertEqual(self.client.get(f"{path}/audit", headers=headers).json()["total"], 0)
            with mock.patch("zhideck.portal_service.feature_enabled", return_value=False):
                self.assertEqual(self.client.post(path, headers=headers, json=payload).json()["code"], "devauto.portal_disabled")
            snapshot.queues[1] = queue.model_copy(update={"lane": "secondary"})
            result = self.client.post(path, headers=headers, json=payload)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["checks"], ["portal", "binding", "metrics", "configuration"])
            self.assertTrue(result.json()["bound"])
            self.assertTrue(self.client.get(path, headers=headers).json()["installed"])
            self.assertFalse(self.client.get(f"{base}/{self.ids['other']}{suffix}", headers=headers).json()["enabled"])
            self.assertEqual(self.client.post(path, headers=headers, json=payload).status_code, 409)
        with self.session_factory() as db:
            events = db.scalars(select(AuditEvent).where(AuditEvent.action == "app_mount.installed")).all()
            self.assertCountEqual([event.tenant_id for event in events], [None, tenant])
            self.assertTrue(all(event.details["app_key"] == "devauto" for event in events))

    def test_marketplace_install_checks_metrics_before_mounting(self):
        app_path = f"/api/v1/platform/apps/{self.app_id}"
        update = self.client.put(
            app_path, headers=self.login(PLATFORM), json={"name": "ToA", "row_version": 1, "release_version": "1.2.3"},
        )
        self.assertEqual(update.status_code, 200, update.text)
        self.assertEqual(
            self.client.get("/api/v1/platform/marketplace/toa", headers=self.login(PLATFORM)).json()["release_version"],
            "1.2.3",
        )
        self.assertEqual(self.marketplace("install").status_code, 422)
        self.assertEqual(self.marketplace("install", authorize=True).json()["code"], "toa.binding_unconfigured")
        raw = SecretStr(json.dumps({
            self.ids["tenant"]: {"institution_id": "institution-A", "service_bearer": TOKEN},
        }))

        def metrics_check(institution, bearer, metric, _filters):
            self.assertEqual((institution, bearer), ("institution-A", TOKEN))
            if metric == "upsell-conversion":
                raise ApiError(502, "toa.upstream_error", "Upstream unavailable")
            return {"scope": {"org_id": institution}, "months": []}

        with mock.patch.object(settings, "toa_tenant_bindings", raw), mock.patch.object(
            toa, "query_metrics", side_effect=metrics_check,
        ) as check:
            self.assertEqual(self.marketplace("install", authorize=True).status_code, 502)
            self.assertEqual(self.view().status_code, 404)
            self.assertFalse(self.marketplace().json()["installed"])
            self.assertEqual(self.marketplace(audit=True).json()["total"], 0)
            check.side_effect = None
            check.return_value = {"scope": {"org_id": "institution-A"}, "months": []}
            result = self.marketplace("install", authorize=True)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(
                result.json(), {"app_status": "active", "installed": True, "enabled": True, "bound": True,
                                "row_version": 1, "can_enable": True, "release_version": "1.2.3",
                                "checks": ["portal", "binding", "metrics", "configuration"]},
            )
            self.assertEqual(check.call_count, 6)
        self.assertEqual(self.view().status_code, 200)
        self.assertEqual(self.marketplace("install", 1, authorize=True).status_code, 409)
        events = self.marketplace(audit=True).json()["items"]
        self.assertIn("app_mount.installed", [event["action"] for event in events])
        self.assertNotIn(TOKEN, str(events))

    def test_marketplace_manages_existing_mount_and_retains_uninstall_audit(self):
        self.mount()
        self.bind()
        self.mount(tenant=self.ids["other"])
        self.assertTrue(self.marketplace().json()["installed"])
        for action in ("enable", "disable", "uninstall", "retry_binding", "install"):
            self.assertEqual(self.marketplace(action, 2, email=ADMIN, authorize=True).status_code, 403)
            self.assertEqual(self.marketplace(action, 2, tenant=str(uuid4()), authorize=True).status_code, 404)
            self.assertEqual(self.marketplace(action, -1, authorize=True).status_code, 422)
        self.assertEqual(self.marketplace("uninstall", 2, tenant=self.ids["other"]).status_code, 409)
        self.assertEqual(self.marketplace("disable", 2).status_code, 200)
        self.assertEqual(self.view().status_code, 404)
        self.assertTrue(self.marketplace().json()["bound"])
        self.assertTrue(self.marketplace("enable", 3).json()["bound"])
        self.assertEqual(self.view().json()["institution_id"], "institution-A")
        self.assertEqual(self.marketplace("uninstall", 3).status_code, 409)
        result = self.marketplace("uninstall", 4)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(result.json()["installed"])
        self.assertFalse(result.json()["bound"])
        self.assertEqual(self.view().status_code, 404)
        self.assertEqual(self.marketplace("enable", 5).status_code, 404)
        self.assertTrue(self.marketplace(tenant=self.ids["other"]).json()["enabled"])
        self.assertEqual(self.marketplace(audit=True, email=ADMIN).status_code, 403)
        self.assertNotIn("app_mount.uninstalled", self.marketplace(audit=True, tenant=self.ids["other"]).text)
        self.assertIn("app_mount.uninstalled", self.marketplace(audit=True).text)
        with self.session_factory() as db:
            events = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "app_mount.uninstalled")))
            self.assertCountEqual([event.tenant_id for event in events], [UUID(self.ids["tenant"]), None])
            mount = db.scalar(select(AppMount).where(AppMount.tenant_id == UUID(self.ids["tenant"])))
            self.assertIsNone(mount.bearer_encrypted)
            self.assertIsNotNone(mount.uninstalled_at)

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
