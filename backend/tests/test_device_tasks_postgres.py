'''T-188/SV-01 on PostgreSQL: row locks serialise submission and the terminal result under real concurrency.'''

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from uuid import uuid4

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from zhideck import device_task_service as service
from zhideck import workbench_policy
from zhideck.api.common import lock_tenant
from zhideck.errors import ApiError
from zhideck.models import AuditEvent, Base, Membership, Organization, Tenant, User
from zhideck.models.device_tasks import DeviceTask, DeviceTaskEvent, WorkbenchDevice
from zhideck.schemas.device_tasks import DeviceEventRequest, TaskSubmitRequest


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'requires disposable PostgreSQL database')
class DeviceTaskPostgresTests(unittest.TestCase):
    def setUp(self):
        self.schema = 'sv01_' + uuid4().hex
        self.admin_engine = create_engine(os.environ['TEST_DATABASE_URL'])
        with self.admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{self.schema}"'))
        self.engine = create_engine(
            os.environ['TEST_DATABASE_URL'], connect_args={'options': f'-csearch_path={self.schema}'}, pool_size=20
        )
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        Base.metadata.create_all(self.engine)
        with self.factory.begin() as db:
            tenant = Tenant(name='Concurrent', slug='concurrent')
            user = User(email='u@example.com', display_name='U', password_hash='unused')
            db.add_all([tenant, user])
            db.flush()
            organization = Organization(tenant_id=tenant.id, name='Root')
            db.add(organization)
            db.flush()
            db.add(Membership(tenant_id=tenant.id, user_id=user.id, organization_id=organization.id, role='employee'))
            device, _ = service.register_device(db, tenant_id=tenant.id, user_id=user.id, name='D')
            device.last_seen_at = datetime.now(UTC)
            self.tenant_id, self.user_id, self.device_id = tenant.id, user.id, device.id

    def tearDown(self):
        self.engine.dispose()
        with self.admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
        self.admin_engine.dispose()

    def run_parallel(self, work, n):
        barrier = Barrier(n)

        def wrapped(i):
            with self.factory() as db:
                barrier.wait(timeout=10)
                try:
                    return ('ok', work(db, i))
                except ApiError as error:
                    db.rollback()
                    return ('error', error.status_code, error.code)

        with ThreadPoolExecutor(max_workers=n) as pool:
            return list(pool.map(wrapped, range(n)))

    def payload(self, key):
        return TaskSubmitRequest(
            device_id=self.device_id,
            action={'kind': 'file.delete', 'params': {'path': 'a'}},
            confirm_level='L2',
            idempotency_key=key,
        )

    def delivered_task(self):
        with self.factory() as db:
            membership = db.scalar(select(Membership).where(Membership.user_id == self.user_id))
            task, _ = service.submit_task(db, membership, self.payload('prepared-task-1'))
            service.deliver_pending(db, db.get(WorkbenchDevice, self.device_id))
            return task.id

    def count(self, model, *where):
        with self.factory() as db:
            return db.scalar(select(func.count()).select_from(model).where(*where))

    def test_the_same_key_submitted_in_parallel_creates_one_task(self):
        payload = self.payload('same-key-0001')

        def work(db, _i):
            membership = db.scalar(select(Membership).where(Membership.user_id == self.user_id))
            task, created = service.submit_task(db, membership, payload)
            return task.id, created

        results = self.run_parallel(work, 8)
        self.assertTrue(all(r[0] == 'ok' for r in results), results)
        self.assertEqual(len({r[1][0] for r in results}), 1)
        self.assertEqual([r[1][1] for r in results].count(True), 1)
        self.assertEqual(self.count(DeviceTask), 1)
        self.assertEqual(self.count(AuditEvent, AuditEvent.action == 'device_task.submitted'), 1)

    def test_parallel_submissions_get_distinct_delivery_sequences(self):
        def work(db, i):
            membership = db.scalar(select(Membership).where(Membership.user_id == self.user_id))
            task, _ = service.submit_task(db, membership, self.payload(f'key-parallel-{i:03d}'))
            return task.device_seq

        results = self.run_parallel(work, 6)
        self.assertTrue(all(r[0] == 'ok' for r in results), results)
        self.assertEqual(sorted(r[1] for r in results), [1, 2, 3, 4, 5, 6])

    def test_concurrent_workbench_policy_writes_share_the_tenant_lock_and_version(self):
        document = {
            "allowed_directories": ["/work"],
            "allowed_actions": ["file.read"],
            "max_confirm_level": "L0",
            "offline_allowed": False,
        }
        with self.factory.begin() as db:
            lock_tenant(db, self.tenant_id)
            workbench_policy.set_ceiling(
                db, scope=str(self.tenant_id), document=document, actor_user_id=self.user_id,
                actor_name="U", row_version=None, affected=[self.tenant_id],
            )
            workbench_policy.set_enterprise(
                db, tenant_id=self.tenant_id, document=document, actor_user_id=self.user_id,
                actor_name="U", row_version=None,
            )

        def work(db, _):
            lock_tenant(db, self.tenant_id)
            _, version, _ = workbench_policy.set_enterprise(
                db, tenant_id=self.tenant_id, document=document, actor_user_id=self.user_id,
                actor_name="U", row_version=1,
            )
            db.commit()
            return version

        results = self.run_parallel(work, 2)
        self.assertCountEqual(results, [("ok", 2), ("error", 409, "conflict.stale")])
        with self.factory() as db:
            self.assertEqual(workbench_policy.current_version(db, self.tenant_id), 3)

    def test_the_same_result_with_different_seqs_is_accepted_once(self):
        task_id = self.delivered_task()

        def work(db, i):
            device = db.get(WorkbenchDevice, self.device_id)
            body = DeviceEventRequest(attempt=1, seq=10 + i, type='result', outcome='success', payload={'deleted': 'a'})
            return service.record_event(db, device, task_id, body).model_dump(mode='json')

        results = self.run_parallel(work, 4)
        self.assertTrue(all(r[0] == 'ok' for r in results), results)
        self.assertEqual(len({str(r[1]) for r in results}), 1)
        self.assertEqual(self.count(DeviceTaskEvent, DeviceTaskEvent.terminal.is_(True)), 1)
        self.assertEqual(self.count(AuditEvent, AuditEvent.action == 'device_task.result_recorded'), 1)

    def test_conflicting_terminal_results_leave_exactly_one(self):
        task_id = self.delivered_task()

        def work(db, i):
            device = db.get(WorkbenchDevice, self.device_id)
            outcome = 'success' if i == 0 else 'failed'
            body = DeviceEventRequest(attempt=1, seq=20 + i, type='result', outcome=outcome, payload={})
            return service.record_event(db, device, task_id, body).status

        results = self.run_parallel(work, 2)
        self.assertEqual(sorted(r[0] for r in results), ['error', 'ok'], results)
        failed = next(r for r in results if r[0] == 'error')
        self.assertEqual((failed[1], failed[2]), (409, 'device_task.terminal_conflict'))
        self.assertEqual(self.count(DeviceTaskEvent, DeviceTaskEvent.terminal.is_(True)), 1)
        self.assertEqual(self.count(AuditEvent, AuditEvent.action == 'device_task.event_rejected'), 1)
