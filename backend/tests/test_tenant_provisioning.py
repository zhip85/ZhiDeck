"""Durable initialization: rollback failed steps, resume without duplicating resources."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from unittest import mock
from uuid import UUID, uuid4

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker

import test_tenant_auth
from beework.entitlements import change_subscription, create_subscription, get_subscription
from beework.errors import ApiError
from beework.mail import MailRateLimited
from beework.models import MemberInvitation, Organization, Tenant, User
from beework.models.components import TenantComponent
from beework.models.jobs import Job
from beework.models.plans import TenantSubscription
from beework.models.tenant_provisioning import TenantProvisioning
from beework.security import hash_password
from beework.tenant_provisioning import apply_step, provision_tenant, safe_failure
from beework.worker.queue import claim_jobs, execute_job


class ProvisioningTests(unittest.TestCase):
    setUpClass = classmethod(test_tenant_auth.TenantAuthTests.setUpClass.__func__)
    tearDownClass = classmethod(test_tenant_auth.TenantAuthTests.tearDownClass.__func__)
    setUp = test_tenant_auth.TenantAuthTests.setUp
    login = test_tenant_auth.TenantAuthTests.login
    csrf_headers = test_tenant_auth.TenantAuthTests.csrf_headers
    def request(self, **changes):
        self.login(email="platform@example.com", password="platform admin safe password")
        return self.client.post("/api/v1/platform/tenant-provisionings", json={
            "name": "Provisioned", "slug": "provisioned", "seat_limit": 12,
            "admin_email": "new-owner@example.com", "admin_name": "Owner",
            "admin_password": "a-long-safe-password", **changes,
        }, headers=self.csrf_headers())

    def test_initialization_resumes_after_a_failed_step_without_duplicates(self):
        started = self.request()
        self.assertEqual(started.status_code, 202, started.text)
        body = started.json()
        # A platform list refresh while initialization is pending must not implicitly create a subscription.
        listed = self.client.get("/api/v1/platform/tenants")
        self.assertEqual(listed.status_code, 200, listed.text)
        with self.session_factory() as db:
            row = db.get(TenantProvisioning, UUID(body["id"]))
            self.assertNotIn("admin_password", row.config)
            self.assertEqual(db.get(Tenant, row.tenant_id).status, "provisioning")
            self.assertIsNone(db.scalar(select(TenantSubscription.id).where(TenantSubscription.tenant_id == row.tenant_id)))

        def fail_subscription(db, row, tenant, step):
            if step == "subscription":
                raise RuntimeError("secret failure detail")
            apply_step(db, row, tenant, step)

        with self.session_factory() as db, mock.patch("beework.tenant_provisioning.apply_step", side_effect=fail_subscription):
            with self.assertRaises(RuntimeError):
                provision_tenant(db, {"provision_id": body["id"]})
        progress = self.client.get(f"/api/v1/platform/tenant-provisionings/{body['id']}").json()
        self.assertEqual((progress["status"], progress["failed_step"]), ("failed", "subscription"))
        self.assertNotIn("secret", str(progress))
        with self.session_factory() as db:
            provision_tenant(db, {"provision_id": body["id"]})
            provision_tenant(db, {"provision_id": body["id"]})
            tenant_id = UUID(body["tenant_id"])
            self.assertEqual(db.get(Tenant, tenant_id).status, "active")
            for model in (Organization, TenantSubscription):
                self.assertEqual(db.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant_id)), 1)
            self.assertEqual(db.scalar(select(func.count()).select_from(TenantComponent).where(TenantComponent.tenant_id == tenant_id)), 3)
            self.assertEqual(db.scalar(select(func.count()).select_from(User).where(User.email == "new-owner@example.com")), 1)
            self.assertNotIn("password_hash", db.get(TenantProvisioning, UUID(body["id"])).config)

    def test_invitation_is_created_once_when_the_worker_replays(self):
        started = self.request(admin_password=None, send_admin_invitation=True)
        self.assertEqual(started.status_code, 202, started.text)
        with self.session_factory() as db:
            for _ in range(2):
                provision_tenant(db, {"provision_id": started.json()["id"]})
            count = db.scalar(select(func.count()).select_from(MemberInvitation).where(MemberInvitation.tenant_id == UUID(started.json()["tenant_id"])))
            self.assertEqual(count, 1)

    def test_progress_and_retry_are_platform_only_and_missing_ids_are_404(self):
        body = self.request().json()
        retry = self.client.post(f"/api/v1/platform/tenant-provisionings/{body['id']}/retry", headers=self.csrf_headers())
        self.assertEqual(retry.status_code, 409)
        self.login()
        self.assertEqual(self.client.get(f"/api/v1/platform/tenant-provisionings/{body['id']}").status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/platform/tenant-provisionings/{body['id']}/retry", headers=self.csrf_headers()).status_code, 403)

    def test_duplicate_slug_and_manual_retry(self):
        body = self.request().json()
        self.assertEqual(self.request().status_code, 409)
        with self.session_factory.begin() as db:
            row = db.get(TenantProvisioning, UUID(body["id"]))
            row.status = "failed"
            db.get(Job, row.job_id).status = "dead"
        retried = self.client.post(f"/api/v1/platform/tenant-provisionings/{body['id']}/retry", headers=self.csrf_headers())
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["status"], "queued")

    def test_real_job_dispatch_finishes_initialization(self):
        body = self.request().json()
        with self.session_factory() as db:
            job = next(j for j in claim_jobs(db, "provision-test") if j.kind == "tenant.provision")
            db.commit()
            finished = execute_job(db, job.id)
            self.assertEqual(finished.status, "succeeded")
            self.assertEqual(db.get(TenantProvisioning, UUID(body["id"])).status, "succeeded")

    def test_provisioning_exclusively_owns_subscription_before_and_after_checkpoint(self):
        body = self.request().json()
        tenant_id = UUID(body["tenant_id"])
        url = f"/api/v1/platform/tenants/{tenant_id}/subscription"
        for checkpoint in (False, True):
            if checkpoint:
                def pause_administrator(db, row, tenant, step):
                    if step == "administrator":
                        raise RuntimeError("pause after subscription")
                    apply_step(db, row, tenant, step)
                with self.session_factory() as db, mock.patch("beework.tenant_provisioning.apply_step", side_effect=pause_administrator):
                    with self.assertRaises(RuntimeError):
                        provision_tenant(db, {"provision_id": body["id"]})
            self.assertEqual(self.client.get(url).status_code, 409)
            changed = self.client.post(url, json={"plan_code": "professional", "seats": 50}, headers=self.csrf_headers())
            self.assertEqual(changed.status_code, 409, changed.text)
            with self.session_factory() as db:
                tenant = db.get(Tenant, tenant_id)
                self.assertEqual(tenant.plan, "standard")
                for call in (partial(create_subscription, db, tenant), partial(change_subscription, db, tenant, "enterprise"), partial(get_subscription, db, tenant_id)):
                    with self.assertRaises(ApiError) as caught:
                        call()
                    self.assertEqual(caught.exception.code, "tenant.provision_busy")
                count = db.scalar(select(func.count()).select_from(TenantSubscription).where(TenantSubscription.tenant_id == tenant_id))
                self.assertEqual(count, int(checkpoint))
        with self.session_factory() as db:
            provision_tenant(db, {"provision_id": body["id"]})
        self.assertEqual(self.client.get(url).status_code, 200)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(TenantSubscription).where(TenantSubscription.tenant_id == tenant_id)), 1)

    def test_failure_category_is_available_in_progress_jobs_and_audit_without_secrets(self):
        from beework.models import AuditEvent

        body = self.request(admin_password=None, send_admin_invitation=True).json()
        secret = "private@example.com password=secret token=sk-secret"
        with self.session_factory() as db:
            job = next(j for j in claim_jobs(db, "failure-test") if j.kind == "tenant.provision")
            db.commit()
            with mock.patch("beework.tenant_provisioning.send_mail", side_effect=MailRateLimited(secret)), self.assertLogs("beework.worker.queue", level="ERROR") as logs:
                finished = execute_job(db, job.id)
            self.assertIn("mail_rate_limited", finished.last_error)
            self.assertIn("一分钟", finished.last_error)
            errors = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.provision_failed")))
            self.assertEqual(len(errors), 2)  # platform and tenant audit chains
            for error in errors:
                self.assertIn("mail_rate_limited", error.details["error"])
            self.assertNotIn(secret, str(logs.output) + finished.last_error + str([e.details for e in errors]))
        progress = self.client.get(f"/api/v1/platform/tenant-provisionings/{body['id']}").json()
        self.assertIn("mail_rate_limited", progress["error"])
        self.assertNotIn("sk-secret", str(progress))

    def test_administrator_email_race_has_a_specific_actionable_error(self):
        body = self.request().json()
        with self.session_factory.begin() as db:
            db.add(User(email="new-owner@example.com", display_name="Existing", password_hash=hash_password("safe race password")))
        with self.session_factory() as db:
            with self.assertRaisesRegex(RuntimeError, "admin_email_conflict"):
                provision_tenant(db, {"provision_id": body["id"]})
        progress = self.client.get(f"/api/v1/platform/tenant-provisionings/{body['id']}").json()
        self.assertIn("admin_email_conflict", progress["error"])
        self.assertIn("核对管理员账号", progress["error"])

    def test_lock_timeout_is_recorded_and_manual_retry_resumes_saved_steps(self):
        body = self.request().json()
        from beework.api.common import lock_tenant

        with self.session_factory() as db:
            job = next(j for j in claim_jobs(db, "lock-timeout") if j.kind == "tenant.provision")
            job.max_attempts = 1
            db.commit()
            calls = 0

            def fail_third_lock(session, tenant_id):
                nonlocal calls
                calls += 1
                if calls == 3:
                    raise OperationalError("lock tenant", {}, RuntimeError("private lock error"))
                return lock_tenant(session, tenant_id)

            with mock.patch("beework.tenant_provisioning.lock_tenant", side_effect=fail_third_lock), self.assertLogs("beework.worker.queue", level="ERROR"):
                self.assertEqual(execute_job(db, job.id).status, "dead")
        url = f"/api/v1/platform/tenant-provisionings/{body['id']}"
        progress = self.client.get(url).json()
        self.assertEqual(progress["completed"], ["record", "organization"])
        self.assertEqual((progress["status"], progress["failed_step"], progress["can_retry"]), ("failed", "roles", True))
        self.assertIn("database_unavailable", progress["error"])
        self.assertNotIn("private lock error", str(progress))
        self.assertEqual(self.client.post(url + "/retry", headers=self.csrf_headers()).status_code, 200)
        with self.session_factory() as db:
            job = next(j for j in claim_jobs(db, "retry-lock") if j.kind == "tenant.provision")
            db.commit()
            self.assertEqual(execute_job(db, job.id).status, "succeeded")
            for model in (Organization, TenantSubscription):
                self.assertEqual(db.scalar(select(func.count()).select_from(model).where(model.tenant_id == UUID(body["tenant_id"]))), 1)

    def test_initial_progress_query_failure_is_also_classified(self):
        body = self.request().json()
        with self.session_factory() as db:
            original_scalar = db.scalar
            first = True

            def fail_first_query(*args, **kwargs):
                nonlocal first
                if first:
                    first = False
                    raise OperationalError("progress lock", {}, RuntimeError("timeout"))
                return original_scalar(*args, **kwargs)

            with mock.patch.object(db, "scalar", side_effect=fail_first_query):
                with self.assertRaisesRegex(RuntimeError, "database_unavailable"):
                    provision_tenant(db, {"provision_id": body["id"]})
        progress = self.client.get(f"/api/v1/platform/tenant-provisionings/{body['id']}").json()
        self.assertEqual((progress["status"], progress["failed_step"]), ("failed", "record"))

    def test_stale_progress_can_recover_dead_or_pruned_jobs_but_not_live_or_completed(self):
        body = self.request().json()
        url = f"/api/v1/platform/tenant-provisionings/{body['id']}"
        for state in ("queued", "running"):
            with self.session_factory.begin() as db:
                row = db.get(TenantProvisioning, UUID(body["id"]))
                row.status = state
                job = db.get(Job, row.job_id)
                job.status, job.last_error = "dead", "raw private error token=secret"
            progress = self.client.get(url).json()
            self.assertEqual((progress["status"], progress["can_retry"], progress["failed_step"]), ("failed", True, "record"))
            self.assertIn("worker_stopped", progress["error"])
            self.assertNotIn("token=secret", str(progress))
            self.assertEqual(self.client.post(url + "/retry", headers=self.csrf_headers()).status_code, 200)
            self.assertFalse(self.client.get(url).json()["can_retry"])
            self.assertEqual(self.client.post(url + "/retry", headers=self.csrf_headers()).status_code, 409)
        with self.session_factory.begin() as db:
            row = db.get(TenantProvisioning, UUID(body["id"]))
            row.status = "running"
            db.delete(db.get(Job, row.job_id))
        self.assertTrue(self.client.get(url).json()["can_retry"])
        self.assertEqual(self.client.post(url + "/retry", headers=self.csrf_headers()).status_code, 200)
        with self.session_factory() as db:
            job = next(j for j in claim_jobs(db, "recover-pruned") if j.kind == "tenant.provision")
            db.commit()
            self.assertEqual(execute_job(db, job.id).status, "succeeded")
        self.assertFalse(self.client.get(url).json()["can_retry"])
        self.assertEqual(self.client.post(url + "/retry", headers=self.csrf_headers()).status_code, 409)


class ProvisioningFailureTests(unittest.TestCase):
    def test_database_and_business_error_categories_never_copy_sensitive_details(self):
        sensitive = "private@example.com password_hash=SECRET token=sk-secret"
        cases = (
            (IntegrityError("SQL secret", {"password": sensitive}, Exception(sensitive)), "database_conflict"),
            (OperationalError("SQL secret", {"token": sensitive}, Exception(sensitive)), "database_unavailable"),
            (ApiError(422, "plan.invalid", sensitive), "invalid_configuration"),
            (RuntimeError(sensitive), "internal_error"),
        )
        for error, code in cases:
            result = safe_failure(error)
            self.assertIn(f"[{code}]", result)
            self.assertNotIn("SECRET", result)
            self.assertNotIn("private@example.com", result)
            self.assertNotIn("sk-secret", result)
            self.assertLessEqual(len(result), 240)


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "requires disposable PostgreSQL database")
class ProvisioningConcurrencyTests(unittest.TestCase):
    def test_real_tenant_lock_timeout_persists_failure_and_can_resume(self):
        from beework.api.common import lock_tenant

        engine = create_engine(os.environ["TEST_DATABASE_URL"])
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        self.addCleanup(engine.dispose)
        key = uuid4().hex
        with factory.begin() as db:
            tenant = Tenant(name="Lock timeout setup", slug=f"lock-{key}", status="provisioning")
            actor = User(email=f"platform-lock-{key}@example.com", display_name="Platform", password_hash=hash_password("safe test password"), is_platform_admin=True)
            db.add_all([tenant, actor])
            db.flush()
            row = TenantProvisioning(tenant_id=tenant.id, requested_by=actor.id, completed=[], config={
                "admin_email": f"owner-lock-{key}@example.com", "admin_name": "Owner", "send_admin_invitation": False,
                "password_hash": hash_password("safe owner password"), "locale": "en", "final_status": "active",
            })
            db.add(row)
            db.flush()
            row_id, tenant_id = row.id, tenant.id
        with factory.begin() as blocker:
            lock_tenant(blocker, tenant_id)
            with factory() as db:
                db.execute(text("SET LOCAL lock_timeout = '100ms'"))
                with self.assertRaisesRegex(RuntimeError, "database_unavailable"):
                    provision_tenant(db, {"provision_id": str(row_id)})
        with factory() as db:
            row = db.get(TenantProvisioning, row_id)
            self.assertEqual((row.status, row.failed_step), ("failed", "record"))
            self.assertIn("database_unavailable", row.error)
            provision_tenant(db, {"provision_id": str(row_id)})
            self.assertEqual(db.get(TenantProvisioning, row_id).status, "succeeded")

    def test_two_workers_cannot_duplicate_initialization_steps(self):
        engine = create_engine(os.environ["TEST_DATABASE_URL"])
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        self.addCleanup(engine.dispose)
        key = uuid4().hex
        with factory.begin() as db:
            tenant = Tenant(name="Concurrent setup", slug=f"setup-{key}", status="provisioning")
            actor = User(email=f"platform-{key}@example.com", display_name="Platform", password_hash=hash_password("safe test password"), is_platform_admin=True)
            db.add_all([tenant, actor])
            db.flush()
            row = TenantProvisioning(tenant_id=tenant.id, requested_by=actor.id, completed=[], config={
                "admin_email": f"owner-{key}@example.com", "admin_name": "Owner", "send_admin_invitation": False,
                "password_hash": hash_password("safe owner password"), "locale": "en", "final_status": "active",
            })
            db.add(row)
            db.flush()
            row_id, tenant_id = row.id, tenant.id

        def run():
            with factory() as db:
                provision_tenant(db, {"provision_id": str(row_id)})

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: run(), range(2)))
        with factory() as db:
            self.assertEqual(db.get(TenantProvisioning, row_id).status, "succeeded")
            for model in (Organization, TenantSubscription):
                self.assertEqual(db.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant_id)), 1)
