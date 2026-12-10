"""T-203/BC-01-A: device licence quota, certificate issuing / revoking, handshake — success, validation, 403, cross-tenant 404."""

import base64
import threading
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

import test_assistants
from beework import device_service, device_task_service, rbac
from beework.api import device_channel
from beework.config import settings
from beework.models import AuditEvent, Membership, User
from beework.models.cross_end import CrossEndConfirmation
from beework.models.device_tasks import DeviceTask, WorkbenchDevice
from beework.models.devices import DeviceCA, DeviceCertificate
from beework.models.workbench_release import (
    WorkbenchHandshake,
    WorkbenchRelease,
    WorkbenchVersionPolicy,
)
from beework.schemas.device_tasks import TaskAction, TaskSubmitRequest
from beework.security import hash_password

PASSWORD = test_assistants.PASSWORD
ADMIN = "admin@example.com"
BUILDER = "builder@example.com"
VIEWER = "viewer@example.com"
OTHER_ADMIN = "other@example.com"
PLATFORM = "platform@example.com"
EMPLOYEE = "emp@example.com"
PROXY_TOKEN = "proxy-token-0123456789abcdef0123456789"  # what the TLS-terminating proxy shares with the API


def make_csr(key=None) -> str:
    key = key or ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "laptop")]))
        .sign(key, hashes.SHA256())
    )
    return csr.public_bytes(serialization.Encoding.PEM).decode()


def der_header(certificate: str) -> str:
    """What the proxy forwards for a client certificate: its DER, base64. Text that is no certificate is forwarded as it is."""
    if certificate.lstrip().startswith("-----BEGIN"):
        return base64.b64encode(x509.load_pem_x509_certificate(certificate.encode()).public_bytes(serialization.Encoding.DER)).decode()
    return base64.b64encode(certificate.encode()).decode()


def make_self_signed() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "rogue")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode()


class DeviceTests(test_assistants.AssistantTests):
    def setUp(self) -> None:
        super().setUp()
        patcher = mock.patch.object(settings, "device_proxy_token", PROXY_TOKEN)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tenant = UUID(self.ids["tenant"])
        self.other = UUID(self.ids["other"])
        with self.session_factory.begin() as db:
            db.add(User(email=PLATFORM, display_name="Platform", password_hash=hash_password(PASSWORD), is_platform_admin=True))
            employee = User(email=EMPLOYEE, display_name="Emp", password_hash=hash_password(PASSWORD))
            db.add(employee)
            db.flush()
            db.add(Membership(tenant_id=self.tenant, user_id=employee.id, organization_id=UUID(self.ids["root"]), role="employee"))

    # -- helpers --------------------------------------------------------------------------

    def call(self, method: str, path: str, email: str = ADMIN, body: dict | None = None, tenant: str | None = None, params=None):
        """Sign in as ``email`` and make one request (the client keeps a single cookie jar, so log in right before each call)."""
        headers = self.login(email, tenant)
        return self.client.request(method, f"/api/v1{path}", json=body, headers=headers, params=params)

    def uid(self, email: str) -> UUID:
        with self.session_factory() as db:
            return db.scalar(select(User.id).where(User.email == email))

    def set_license(self, tenant: UUID, limit: int, **extra):
        return self.call("PUT", f"/platform/tenants/{tenant}/device-license", PLATFORM, {"device_limit": limit, **extra})

    def issue(self, for_email: str = ADMIN, by: str = ADMIN, name: str = "MacBook", tenant: str | None = None, **extra):
        body = {"name": name, "user_id": str(self.uid(for_email)), "csr_pem": make_csr(), **extra}
        return self.call("POST", "/devices", by, body, tenant)

    def device_login(self, email: str = ADMIN, tenant: str | None = None, password=PASSWORD, **extra):
        """Sign in on the device domain (059 A01): no portal cookie is sent and none is kept."""
        self.client.cookies.clear()
        body = {"email": email, "password": password, "tenant_id": tenant or self.ids["tenant"], **extra}
        response = self.client.post("/api/v1/devices/login", json=body)
        self.client.cookies.clear()
        return response

    def handshake(self, certificate_pem: str | None, email: str = ADMIN, tenant: str | None = None, proxy_token: str | None = PROXY_TOKEN, body=None, ticket: str | None = None):
        """The handshake as the device sends it: the login ticket of the device domain as a bearer (no portal session, no CSRF cookie), and
        the certificate the proxy forwards after the mutual-TLS handshake (055 A01) with the proxy token; ``body`` is whatever the caller
        adds on its own, which must not count."""
        if ticket is None:
            login = self.device_login(email, tenant)
            self.assertEqual(login.status_code, 200, login.text)
            ticket = login.json()["login_ticket"]
        self.client.cookies.clear()
        headers = {"Authorization": f"Bearer {ticket}"}
        if proxy_token is not None:
            headers["X-Device-Proxy-Token"] = proxy_token
        if certificate_pem is not None:
            headers["X-Device-Cert"] = der_header(certificate_pem)
        response = self.client.post("/api/v1/devices/handshake", json={"client_version": "0.1.0", **(body or {})}, headers=headers)
        self.assertFalse(self.client.cookies, "the device handshake must not set or need any cookie")
        return response

    def report_disabled(self, certificate: dict, *, device_id: str | None = None, disabled_at: str | None = None, proxy_token=PROXY_TOKEN):
        return self.client.post(
            "/api/v1/device/disabled",
            json={"device_id": device_id or certificate["id"], "disabled_at": disabled_at or datetime.now(UTC).isoformat()},
            headers={"X-Device-Proxy-Token": proxy_token, "X-Device-Cert": der_header(certificate["certificate_pem"])},
        )

    def membership(self, email: str = ADMIN) -> Membership:
        with self.session_factory() as db:
            return db.scalar(select(Membership).where(Membership.tenant_id == self.tenant, Membership.user_id == self.uid(email)))

    def channel_headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def heartbeat(self, token: str):
        self.client.cookies.clear()
        return self.client.post("/api/v1/device/heartbeat", headers=self.channel_headers(token))

    def audits(self, action: str, **where) -> list[AuditEvent]:
        with self.session_factory() as db:
            return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action, *[getattr(AuditEvent, k) == v for k, v in where.items()])))

    def device_count(self, email: str = ADMIN, tenant: str | None = None) -> int:
        return self.call("GET", "/devices", email, tenant=tenant).json()["total"]

    # -- permission catalogue (待产品确认：devices:view/manage 仅 tenant_admin) ---------------------

    def test_device_permissions_only_tenant_admin(self) -> None:
        wanted = {"devices:view", "devices:manage"}
        self.assertEqual(wanted & rbac.permissions_for_role("tenant_admin"), wanted)
        for role in ("builder", "operator", "viewer", "auditor", "employee", "billing_admin"):
            self.assertFalse(wanted & rbac.permissions_for_role(role), role)
        self.assertEqual(rbac.validate_permissions({"devices": ["manage"]}), {"devices": ["manage"]})

    # -- AC-BC01A-1: issue -> handshake passes; over quota refused --------------------------------

    def test_device_issue_then_handshake_passes(self) -> None:
        self.assertEqual(self.set_license(self.tenant, 2).status_code, 200)
        issued = self.issue()
        self.assertEqual(issued.status_code, 201, issued.text)
        body = issued.json()
        self.assertEqual((body["status"], body["user_id"]), ("active", str(self.uid(ADMIN))))
        self.assertIn("BEGIN CERTIFICATE", body["certificate_pem"])
        self.assertNotIn("PRIVATE KEY", issued.text)

        shake = self.handshake(body["certificate_pem"])
        self.assertEqual(shake.status_code, 200, shake.text)
        self.assertEqual((shake.json()["device_id"], shake.json()["tenant_id"]), (body["id"], str(self.tenant)))
        self.assertEqual(self.handshake(body["certificate_pem"]).status_code, 200)

        self.assertEqual(len(self.audits("device.issued", tenant_id=self.tenant)), 1)
        self.assertEqual(self.audits("device.issued")[0].details["device_id"], body["id"])
        self.assertEqual(len(self.audits("device.activated")), 1)  # only the first handshake activates
        summary = self.call("GET", "/devices/license").json()
        self.assertEqual((summary["device_limit"], summary["active"], summary["remaining"]), (2, 1, 1))

    def test_device_certificate_is_signed_by_the_tenant_ca_and_the_key_is_sealed(self) -> None:
        self.set_license(self.tenant, 1)
        body = self.issue().json()
        cert = x509.load_pem_x509_certificate(body["certificate_pem"].encode())
        ca = x509.load_pem_x509_certificate(body["ca_certificate_pem"].encode())
        cert.verify_directly_issued_by(ca)
        self.assertEqual(
            list(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value), [ExtendedKeyUsageOID.CLIENT_AUTH],
        )
        self.assertFalse(cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertIn(body["id"], san.get_values_for_type(x509.UniformResourceIdentifier)[0])
        with self.session_factory() as db:
            stored = db.scalar(select(DeviceCA).where(DeviceCA.tenant_id == self.tenant))
            self.assertTrue(stored.encrypted_key.startswith("bw1."))
            self.assertNotIn("PRIVATE KEY", stored.encrypted_key)

    def test_device_license_exhausted_is_refused_and_changes_nothing(self) -> None:
        refused = self.issue()  # no licence row = quota 0
        self.assertEqual((refused.status_code, refused.json()["code"]), (409, "device.license_exhausted"))
        self.set_license(self.tenant, 1)
        first = self.issue()
        self.assertEqual(first.status_code, 201)
        second = self.issue(name="Second")
        self.assertEqual((second.status_code, second.json()["code"]), (409, "device.license_exhausted"))
        self.assertEqual(self.device_count(), 1)
        self.assertEqual(len(self.audits("device.issued")), 1)
        # a revoked device no longer counts against the quota
        self.assertEqual(self.call("POST", f"/devices/{first.json()['id']}/revoke", body={}).status_code, 200)
        self.assertEqual(self.issue(name="Third").status_code, 201)

    def test_device_lowering_the_quota_does_not_revoke_existing_devices(self) -> None:
        self.set_license(self.tenant, 1)
        body = self.issue().json()
        self.assertEqual(self.set_license(self.tenant, 0).status_code, 200)
        summary = self.call("GET", "/devices/license").json()
        self.assertEqual((summary["device_limit"], summary["active"], summary["remaining"]), (0, 1, 0))
        self.assertEqual(self.handshake(body["certificate_pem"]).status_code, 200)
        self.assertEqual(self.issue(name="More").status_code, 409)

    def test_device_issue_validation_failures(self) -> None:
        self.set_license(self.tenant, 5)
        bad_csr = self.call("POST", "/devices", ADMIN, {"name": "x", "user_id": str(self.uid(ADMIN)), "csr_pem": "not a csr"})
        self.assertEqual((bad_csr.status_code, bad_csr.json()["code"]), (400, "device.csr_invalid"))
        weak = self.issue_with_csr(make_csr(rsa.generate_private_key(public_exponent=65537, key_size=1024)))
        self.assertEqual((weak.status_code, weak.json()["code"]), (400, "device.csr_invalid"))
        blank = self.issue(name="   ")
        self.assertEqual((blank.status_code, blank.json()["code"]), (400, "validation.invalid_name"))
        self.assertEqual(self.issue(validity_days=0).status_code, 422)
        self.assertEqual(self.issue(validity_days=9999).status_code, 422)
        stranger = self.call("POST", "/devices", ADMIN, {"name": "x", "user_id": str(self.uid(OTHER_ADMIN)), "csr_pem": make_csr()})
        self.assertEqual(stranger.status_code, 404)  # a user of another tenant is not a member here
        unknown = self.call("POST", "/devices", ADMIN, {"name": "x", "user_id": str(uuid4()), "csr_pem": make_csr()})
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(self.device_count(), 0)
        self.assertEqual(self.audits("device.issued"), [])

    def issue_with_csr(self, csr_pem: str):
        return self.call("POST", "/devices", ADMIN, {"name": "x", "user_id": str(self.uid(ADMIN)), "csr_pem": csr_pem})

    def test_handshake_enforces_minimum_on_certified_device_before_issuing_token(self):
        self.set_license(self.tenant, 1)
        cert = self.issue().json()
        with self.session_factory.begin() as db:
            db.add(WorkbenchRelease(version="1.2.0", download_url="https://downloads.example.com/workbench.dmg"))
            db.add(WorkbenchVersionPolicy(scope="global", min_version="1.2.0"))
        bad = self.handshake(cert["certificate_pem"], body={"client_version": "not-semver"})
        self.assertEqual(bad.status_code, 422)
        old = self.handshake(cert["certificate_pem"])
        self.assertEqual(old.status_code, 200, old.text)
        self.assertEqual(old.json()["decision"], "upgrade_required")
        self.assertEqual(old.json()["min_version"], "1.2.0")
        self.assertNotIn("channel_token", old.json())
        self.assertEqual(self.audits("device.activated"), [])
        with self.session_factory() as db:
            self.assertIsNone(db.get(WorkbenchDevice, UUID(cert["id"])).token_hash)
        equal = self.handshake(cert["certificate_pem"], body={"client_version": "1.2.0"})
        self.assertEqual(equal.status_code, 200, equal.text)
        self.assertEqual(equal.json()["decision"], "allow")
        self.assertTrue(equal.json()["channel_token"])
        with self.session_factory() as db:
            rows = db.scalars(select(WorkbenchHandshake).where(WorkbenchHandshake.device_ref == cert["id"])).all()
            self.assertEqual({row.decision for row in rows}, {"upgrade_required", "allow"})

    def test_only_revoked_device_may_submit_its_own_receipt(self):
        self.set_license(self.tenant, 1)
        cert = self.issue().json()
        self.set_license(self.other, 1)
        other_cert = self.issue(for_email=OTHER_ADMIN, by=OTHER_ADMIN, tenant=str(self.other)).json()
        self.assertEqual(self.report_disabled(cert, disabled_at="invalid").status_code, 422)
        self.assertEqual(self.report_disabled(cert, proxy_token="untrusted").status_code, 401)
        self.assertEqual(self.report_disabled(cert).status_code, 403)
        self.assertEqual(self.report_disabled(cert, device_id=other_cert["id"]).status_code, 404)
        self.assertEqual(self.audits("device.disabled_reported"), [])

    # -- AC-BC01A-2 (3.3 M3/M6): revoke -> old certificate refused ----------------------------------

    def test_legacy_handshake_timestamp_does_not_swallow_the_first_ui_receipt(self):
        self.set_license(self.tenant, 1)
        cert = self.issue().json()
        device_id = UUID(cert["id"])
        self.assertEqual(self.call("POST", f"/devices/{device_id}/revoke", body={}).status_code, 200)
        legacy_timestamp = datetime.now(UTC) - timedelta(seconds=2)
        with self.session_factory.begin() as db:
            db.get(DeviceCertificate, device_id).disabled_reported_at = legacy_timestamp
        shown_at = datetime.now(UTC).isoformat()
        self.assertEqual(self.report_disabled(cert, disabled_at=shown_at).status_code, 204)
        self.assertEqual(self.report_disabled(cert).status_code, 204)
        receipt, = self.audits("device.disabled_reported")
        self.assertEqual(receipt.details["client_disabled_at"], shown_at)
        self.assertGreater(datetime.fromisoformat(receipt.details["received_at"]), legacy_timestamp)
        self.assertEqual(receipt.details["revoked_at"], self.audits("device.revoked")[0].details["revoked_at"])

    def test_device_revoke_refuses_the_old_certificate(self) -> None:
        self.set_license(self.tenant, 2)
        body = self.issue().json()
        self.assertEqual(self.handshake(body["certificate_pem"]).status_code, 200)

        revoked = self.call("POST", f"/devices/{body['id']}/revoke", body={"reason": "lost laptop"})
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual((revoked.json()["status"], revoked.json()["revoke_reason"]), ("revoked", "lost laptop"))
        self.assertIsNotNone(revoked.json()["revoked_at"])
        events = self.audits("device.revoked")
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0].details["device_id"], events[0].details["reason"]), (body["id"], "lost laptop"))

        refused = self.handshake(body["certificate_pem"])
        self.assertEqual((refused.status_code, refused.json()["code"]), (401, "device.revoked"))
        self.assertIsNone(self.call("GET", f"/devices/{body['id']}").json()["disabled_reported_at"])
        self.assertEqual(self.report_disabled(body).status_code, 204)
        reported = self.call("GET", f"/devices/{body['id']}").json()["disabled_reported_at"]
        self.assertIsNotNone(reported)
        self.assertEqual(self.report_disabled(body).status_code, 204)
        self.assertEqual(len(self.audits("device.disabled_reported")), 1)
        self.handshake(body["certificate_pem"])
        self.assertEqual(self.call("GET", f"/devices/{body['id']}").json()["disabled_reported_at"], reported)
        rejected = self.audits("device.handshake_rejected", result="failure")
        self.assertEqual({event.details["code"] for event in rejected}, {"device.revoked"})

        again = self.call("POST", f"/devices/{body['id']}/revoke", body={})
        self.assertEqual((again.status_code, again.json()["code"]), (409, "device.already_revoked"))
        self.assertEqual(len(self.audits("device.revoked")), 1)
        self.assertEqual(self.call("POST", f"/devices/{uuid4()}/revoke", body={}).status_code, 404)

    # -- AC-WB01-2: double authentication ------------------------------------------------------------

    def test_device_handshake_is_bound_to_the_user_and_the_issuing_ca(self) -> None:
        self.set_license(self.tenant, 3)
        for_builder = self.issue(for_email=BUILDER).json()
        mismatch = self.handshake(for_builder["certificate_pem"], ADMIN)
        self.assertEqual((mismatch.status_code, mismatch.json()["code"]), (403, "device.user_mismatch"))
        self.assertEqual(self.handshake(for_builder["certificate_pem"], BUILDER).status_code, 200)

        garbage = self.handshake("not a certificate")
        self.assertEqual((garbage.status_code, garbage.json()["code"]), (401, "device.cert_invalid"))
        rogue = self.handshake(make_self_signed())
        self.assertEqual((rogue.status_code, rogue.json()["code"]), (401, "device.cert_unknown"))
        codes = {event.details["code"] for event in self.audits("device.handshake_rejected")}
        self.assertEqual(codes, {"device.user_mismatch", "device.cert_invalid", "device.cert_unknown"})

        # a portal-only employee is exactly who uses a Workbench: handshake is allowed, management is not
        for_employee = self.issue(for_email=EMPLOYEE).json()
        self.assertEqual(self.handshake(for_employee["certificate_pem"], EMPLOYEE).status_code, 200)

    # -- AC-BC01A-3: 403 / 404 / 401 ----------------------------------------------------------------

    def test_device_management_without_permission_is_403(self) -> None:
        self.set_license(self.tenant, 2)
        body = self.issue().json()
        for email in (BUILDER, VIEWER, EMPLOYEE):
            attempts = [
                self.issue(by=email, name="nope"),
                self.call("GET", "/devices", email),
                self.call("GET", "/devices/license", email),
                self.call("GET", f"/devices/{body['id']}", email),
                self.call("POST", f"/devices/{body['id']}/revoke", email, {}),
            ]
            self.assertEqual([r.status_code for r in attempts], [403] * 5, email)
        self.assertEqual(self.call("GET", f"/devices/{body['id']}").json()["status"], "active")
        self.assertEqual(self.device_count(), 1)
        self.assertEqual(len(self.audits("device.issued")), 1)
        self.assertEqual(self.audits("device.revoked"), [])
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/v1/devices", headers={"X-Tenant-ID": str(self.tenant)}).status_code, 401)

    def test_device_cross_tenant_is_404_and_changes_nothing(self) -> None:
        self.set_license(self.tenant, 1)
        self.set_license(self.other, 1)
        body = self.issue().json()
        other = str(self.other)
        self.assertEqual(self.call("GET", f"/devices/{body['id']}", OTHER_ADMIN, tenant=other).status_code, 404)
        self.assertEqual(self.call("POST", f"/devices/{body['id']}/revoke", OTHER_ADMIN, {}, other).status_code, 404)
        self.assertEqual(self.device_count(OTHER_ADMIN, other), 0)
        into_a = self.call("POST", "/devices", OTHER_ADMIN, {"name": "x", "user_id": str(self.uid(ADMIN)), "csr_pem": make_csr()}, other)
        self.assertEqual(into_a.status_code, 404)  # tenant A's user cannot receive a device in tenant B
        self.assertEqual(self.handshake(body["certificate_pem"], OTHER_ADMIN, other).status_code, 404)
        self.assertEqual(self.call("GET", "/devices", OTHER_ADMIN, tenant=str(self.tenant)).status_code, 404)  # not a member of A
        self.assertEqual(self.call("GET", f"/devices/{body['id']}").json()["status"], "active")
        self.assertEqual(self.audits("device.revoked"), [])
        self.assertEqual(len(self.audits("device.issued")), 1)
        # tenant B can issue its own, and the two certificate authorities are different
        own = self.issue(for_email=OTHER_ADMIN, by=OTHER_ADMIN, tenant=other)
        self.assertEqual(own.status_code, 201, own.text)
        self.assertNotEqual(own.json()["ca_certificate_pem"], body["ca_certificate_pem"])

    def test_device_list_filters_and_pagination(self) -> None:
        self.set_license(self.tenant, 2)
        first, second = self.issue(name="One").json(), self.issue(name="Two").json()
        self.call("POST", f"/devices/{first['id']}/revoke", body={})
        self.assertEqual(self.call("GET", "/devices", params={"status": "revoked"}).json()["total"], 1)
        active = self.call("GET", "/devices", params={"status": "active"}).json()
        self.assertEqual([item["id"] for item in active["items"]], [second["id"]])
        self.assertNotIn("cert_pem", active["items"][0])
        self.assertEqual(self.call("GET", "/devices", params={"limit": 101}).status_code, 422)
        self.assertEqual(self.call("GET", "/devices", params={"status": "bogus"}).status_code, 422)
        beyond = self.call("GET", "/devices", params={"offset": 50}).json()
        self.assertEqual((beyond["items"], beyond["total"]), ([], 2))

    # -- platform side: the licence quota is set by management tier L1 -------------------------------

    def test_device_license_is_set_by_the_platform_only(self) -> None:
        path = f"/platform/tenants/{self.tenant}/device-license"
        self.assertEqual(self.call("PUT", path, ADMIN, {"device_limit": 9}).status_code, 403)  # a tenant admin cannot raise it
        self.assertEqual(self.call("GET", path, ADMIN).status_code, 403)
        self.assertEqual(self.call("PUT", f"/platform/tenants/{uuid4()}/device-license", PLATFORM, {"device_limit": 1}).status_code, 404)
        self.assertEqual(self.call("PUT", path, PLATFORM, {"device_limit": -1}).status_code, 422)
        self.assertEqual(self.audits("device_license.updated"), [])

        created = self.call("PUT", path, PLATFORM, {"device_limit": 5})
        self.assertEqual((created.status_code, created.json()["device_limit"], created.json()["row_version"]), (200, 5, 1))
        stale_create = self.call("PUT", path, PLATFORM, {"device_limit": 6, "row_version": 0})
        self.assertEqual(stale_create.status_code, 409, stale_create.text)
        stale = self.call("PUT", path, PLATFORM, {"device_limit": 6, "row_version": 7})
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "conflict.stale"))
        updated = self.call("PUT", path, PLATFORM, {"device_limit": 6, "row_version": 1})
        self.assertEqual((updated.status_code, updated.json()["row_version"]), (200, 2))
        self.assertEqual(self.call("GET", path, PLATFORM).json()["device_limit"], 6)
        self.assertEqual(self.call("GET", "/devices/license").json()["device_limit"], 6)
        # audited in the tenant's own trail and in the platform trail
        self.assertEqual(len(self.audits("device_license.updated", tenant_id=self.tenant)), 2)
        self.assertEqual(len(self.audits("device_license.updated", tenant_id=None)), 2)
        self.assertEqual(self.audits("device_license.updated", tenant_id=self.tenant)[0].details["previous_limit"], "0")

    # -- 055 A01: the device proves it holds the private key (mutual TLS), a PEM in the body proves nothing ----------

    def test_handshake_takes_no_certificate_from_the_request_body(self) -> None:
        self.set_license(self.tenant, 1)
        body = self.issue().json()
        pem = body["certificate_pem"]  # a certificate is public: whoever has seen it can paste it
        pasted = self.handshake(None, body={"certificate_pem": pem})
        self.assertEqual((pasted.status_code, pasted.json()["code"]), (401, "device.client_cert_missing"))
        no_proxy = self.handshake(None, proxy_token=None, body={"certificate_pem": pem})
        self.assertEqual((no_proxy.status_code, no_proxy.json()["code"]), (401, "device.proxy_untrusted"))
        direct = self.handshake(pem, proxy_token=None)  # a client that sets the certificate header itself, without the proxy token
        self.assertEqual((direct.status_code, direct.json()["code"]), (401, "device.proxy_untrusted"))
        wrong = self.handshake(pem, proxy_token="x" * 40)
        self.assertEqual((wrong.status_code, wrong.json()["code"]), (401, "device.proxy_untrusted"))
        self.assertEqual(self.audits("device.activated"), [])
        self.assertIsNone(self.call("GET", f"/devices/{body['id']}").json()["last_handshake_at"])
        self.assertEqual(
            {e.details["code"] for e in self.audits("device.handshake_rejected")}, {"device.client_cert_missing", "device.proxy_untrusted"},
        )
        with self.session_factory() as db:  # no channel token was handed out
            self.assertIsNone(db.get(WorkbenchDevice, UUID(body["id"])).token_hash)
        ok = self.handshake(pem)
        self.assertEqual(ok.status_code, 200, ok.text)

    def test_handshake_is_off_until_the_proxy_token_is_configured(self) -> None:
        self.set_license(self.tenant, 1)
        pem = self.issue().json()["certificate_pem"]
        with mock.patch.object(settings, "device_proxy_token", ""):
            off = self.handshake(pem, proxy_token="")
            self.assertEqual((off.status_code, off.json()["code"]), (503, "device.mtls_not_configured"))
            self.assertEqual(self.handshake(pem).status_code, 503)  # not even with the old token
        self.assertEqual(self.audits("device.activated"), [])

    # -- 055 A02: revoking the certificate revokes the task channel (3.3 M3) -----------------------------------------

    def allow_delete_policy(self):
        document = {
            "allowed_directories": ["/work"], "allowed_actions": ["file.delete"],
            "max_confirm_level": "L2", "offline_allowed": False,
        }
        ceiling = self.call("PUT", f"/platform/workbench/policy-ceilings/{self.tenant}", PLATFORM, {"document": document})
        self.assertEqual(ceiling.status_code, 200, ceiling.text)
        enterprise = self.call("PUT", "/workbench/policy", body={"document": document})
        self.assertEqual(enterprise.status_code, 200, enterprise.text)

    def submit_task_for(self, device_id: UUID, key: str = "revoke-task-0001") -> UUID:
        with self.session_factory.begin() as db:
            membership = db.scalar(select(Membership).where(Membership.tenant_id == self.tenant, Membership.user_id == self.uid(ADMIN)))
            task, _ = device_task_service.submit_task(db, membership, TaskSubmitRequest(
                device_id=device_id, action=TaskAction(kind="file.delete", params={"path": "/work/sample.txt"}), confirm_level="L2",
                idempotency_key=key,
            ))
            return task.id

    def test_workbench_device_confirmation_is_bound_to_task_and_reaches_merged_audit(self):
        self.allow_delete_policy()
        self.set_license(self.tenant, 2)
        cert = self.issue().json()
        other_device = self.issue(name="second").json()
        device_id = UUID(cert["id"])
        token = self.handshake(cert["certificate_pem"]).json()["channel_token"]
        foreign = self.handshake(other_device["certificate_pem"]).json()["channel_token"]
        self.set_license(self.other, 1)
        foreign_cert = self.issue(for_email=OTHER_ADMIN, by=OTHER_ADMIN, tenant=str(self.other)).json()
        foreign_tenant = self.handshake(foreign_cert["certificate_pem"], email=OTHER_ADMIN, tenant=str(self.other)).json()["channel_token"]
        headers = self.channel_headers(token)
        task_id = self.submit_task_for(device_id)
        path = f"/api/v1/device/tasks/{task_id}"
        action = {"kind": "file.delete", "params": {"path": "/work/sample.txt"}}
        payload = {"attempt": 1, "action": action}

        self.assertEqual(self.client.post(f"{path}/confirmation", json=payload).status_code, 401)
        self.assertEqual(self.client.post(f"{path}/confirmation", headers=headers, json={**payload, "attempt": 0}).status_code, 422)
        self.assertEqual(self.client.post(f"{path}/confirmation", headers=self.channel_headers(foreign), json=payload).status_code, 404)
        self.assertEqual(self.client.post(f"{path}/confirmation", headers=self.channel_headers(foreign_tenant), json=payload).status_code, 404)
        self.assertEqual(self.client.post(f"/api/v1/device/tasks/{uuid4()}/confirmation", headers=headers, json=payload).status_code, 404)
        pull = self.client.get("/api/v1/device/tasks/pending", headers=headers)
        self.assertEqual(pull.json()["items"][0]["task_id"], str(task_id))
        pending = self.client.post(f"{path}/confirmation", headers=headers, json=payload)
        self.assertEqual(pending.status_code, 200, pending.text)
        self.assertEqual(pending.json()["status"], "pending")
        confirmation_id = pending.json()["confirmation_id"]

        def event(seq, kind, **extra):
            return self.client.post(f"{path}/events", headers=headers, json={"attempt": 1, "seq": seq, "type": kind, **extra})

        self.assertEqual(event(1, "confirmation_required", payload={"confirmation_id": confirmation_id}).status_code, 200)
        approval = self.call("POST", f"/cross-end/confirmations/{confirmation_id}/decision", body={"decision": "approve", "source": "portal"})
        self.assertEqual(approval.status_code, 200, approval.text)
        self.client.cookies.clear()
        changed = {**payload, "action": {**action, "params": {"path": "other.txt"}}}
        self.assertEqual(self.client.post(f"{path}/confirmation", headers=headers, json=changed).status_code, 409)
        approved = self.client.post(f"{path}/confirmation", headers=headers, json=payload)
        self.assertEqual(approved.json(), {"status": "approved", "confirmation_id": confirmation_id})

        self.assertEqual(event(2, "started").status_code, 200)
        result = {"outcome": "success", "payload": {"evidence": "fixture"}}
        ack = event(3, "result", **result)
        self.assertEqual(ack.status_code, 200, ack.text)
        self.assertEqual(event(3, "result", **result).json(), ack.json())
        merged = self.call("GET", f"/cross-end/tasks/{task_id}/audit")
        self.assertEqual(merged.status_code, 200, merged.text)
        self.assertEqual(merged.json()["correlation_id"], str(task_id))
        stages = [entry["stage"] for entry in merged.json()["items"]]
        self.assertIn("confirmation_requested", stages)
        self.assertEqual(sum(entry["action"] == "device_task.result_recorded" for entry in merged.json()["items"]), 1)

    def test_workbench_device_confirmation_denied_by_effective_policy(self):
        self.set_license(self.tenant, 1)
        cert = self.issue().json()
        token = self.handshake(cert["certificate_pem"]).json()["channel_token"]
        device_id = UUID(cert["id"])
        task_id = self.submit_task_for(device_id)
        refusal = self.client.post(
            f"/api/v1/device/tasks/{task_id}/confirmation",
            headers=self.channel_headers(token),
            json={"attempt": 1, "action": {"kind": "file.delete", "params": {"path": "/work/sample.txt"}}},
        )
        self.assertEqual((refusal.status_code, refusal.json()["code"]), (403, "device_task.policy_denied"))
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(CrossEndConfirmation).where(CrossEndConfirmation.task_id == task_id)))
        audit = self.call("GET", f"/cross-end/tasks/{task_id}/audit").json()["items"]
        self.assertTrue(any(entry["stage"] == "confirmation_request_rejected" for entry in audit))

    def test_device_revoke_cuts_the_device_off_the_task_channel(self) -> None:
        self.set_license(self.tenant, 2)
        body = self.issue().json()
        device_id = UUID(body["id"])
        with self.session_factory() as db:  # issuing registered the device on the task channel, without a token
            channel = db.get(WorkbenchDevice, device_id)
            self.assertEqual((channel.status, channel.token_hash, channel.user_id), ("active", None, self.uid(ADMIN)))
        self.assertEqual(self.heartbeat("bwd_not-a-token").status_code, 401)
        shake = self.handshake(body["certificate_pem"])
        self.assertEqual(shake.status_code, 200, shake.text)
        token = shake.json()["channel_token"]
        self.assertEqual(self.heartbeat(token).status_code, 200)
        task_id = self.submit_task_for(device_id)
        confirmation = CrossEndConfirmation(
            id=uuid4(), tenant_id=self.tenant, user_id=self.uid(ADMIN), device_id=device_id, task_id=task_id, attempt=1,
            action_kind="file.delete", action_digest="0" * 64, summary="delete", confirm_level="L2", status="pending",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        with self.session_factory.begin() as db:
            db.add(confirmation)

        self.assertEqual(self.call("POST", f"/devices/{body['id']}/revoke", body={"reason": "lost"}).status_code, 200)

        refused = self.heartbeat(token)  # M3: the old channel token is refused at once
        self.assertEqual((refused.status_code, refused.json()["code"]), (401, "device.unauthorized"))
        self.assertEqual(self.handshake(body["certificate_pem"]).status_code, 401)
        with self.session_factory() as db:
            channel = db.get(WorkbenchDevice, device_id)
            self.assertEqual((channel.status, channel.token_hash), ("revoked", None))
            self.assertEqual(db.get(DeviceTask, task_id).status, "cancelled")  # the queued task is never delivered
            self.assertEqual(db.get(CrossEndConfirmation, confirmation.id).status, "revoked")
        details = self.audits("device.revoked")[0].details
        self.assertEqual((details["tasks_closed"], details["confirmations_revoked"]), ("1", "1"))
        self.assertEqual(len(self.audits("device_task.device_revoked")), 1)
        self.assertTrue(self.audits("device_task.cancelled"))

    def test_a_new_handshake_replaces_the_channel_token(self) -> None:
        self.set_license(self.tenant, 1)
        pem = self.issue().json()["certificate_pem"]
        first = self.handshake(pem).json()["channel_token"]
        second = self.handshake(pem).json()["channel_token"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.heartbeat(first).status_code, 401)
        self.assertEqual(self.heartbeat(second).status_code, 200)

    def test_a_revoked_device_never_gets_a_channel_token_even_with_a_valid_certificate_header(self) -> None:
        self.set_license(self.tenant, 1)
        body = self.issue().json()
        self.call("POST", f"/devices/{body['id']}/revoke", body={})
        refused = self.handshake(body["certificate_pem"])
        self.assertEqual((refused.status_code, refused.json()["code"]), (401, "device.revoked"))
        self.assertNotIn("channel_token", refused.text)

    # -- 059 A01: the device domain has its own sign-in identity; the handshake needs no portal session or CSRF cookie --------

    def test_handshake_needs_the_device_login_not_the_portal_session(self) -> None:
        self.set_license(self.tenant, 1)
        pem = self.issue().json()["certificate_pem"]
        portal = self.login(ADMIN)  # a portal session with its CSRF cookie, exactly what the device domain never receives
        self.assertTrue(self.client.cookies.get("beework_session") and self.client.cookies.get("beework_csrf"))
        session_token = self.client.cookies.get("beework_session")
        portal["X-Device-Proxy-Token"], portal["X-Device-Cert"] = PROXY_TOKEN, der_header(pem)
        refused = self.client.post("/api/v1/devices/handshake", headers=portal)  # the portal session is no identity here
        self.assertEqual((refused.status_code, refused.json()["code"]), (401, "device.login_required"))
        as_bearer = self.handshake(pem, ticket=session_token)  # nor is the portal session token presented as a ticket
        self.assertEqual((as_bearer.status_code, as_bearer.json()["code"]), (401, "device.login_required"))
        self.assertEqual(self.audits("device.activated"), [])
        ok = self.handshake(pem)  # the device domain flow: login, then handshake, with no cookie at all
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["user_id"], str(self.uid(ADMIN)))
        self.assertEqual(len(self.audits("device.login")), 1)  # only the real device-domain flow signed in; the two refused tries never did

    def test_device_login_failures_and_ticket_validity(self) -> None:
        self.set_license(self.tenant, 1)
        pem = self.issue().json()["certificate_pem"]
        wrong = self.device_login(password="wrong password")
        self.assertEqual((wrong.status_code, wrong.json()["code"]), (401, "device.login_failed"))
        self.assertEqual(self.device_login("nobody@example.com").status_code, 401)
        self.assertNotIn("set-cookie", wrong.headers)
        outsider = self.device_login(ADMIN, str(self.other))  # a workspace the user does not belong to
        self.assertEqual(outsider.status_code, 403)
        with mock.patch("beework.login_policy.has_mfa", return_value=True):  # two-step account: the code is required
            need_code = self.device_login()
        self.assertEqual((need_code.status_code, need_code.json()["code"]), (401, "device.mfa_required"))
        for bad in (None, "", "not-a-jwt"):
            r = self.client.post("/api/v1/devices/handshake", headers={"Authorization": f"Bearer {bad}"} if bad else {})
            self.assertEqual((r.status_code, r.json()["code"]), (401, "device.login_required"))
        with mock.patch.object(device_service, "LOGIN_TICKET_MINUTES", -1):  # a ticket that is already out of date
            expired = self.device_login().json()["login_ticket"]
        late = self.handshake(pem, ticket=expired)
        self.assertEqual((late.status_code, late.json()["code"]), (401, "device.login_required"))
        with self.session_factory.begin() as db:  # an account switched off after login loses the ticket
            ticket = self.device_login().json()["login_ticket"]
            db.get(User, self.uid(ADMIN)).is_active = False
        gone = self.handshake(pem, ticket=ticket)
        self.assertEqual((gone.status_code, gone.json()["code"]), (401, "device.login_required"))
        self.assertEqual(self.audits("device.activated"), [])

    # -- 059 A02 / 055 M3, M6: revocation commit -> handshake refused, with the timing as evidence ------------------------------

    def test_after_the_revocation_commit_the_handshake_is_refused_and_timed(self) -> None:
        self.set_license(self.tenant, 1)
        body = self.issue().json()
        device_id = UUID(body["id"])
        token = self.handshake(body["certificate_pem"]).json()["channel_token"]
        self.assertEqual(self.heartbeat(token).status_code, 200)
        self.assertEqual(self.call("POST", f"/devices/{body['id']}/revoke", body={"reason": "lost"}).status_code, 200)
        committed = datetime.now(UTC)
        refused = self.handshake(body["certificate_pem"])
        answered = datetime.now(UTC)
        self.assertEqual((refused.status_code, refused.json()["code"]), (401, "device.revoked"))
        self.assertNotIn("channel_token", refused.text)
        # M3: the old token is refused on the task API and on the config / task pull
        self.assertEqual(self.heartbeat(token).status_code, 401)
        self.client.cookies.clear()
        pull = self.client.get("/api/v1/device/tasks/pending", headers=self.channel_headers(token))
        self.assertEqual((pull.status_code, pull.json()["code"]), (401, "device.unauthorized"))
        with self.session_factory() as db:
            channel = db.get(WorkbenchDevice, device_id)
            self.assertEqual((channel.status, channel.token_hash), ("revoked", None))
            cert = db.get(DeviceCertificate, device_id)
            self.assertIsNone(cert.disabled_reported_at)
            revoked_at = device_service.aware(cert.revoked_at)
        reported_at = device_service.aware(self.audits("device.handshake_rejected", result="failure")[-1].created_at)
        # M6: measure server refusal independently of the desktop's receipt.
        stop_issuing = (reported_at - revoked_at).total_seconds()
        print(f"M6 evidence: revoked_at={revoked_at.isoformat()} first_refused_at={reported_at.isoformat()} stop_issuing={stop_issuing:.3f}s (P-01a <= 5s)")
        self.assertGreaterEqual(reported_at, revoked_at)
        self.assertLessEqual(stop_issuing, 5.0)
        self.assertLessEqual((answered - committed).total_seconds(), 5.0)
        self.assertEqual(self.audits("device.revoked")[0].details["revoked_at"], revoked_at.isoformat())

    # -- 064 A02 / 055 M3, M6: every device route refuses the old token; the open channel is closed and audited with the times --------------

    def test_m3_every_device_route_refuses_the_old_token_after_the_revocation_commit(self) -> None:
        self.set_license(self.tenant, 1)
        body = self.issue().json()
        token = self.handshake(body["certificate_pem"]).json()["channel_token"]
        task_id = self.submit_task_for(UUID(body["id"]))
        self.assertEqual(self.client.get("/api/v1/device/tasks/pending", headers=self.channel_headers(token)).status_code, 200)
        self.assertEqual(self.call("POST", f"/devices/{body['id']}/revoke", body={"reason": "lost"}).status_code, 200)
        self.client.cookies.clear()
        headers = self.channel_headers(token)
        event = {"attempt": 1, "seq": 1, "type": "started"}
        pulls = {
            "heartbeat": self.client.post("/api/v1/device/heartbeat", headers=headers),
            "tasks/pending": self.client.get("/api/v1/device/tasks/pending", headers=headers),
            "tasks/pending?after_seq": self.client.get("/api/v1/device/tasks/pending", params={"after_seq": 0, "limit": 100}, headers=headers),
            "tasks/{id}/events": self.client.post(f"/api/v1/device/tasks/{task_id}/events", json=event, headers=headers),
        }
        for route, response in pulls.items():
            self.assertEqual((response.status_code, response.json()["code"]), (401, "device.unauthorized"), route)
            self.assertNotIn("task_id", response.text, route)  # nothing about the task leaks to the revoked device
        with self.assertRaises(WebSocketDisconnect):  # the channel is refused at its handshake too
            with self.client.websocket_connect("/api/v1/device/channel", headers=headers):
                pass

    def test_m6_an_open_channel_is_closed_and_audited_with_the_revocation_and_close_times(self) -> None:
        self.set_license(self.tenant, 1)
        body = self.issue().json()
        device_id = UUID(body["id"])
        token = self.handshake(body["certificate_pem"]).json()["channel_token"]
        # Establish the admin session before the channel starts using the SQLite fixture.
        admin_headers = self.login(ADMIN)
        finished = threading.Event()

        async def watched_channel(scope, receive, send):
            try:
                await test_assistants.app(scope, receive, send)
            finally:
                finished.set()

        # As in settled_channel, use a separate client and wait for ASGI cleanup before Starlette cancels the task.
        channel_client = TestClient(watched_channel)
        with mock.patch.object(device_channel, "PUSH_POLL_SECONDS", 0.05):
            with channel_client.websocket_connect("/api/v1/device/channel", headers=self.channel_headers(token)) as ws:
                try:
                    ws.send_json({"type": "sync", "last_ack_seq": 0})
                    self.assertEqual(ws.receive_json()["type"], "sync.complete")
                    response = self.client.post(
                        f"/api/v1/devices/{device_id}/revoke", json={"reason": "lost"}, headers=admin_headers
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    with self.assertRaises(WebSocketDisconnect) as closed:
                        ws.receive_json()
                    observed = datetime.now(UTC)
                finally:
                    ws.close()
                    self.assertTrue(finished.wait(10), "the channel did not finish after the device disconnected")
        self.assertEqual(closed.exception.code, 4401)
        with self.session_factory() as db:
            revoked_at = device_service.aware(db.get(DeviceCertificate, device_id).revoked_at)
        stop_seconds = (observed - revoked_at).total_seconds()
        # M6 (server side of P-01a): the revocation time, the time the open channel was closed, both archived on the audit trail
        closed_events = self.audits("device_task.channel_closed")
        self.assertEqual(len(closed_events), 1, "the close is audited exactly once")
        details = closed_events[0].details
        self.assertEqual((details["device_id"], details["cause"]), (str(device_id), "device_revoked"))
        self.assertEqual(details["revoked_at"], revoked_at.isoformat())
        closed_at = datetime.fromisoformat(details["closed_at"])
        self.assertGreaterEqual(closed_at, revoked_at)
        self.assertLessEqual(float(details["stop_seconds"]), 5.0)  # P-01a
        self.assertLessEqual(stop_seconds, 5.0)
        self.assertLessEqual(abs((closed_at - revoked_at).total_seconds() - float(details["stop_seconds"])), 0.001)
        # the associated audit records of the same revocation carry the same device and the same revocation time
        self.assertEqual(self.audits("device.revoked")[0].details["revoked_at"], revoked_at.isoformat())
        self.assertEqual(self.audits("device_task.device_revoked")[0].details["device_id"], str(device_id))
        self.assertEqual(self.handshake(body["certificate_pem"]).status_code, 401)
        self.assertEqual(self.report_disabled(body, disabled_at=observed.isoformat()).status_code, 204)
        receipt, = self.audits("device.disabled_reported")
        self.assertEqual(receipt.details["device_id"], str(device_id))
        self.assertEqual(receipt.details["revoked_at"], revoked_at.isoformat())
        self.assertEqual(receipt.details["client_disabled_at"], observed.isoformat())
        reported_at = datetime.fromisoformat(receipt.details["received_at"])
        rejected = [e for e in self.audits("device.handshake_rejected") if e.details.get("device_id") == str(device_id)]
        self.assertTrue(rejected and rejected[-1].details["code"] == "device.revoked")
        print(
            f"M6 evidence: revoked_at={revoked_at.isoformat()} channel_closed_at={closed_at.isoformat()} "
            f"stop_seconds={details['stop_seconds']} (P-01a <= 5s) client_receipt_received_at={reported_at.isoformat()}"
        )
        self.assertGreaterEqual(reported_at, revoked_at)



if __name__ == "__main__":
    unittest.main()
