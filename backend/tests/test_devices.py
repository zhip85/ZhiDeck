"""T-203/BC-01-A: device licence quota, certificate issuing / revoking, handshake — success, validation, 403, cross-tenant 404."""

import unittest
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from sqlalchemy import select

import test_assistants
from beework import rbac
from beework.models import AuditEvent, Membership, User
from beework.models.devices import DeviceCA
from beework.security import hash_password

PASSWORD = test_assistants.PASSWORD
ADMIN = "admin@example.com"
BUILDER = "builder@example.com"
VIEWER = "viewer@example.com"
OTHER_ADMIN = "other@example.com"
PLATFORM = "platform@example.com"
EMPLOYEE = "emp@example.com"


def make_csr(key=None) -> str:
    key = key or ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "laptop")]))
        .sign(key, hashes.SHA256())
    )
    return csr.public_bytes(serialization.Encoding.PEM).decode()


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

    def handshake(self, certificate_pem: str, email: str = ADMIN, tenant: str | None = None):
        return self.call("POST", "/devices/handshake", email, {"certificate_pem": certificate_pem}, tenant)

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

    # -- AC-BC01A-2 (3.3 M3/M6): revoke -> old certificate refused ----------------------------------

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
        reported = self.call("GET", f"/devices/{body['id']}").json()["disabled_reported_at"]
        self.assertIsNotNone(reported)  # the first refusal is the disable report time (AC-WB01-3)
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
        self.assertEqual(self.call("GET", "/devices", OTHER_ADMIN, tenant=str(self.tenant)).status_code, 403)  # not a member of A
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


if __name__ == "__main__":
    unittest.main()
