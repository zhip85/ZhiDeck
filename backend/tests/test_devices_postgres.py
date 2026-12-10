"""T-203/BC-01-A on PostgreSQL (059 A02): the handshake and the revocation exclude each other under real concurrency.

The revocation transaction is held open (uncommitted) while a handshake starts: the handshake must wait for the commit and then be
refused. This is the timing proof of "revocation committed -> handshake refused" (055 M3 / M6, P-01a <= 5 s)."""

import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Thread
from unittest import mock
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from zhideck import cross_end_service, device_task_service, workbench_policy
from zhideck import device_service as devices
from zhideck.api.common import lock_tenant
from zhideck.api.device_channel import task_confirmation
from zhideck.errors import ApiError
from zhideck.models import Base, Membership, Organization, Tenant, User
from zhideck.models.cross_end import CrossEndConfirmation
from zhideck.models.device_tasks import WorkbenchDevice
from zhideck.models.devices import DeviceCertificate, DeviceLicense
from zhideck.schemas.device_tasks import DeviceConfirmationRequest, TaskSubmitRequest

P_01A_SECONDS = 5.0


def make_csr() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    csr = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "laptop")])
    ).sign(key, hashes.SHA256())
    return csr.public_bytes(serialization.Encoding.PEM).decode()


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "requires disposable PostgreSQL database")
class DeviceHandshakeRevokePostgresTests(unittest.TestCase):
    def setUp(self):
        self.schema = "bc01a_" + uuid4().hex
        self.admin_engine = create_engine(os.environ["TEST_DATABASE_URL"])
        with self.admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{self.schema}"'))
        self.engine = create_engine(
            os.environ["TEST_DATABASE_URL"], connect_args={"options": f"-csearch_path={self.schema}"}, pool_size=20
        )
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        Base.metadata.create_all(self.engine)
        with self.factory.begin() as db:
            tenant = Tenant(name="Concurrent", slug="concurrent")
            user = User(email="u@example.com", display_name="U", password_hash="unused")
            db.add_all([tenant, user])
            db.flush()
            organization = Organization(tenant_id=tenant.id, name="Root")
            db.add(organization)
            db.flush()
            db.add(Membership(tenant_id=tenant.id, user_id=user.id, organization_id=organization.id, role="employee"))
            db.add(DeviceLicense(tenant_id=tenant.id, device_limit=5, row_version=1, updated_by="test"))
            db.flush()
            device, _pem, _ca = devices.issue(
                db, tenant.id, name="D", user_id=user.id, csr_pem=make_csr(), validity_days=30, actor_id=user.id,
            )
            self.tenant_id, self.user_id, self.device_id = tenant.id, user.id, device.id
            self.cert_pem = device.cert_pem
        self.first_token = self.handshake_ok()

    def tearDown(self):
        self.engine.dispose()
        with self.admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
        self.admin_engine.dispose()

    def cert(self) -> x509.Certificate:
        return x509.load_pem_x509_certificate(self.cert_pem.encode())

    def handshake_ok(self) -> str:
        with self.factory() as db:
            return devices.handshake(db, self.tenant_id, self.user_id, self.cert(), "0.1.0")[1]

    def revoke(self, db) -> None:
        """What the revoke endpoint does, up to (not including) the commit."""
        lock_tenant(db, self.tenant_id)
        device = db.scalar(
            select(DeviceCertificate).where(DeviceCertificate.id == self.device_id).with_for_update()
            .execution_options(populate_existing=True)
        )
        devices.revoke(db, device, actor_user_id=self.user_id, reason="lost")

    def channel(self):
        with self.factory() as db:
            row = db.get(WorkbenchDevice, self.device_id)
            return row.status, row.token_hash

    def test_confirmation_keeps_the_tenant_lock_during_creation_and_voucher_verification(self):
        action = {"kind": "file.delete", "params": {"path": "/work/sample.txt"}}
        document = {
            "allowed_directories": ["/work"], "allowed_actions": ["file.delete"],
            "max_confirm_level": "L2", "offline_allowed": False,
        }
        with self.factory() as db:
            lock_tenant(db, self.tenant_id)
            workbench_policy.set_ceiling(
                db, scope=str(self.tenant_id), document=document, actor_user_id=self.user_id,
                actor_name="test", row_version=None, affected=[self.tenant_id],
            )
            workbench_policy.set_enterprise(
                db, tenant_id=self.tenant_id, document=document, actor_user_id=self.user_id,
                actor_name="test", row_version=None,
            )
            membership = db.scalar(select(Membership).where(
                Membership.tenant_id == self.tenant_id, Membership.user_id == self.user_id,
            ))
            task, _ = device_task_service.submit_task(db, membership, TaskSubmitRequest(
                device_id=self.device_id, action=action, confirm_level="L2", idempotency_key="lock-check-0001",
            ))
            task_id = task.id

        def checked(fn):
            def assert_locked(*args, **kwargs):
                with self.factory() as parallel:
                    parallel.execute(text("SET LOCAL lock_timeout = '100ms'"))
                    with self.assertRaises(OperationalError) as locked:
                        lock_tenant(parallel, self.tenant_id)
                    self.assertEqual(locked.exception.orig.sqlstate, "55P03")
                return fn(*args, **kwargs)
            return assert_locked

        def request():
            with self.factory() as db:
                device = device_task_service.authenticate_device(db, self.first_token)
                return task_confirmation(
                    task_id, DeviceConfirmationRequest(attempt=1, action=action),
                    authorization=f"Bearer {self.first_token}", device=device, db=db,
                )

        with mock.patch.object(cross_end_service, "create_confirmation", side_effect=checked(cross_end_service.create_confirmation)):
            pending = request()
        self.assertEqual(pending.status, "pending")
        with self.factory() as db:
            cross_end_service.decide(
                db, tenant_id=self.tenant_id, user_id=self.user_id, confirmation_id=pending.confirmation_id,
                approve=True, source="portal",
            )
        with mock.patch.object(cross_end_service, "verify_voucher", side_effect=checked(cross_end_service.verify_voucher)):
            self.assertEqual(request().status, "approved")
        with self.factory() as db:
            self.revoke(db)
            db.commit()
            self.assertEqual(db.get(CrossEndConfirmation, pending.confirmation_id).status, "revoked")
        with self.assertRaises(ApiError) as refused:
            request()
        self.assertEqual(refused.exception.status_code, 401)

    def test_a_handshake_started_before_the_revocation_commits_is_refused_after_it(self):
        self.assertIsNotNone(self.channel()[1])
        revoker = self.factory()
        self.revoke(revoker)  # revoked and token cleared, not committed yet: the tenant lock is held
        result = {}

        def handshaker():
            with self.factory() as db:
                try:
                    result["out"] = ("token", devices.handshake(db, self.tenant_id, self.user_id, self.cert(), "0.1.0")[1])
                except ApiError as error:
                    result["out"] = ("error", error.status_code, error.code)
                result["done"] = time.monotonic()

        thread = Thread(target=handshaker)
        thread.start()
        thread.join(1.5)
        self.assertTrue(thread.is_alive(), "the handshake must wait for the revocation transaction instead of reading 'active'")
        revoker.commit()
        committed = time.monotonic()
        thread.join(10)
        revoker.close()
        self.assertFalse(thread.is_alive())
        self.assertEqual(result["out"], ("error", 401, "device.revoked"), result)
        elapsed = result["done"] - committed
        print(f"M6 evidence (PostgreSQL): revocation committed -> handshake refused after {elapsed:.3f}s (P-01a <= {P_01A_SECONDS}s)")
        self.assertGreaterEqual(elapsed, 0)
        self.assertLessEqual(elapsed, P_01A_SECONDS)
        self.assertEqual(self.channel(), ("revoked", None))  # no token survived the revocation

    def test_parallel_handshakes_and_a_revocation_never_leave_a_token_behind(self):
        n = 8
        barrier = Barrier(n)

        def work(i):
            with self.factory() as db:
                barrier.wait(timeout=10)
                try:
                    if i == 0:
                        self.revoke(db)
                        db.commit()
                        return ("revoked",)
                    devices.handshake(db, self.tenant_id, self.user_id, self.cert(), "0.1.0")
                    return ("token",)
                except ApiError as error:
                    db.rollback()
                    return ("error", error.status_code, error.code)

        with ThreadPoolExecutor(max_workers=n) as pool:
            results = list(pool.map(work, range(n)))
        self.assertIn(("revoked",), results)
        self.assertTrue(all(r in {("revoked",), ("token",), ("error", 401, "device.revoked")} for r in results), results)
        self.assertEqual(self.channel(), ("revoked", None), results)  # whatever the order, the revocation wins
        with self.factory() as db:
            with self.assertRaises(ApiError) as refused:
                devices.handshake(db, self.tenant_id, self.user_id, self.cert(), "0.1.0")
        self.assertEqual((refused.exception.status_code, refused.exception.code), (401, "device.revoked"))


if __name__ == "__main__":
    unittest.main()
