"""PostgreSQL-only behaviour that the SQLite suite cannot prove.

Runs only when TEST_DATABASE_URL points at a disposable, migrated PostgreSQL
database (see scripts/test-postgres.sh). It never touches the development DB.
"""

import os
import threading
import time
import unittest
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest import mock
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from starlette.responses import Response

from isolation import disable_external_integrations
from zhideck.api import app_management
from zhideck.api.app_management import set_binding
from zhideck.api.common import lock_tenant
from zhideck.approvals import decide, ensure_policies, load_for_update, submit_change
from zhideck.audit_maintenance import verify_audit_chain
from zhideck.conversations import end_conversation, end_inactive_conversations, start_conversation
from zhideck.dashboard_stats import (
    _lock_day,
    apply_dashboard_usage_facts,
    refresh_daily_assistant_stats,
    update_historical_conversation_status,
)
from zhideck.db import get_db
from zhideck.errors import ApiError
from zhideck.main import app
from zhideck.models import (
    AuditChainCheckpoint,
    AuditEvent,
    AuthSession,
    MemberInvitation,
    Membership,
    Organization,
    PlatformOperationRequest,
    Tenant,
    TenantModelEnvironment,
    TenantRole,
    User,
)
from zhideck.models.app_management import AppMount
from zhideck.models.app_registry import RegisteredApp
from zhideck.models.approvals import ApprovalRequest
from zhideck.models.assistants import Assistant, AssistantVersion
from zhideck.models.conversations import Conversation, EndUser, Message
from zhideck.models.dashboard import DailyAssistantActiveUser, DailyAssistantStat
from zhideck.models.jobs import Job
from zhideck.models.usage import UsageFact, UsageRecord
from zhideck.schemas.app_management import MountStatus, MountWrite, ToABindingWrite, ToAMountWrite
from zhideck.security import hash_password
from zhideck.worker.events import publish_run_event, stream_run_events
from zhideck.worker.queue import claim_jobs, enqueue

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(TEST_DATABASE_URL, "TEST_DATABASE_URL is not set")
class PostgresIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        cls.engine = create_engine(TEST_DATABASE_URL, pool_size=20, max_overflow=10)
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
        with self.engine.begin() as connection:
            # Audit tables are append-only via triggers; truncate is the reset path.
            connection.execute(
                text("TRUNCATE audit_events, audit_chain_checkpoints, jobs, run_events, login_throttles RESTART IDENTITY CASCADE")
            )
        with self.session_factory.begin() as db:
            for model in (
                Assistant,
                PlatformOperationRequest,
                MemberInvitation,
                AuthSession,
                Membership,
                TenantRole,
                TenantModelEnvironment,
                Organization,
                Tenant,
                User,
            ):
                db.execute(delete(model))
            tenant = Tenant(name="Concurrency", slug="concurrency", seat_limit=3)
            admin = User(
                email="pg-admin@example.com",
                display_name="PG Admin",
                password_hash=hash_password("postgres admin password"),
            )
            db.add_all([tenant, admin])
            db.flush()
            organization = Organization(tenant_id=tenant.id, name=tenant.name)
            db.add(organization)
            db.flush()
            db.add(
                Membership(
                    tenant_id=tenant.id,
                    user_id=admin.id,
                    organization_id=organization.id,
                    role="tenant_admin",
                )
            )
            self.tenant_id = tenant.id
            self.organization_id = organization.id

    def test_concurrent_audit_writes_keep_a_single_valid_chain(self) -> None:
        writers, events_per_writer = 8, 5

        def write(index: int) -> None:
            for event_index in range(events_per_writer):
                with self.session_factory.begin() as db:
                    db.add(
                        AuditEvent(
                            tenant_id=self.tenant_id,
                            action="organization.created",
                            details={"name": f"writer-{index}-{event_index}"},
                        )
                    )

        with ThreadPoolExecutor(max_workers=writers) as pool:
            list(pool.map(write, range(writers)))

        scope = f"tenant:{self.tenant_id}"
        with self.session_factory() as db:
            sequences = list(
                db.scalars(
                    select(AuditEvent.chain_sequence)
                    .where(AuditEvent.chain_scope == scope)
                    .order_by(AuditEvent.chain_sequence)
                )
            )
            result = verify_audit_chain(db, scope)
        self.assertEqual(sequences, list(range(1, writers * events_per_writer + 1)))
        self.assertTrue(result["is_valid"], result)

    def test_database_trigger_rejects_audit_update_and_delete(self) -> None:
        with self.session_factory.begin() as db:
            db.add(AuditEvent(tenant_id=self.tenant_id, action="auth.login"))
        for statement in (
            "UPDATE audit_events SET action = 'tampered'",
            "DELETE FROM audit_events",
        ):
            with self.subTest(statement=statement):
                with self.assertRaises(DBAPIError), self.engine.begin() as connection:
                    connection.execute(text(statement))
        with self.session_factory() as db:
            self.assertIsNone(db.get(AuditChainCheckpoint, f"tenant:{self.tenant_id}"))
            self.assertEqual(
                db.scalar(select(AuditEvent.action).where(AuditEvent.tenant_id == self.tenant_id)),
                "auth.login",
            )

    def test_tenant_row_lock_does_not_block_tenant_audit_writes(self) -> None:
        # A tenant lock held by one request must not block another request's audit
        # insert (FK key-share lock); otherwise lock order inversion deadlocks.
        holder = self.session_factory()
        try:
            lock_tenant(holder, self.tenant_id)
            with self.engine.connect() as connection:
                connection.execute(text("SET lock_timeout = '2s'"))
                with Session(bind=connection) as writer:
                    writer.add(AuditEvent(tenant_id=self.tenant_id, action="auth.login"))
                    writer.commit()
        finally:
            holder.rollback()
            holder.close()

    def test_concurrent_first_toa_enables_share_registration(self) -> None:
        self._assert_concurrent_first_enables(
            "toa", ToAMountWrite(enabled=True, row_version=0), app_management.set_platform_mount,
        )

    def test_concurrent_first_devauto_enables_share_registration(self) -> None:
        self._assert_concurrent_first_enables(
            "devauto", MountWrite(enabled=True, row_version=0), app_management.set_platform_devauto_mount,
        )

    def _assert_concurrent_first_enables(
        self, app_key: str, payload: MountWrite, set_mount: Callable[..., MountStatus],
    ) -> None:
        with self.session_factory.begin() as db:
            other = Tenant(name="Other workspace", slug="other-workspace")
            db.add(other)
            db.flush()
            tenants = (self.tenant_id, other.id)
            user_id = db.scalar(select(User.id))

        ready = threading.Barrier(2)
        register_app = app_management._register_app

        def register_together(db: Session, user: User, key: str, name: str) -> RegisteredApp:
            ready.wait(timeout=5)
            return register_app(db, user, key, name)

        def enable(tenant_id: UUID) -> int:
            with self.session_factory() as db:
                user = db.get(User, user_id)
                return set_mount(tenant_id, payload, user, None, db).row_version

        try:
            with mock.patch.object(app_management, "_register_app", register_together), ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(list(pool.map(enable, tenants)), [1, 1])
            with self.session_factory() as db:
                registered, = db.scalars(select(RegisteredApp).where(RegisteredApp.app_key == app_key))
                mounts = db.scalars(select(AppMount).where(AppMount.app_id == registered.id))
                self.assertCountEqual([mount.tenant_id for mount in mounts if mount.enabled], tenants)
                event, = db.scalars(select(AuditEvent).where(AuditEvent.action == "app.created"))
                self.assertEqual(event.details["app_id"], str(registered.id))
        finally:
            with self.session_factory.begin() as db:
                db.execute(delete(RegisteredApp).where(RegisteredApp.app_key == app_key))

    def test_concurrent_toa_binding_updates_cannot_overwrite_each_other(self) -> None:
        with self.session_factory.begin() as db:
            registered = RegisteredApp(app_key="toa", name="ToA concurrency fixture")
            db.add(registered)
            db.flush()
            app_id = registered.id
            db.add(AppMount(app_id=app_id, tenant_id=self.tenant_id, enabled=True))

        ready = threading.Barrier(2)

        def bind(institution: str) -> int:
            with self.session_factory() as db:
                membership = db.scalar(select(Membership).where(Membership.tenant_id == self.tenant_id))
                user = db.get(User, membership.user_id)
                payload = ToABindingWrite(institution_id=institution, service_bearer="pg-fixture-token", row_version=1)
                ready.wait(timeout=5)
                try:
                    return set_binding(payload, Response(), user, membership, None, db).row_version
                except ApiError as error:
                    self.assertEqual(error.code, "conflict.stale")
                    return error.status_code

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses = list(pool.map(bind, ("institution-A", "institution-B")))
            self.assertCountEqual(statuses, [2, 409])
            with self.session_factory() as db:
                self.assertEqual(db.scalar(select(AppMount).where(AppMount.app_id == app_id)).row_version, 2)
                self.assertEqual(len(list(db.scalars(select(AuditEvent).where(
                    AuditEvent.tenant_id == self.tenant_id, AuditEvent.action == "toa.binding.updated",
                )))), 1)
        finally:
            with self.session_factory.begin() as db:
                db.execute(delete(RegisteredApp).where(RegisteredApp.id == app_id))

    def test_concurrent_invitations_cannot_exceed_seat_limit(self) -> None:
        def invite(index: int) -> int:
            client = TestClient(app)
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "pg-admin@example.com", "password": "postgres admin password"},
            )
            self.assertEqual(login.status_code, 200, login.text)
            response = client.post(
                "/api/v1/members/invitations",
                json={
                    "emails": [f"invitee-{index}@example.com"],
                    "role": "viewer",
                    "organization_id": str(self.organization_id),
                },
                headers={
                    "X-Tenant-ID": str(self.tenant_id),
                    "X-CSRF-Token": client.cookies.get("zhideck_csrf"),
                },
            )
            return response.status_code

        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(invite, range(6)))

        # seat_limit 3 with one active admin leaves exactly two seats.
        self.assertEqual(sorted(statuses), [201, 201, 409, 409, 409, 409])
        with self.session_factory() as db:
            pending = db.scalars(
                select(MemberInvitation).where(
                    MemberInvitation.tenant_id == UUID(str(self.tenant_id))
                )
            ).all()
        self.assertEqual(len(pending), 2)

    def test_concurrent_portal_seat_assignments_cannot_exceed_the_assignable_limit(self) -> None:
        from zhideck import entitlements
        from zhideck.models.portal_seats import PortalSeatAssignment
        from zhideck.portal_seat_service import assigned_count

        with self.session_factory.begin() as db:
            tenant = db.get(Tenant, self.tenant_id)
            entitlements.create_subscription(db, tenant, seats=20, portal_mode="named", portal_seats=5, portal_overage="hard")
            user_ids = []
            for index in range(8):
                user = User(email=f"seat-{index}@example.com", display_name=f"Seat {index}", password_hash="x")
                db.add(user)
                db.flush()
                db.add(Membership(tenant_id=self.tenant_id, user_id=user.id, organization_id=self.organization_id, role="employee"))
                user_ids.append(str(user.id))

        def assign(user_id: str) -> int:
            client = TestClient(app)
            client.post("/api/v1/auth/login", json={"email": "pg-admin@example.com", "password": "postgres admin password"})
            response = client.post(
                "/api/v1/portal/seats/assign", json={"user_ids": [user_id]},
                headers={"X-Tenant-ID": str(self.tenant_id), "X-CSRF-Token": client.cookies.get("zhideck_csrf")},
            )
            return response.status_code

        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(assign, user_ids))
        self.assertEqual(sorted(statuses), [200] * 5 + [409] * 3)
        with self.session_factory() as db:
            self.assertEqual(assigned_count(db, self.tenant_id), 5)
            self.assertEqual(len(db.scalars(select(PortalSeatAssignment).where(PortalSeatAssignment.status == "assigned")).all()), 5)

    def test_concurrent_first_reads_of_the_seat_policy_create_a_single_row(self) -> None:
        from zhideck.models.portal_seats import PortalSeatPolicy

        def read(_: int) -> int:
            client = TestClient(app)
            client.post("/api/v1/auth/login", json={"email": "pg-admin@example.com", "password": "postgres admin password"})
            headers = {"X-Tenant-ID": str(self.tenant_id)}
            return max(client.get(path, headers=headers).status_code for path in ("/api/v1/portal/seats/summary", "/api/v1/portal/seats/policy"))

        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(set(pool.map(read, range(6))), {200})
        with self.session_factory() as db:
            self.assertEqual(len(db.scalars(select(PortalSeatPolicy).where(PortalSeatPolicy.tenant_id == self.tenant_id)).all()), 1)

    def test_concurrent_first_sign_ins_with_auto_assignment_never_exceed_the_limit(self) -> None:
        from zhideck import entitlements, portal_seat_service

        with self.session_factory.begin() as db:
            entitlements.create_subscription(db, db.get(Tenant, self.tenant_id), seats=20, portal_mode="named", portal_seats=3, portal_overage="hard")
            portal_seat_service.update_policy(db, self.tenant_id, True, None, None)
            emails = []
            for index in range(8):
                user = User(email=f"first-{index}@example.com", display_name=f"First {index}", password_hash=hash_password("postgres first password"))
                db.add(user)
                db.flush()
                db.add(Membership(tenant_id=self.tenant_id, user_id=user.id, organization_id=self.organization_id, role="employee"))
                emails.append(user.email)

        def enter(email: str) -> str:
            client = TestClient(app)
            login = client.post("/api/v1/auth/login", json={"email": email, "password": "postgres first password"})
            self.assertEqual(login.status_code, 200, login.text)
            response = client.get("/api/v1/portal/me/seat", headers={"X-Tenant-ID": str(self.tenant_id)})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["state"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            states = list(pool.map(enter, emails))
        self.assertEqual(sorted(states), ["assigned"] * 3 + ["unassigned"] * 5)
        with self.session_factory() as db:
            self.assertEqual(portal_seat_service.assigned_count(db, self.tenant_id), 3)

    def test_two_concurrent_batches_are_applied_whole_or_not_at_all(self) -> None:
        from zhideck import entitlements
        from zhideck.portal_seat_service import assigned_count

        with self.session_factory.begin() as db:
            entitlements.create_subscription(db, db.get(Tenant, self.tenant_id), seats=20, portal_mode="named", portal_seats=5, portal_overage="hard")
            groups: list[list[str]] = [[], []]
            for index in range(8):
                user = User(email=f"batch-{index}@example.com", display_name=f"Batch {index}", password_hash="x")
                db.add(user)
                db.flush()
                db.add(Membership(tenant_id=self.tenant_id, user_id=user.id, organization_id=self.organization_id, role="employee"))
                groups[index % 2].append(str(user.id))

        def assign(group: list[str]) -> int:
            client = TestClient(app)
            client.post("/api/v1/auth/login", json={"email": "pg-admin@example.com", "password": "postgres admin password"})
            return client.post(
                "/api/v1/portal/seats/assign", json={"user_ids": group},
                headers={"X-Tenant-ID": str(self.tenant_id), "X-CSRF-Token": client.cookies.get("zhideck_csrf")},
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(assign, groups))
        self.assertEqual(sorted(statuses), [200, 409])  # 4 + 4 > 5: exactly one whole batch wins
        with self.session_factory() as db:
            self.assertEqual(assigned_count(db, self.tenant_id), 4)

    def test_concurrent_assistant_creation_cannot_exceed_the_plan_quota(self) -> None:
        def create(index: int) -> int:
            client = TestClient(app)
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "pg-admin@example.com", "password": "postgres admin password"},
            )
            self.assertEqual(login.status_code, 200, login.text)
            response = client.post(
                "/api/v1/assistants",
                json={"name": f"Concurrent {index}", "draft": True},
                headers={
                    "X-Tenant-ID": str(self.tenant_id),
                    "X-CSRF-Token": client.cookies.get("zhideck_csrf"),
                },
            )
            return response.status_code

        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(create, range(8)))

        # The standard plan allows 5 assistants; the tenant lock serialises the count-then-insert.
        self.assertEqual(sorted(statuses), [201] * 5 + [409] * 3)
        with self.session_factory() as db:
            count = db.scalar(
                select(text("count(*)")).select_from(Assistant).where(Assistant.tenant_id == self.tenant_id)
            )
        self.assertEqual(count, 5)

    def test_concurrent_portal_attachment_uploads_cannot_exceed_storage_quota(self) -> None:
        import shutil
        import tempfile
        from unittest.mock import patch

        from zhideck import malware, portal_attachments
        from zhideck.config import settings
        from zhideck.models.portal_attachments import PortalAttachment

        with self.session_factory.begin() as db:
            membership = db.scalar(select(Membership).where(
                Membership.tenant_id == self.tenant_id, Membership.role == "tenant_admin",
            ))
            sizes = (2 * 1024**3 - 1, 2 * 1024**3 - 1, 1024**3 - 8)
            for index, size in enumerate(sizes):
                db.add(PortalAttachment(
                    tenant_id=self.tenant_id, owner_user_id=membership.user_id,
                    file_key=f"tenants/{self.tenant_id}/portal_attachments/quota/{index}",
                    filename=f"existing-{index}.txt", format="txt", size_bytes=size, scan_status="clean",
                ))
            membership_id = membership.id

        storage = tempfile.mkdtemp(prefix="beework-quota-race-")
        previous_storage = settings.file_storage_dir
        previous_store = settings.object_store
        settings.file_storage_dir, settings.object_store = storage, "local"

        def upload():
            with self.session_factory() as db:
                membership = db.get(Membership, membership_id)
                try:
                    portal_attachments.store_upload(db, membership, "new.txt", b"new data")
                    return "stored"
                except ApiError as exc:
                    return exc.status_code

        try:
            with patch("zhideck.portal_attachments.malware.scan", return_value=malware.ScanResult("clean")):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(lambda _: upload(), range(2)))
            self.assertCountEqual(results, ["stored", 409])
            with self.session_factory() as db:
                rows = list(db.scalars(select(PortalAttachment).where(PortalAttachment.tenant_id == self.tenant_id)))
                self.assertEqual(sum(row.size_bytes for row in rows), 5 * 1024**3 - 2)
        finally:
            settings.file_storage_dir, settings.object_store = previous_storage, previous_store
            shutil.rmtree(storage, ignore_errors=True)

    def test_concurrent_attachment_use_prevents_pending_delete(self) -> None:
        from zhideck.api.portal_attachments import delete_attachment
        from zhideck.models.portal_attachments import PortalAttachment

        with self.session_factory.begin() as db:
            membership = db.scalar(select(Membership).where(
                Membership.tenant_id == self.tenant_id, Membership.role == "tenant_admin",
            ))
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name="Attachment")
            db.add(assistant)
            db.flush()
            conversation = Conversation(
                tenant_id=self.tenant_id, assistant_id=assistant.id, source="portal", environment="production",
            )
            db.add(conversation)
            db.flush()
            message = Message(
                tenant_id=self.tenant_id, conversation_id=conversation.id, seq=1, role="user", content="use file",
            )
            attachment = PortalAttachment(
                tenant_id=self.tenant_id, owner_user_id=membership.user_id,
                file_key=f"tenants/{self.tenant_id}/portal_attachments/race/{uuid4()}",
                filename="pending.txt", format="txt", size_bytes=1, scan_status="clean",
            )
            db.add_all([message, attachment])
            db.flush()
            attachment_id, message_id, membership_id = attachment.id, message.id, membership.id

        holder = self.session_factory()
        locked = holder.scalar(select(PortalAttachment).where(
            PortalAttachment.id == attachment_id,
        ).with_for_update())
        started = threading.Event()

        def remove():
            with self.session_factory() as db:
                membership = db.get(Membership, membership_id)
                started.set()
                try:
                    delete_attachment(attachment_id, membership, None, db)
                    return 204
                except ApiError as exc:
                    return exc.status_code

        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                removal = pool.submit(remove)
                self.assertTrue(started.wait(5))
                time.sleep(0.1)
                self.assertFalse(removal.done(), "delete should wait for the in-flight attachment use")
                locked.message_id = message_id
                holder.commit()
                self.assertEqual(removal.result(timeout=5), 409)
        finally:
            holder.rollback()
            holder.close()

    def test_database_trigger_rejects_assistant_version_updates(self) -> None:
        from sqlalchemy.exc import DBAPIError

        with self.session_factory.begin() as db:
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name="Versioned", draft_config={})
            db.add(assistant)
            db.flush()
            version = AssistantVersion(
                tenant_id=self.tenant_id, assistant_id=assistant.id, version_seq=1, version="1.0", snapshot={"k": "v"},
            )
            db.add(version)
            db.flush()
            version_id = version.id
        with self.engine.begin() as connection:
            with self.assertRaises(DBAPIError) as caught:
                connection.execute(
                    text("UPDATE assistant_versions SET change_note = 'tampered' WHERE id = :id"), {"id": version_id}
                )
            self.assertIn("immutable", str(caught.exception))
        with self.session_factory() as db:
            self.assertEqual(db.get(AssistantVersion, version_id).change_note, "")

    def test_database_trigger_rejects_channel_snapshot_updates(self) -> None:
        from sqlalchemy.exc import DBAPIError

        from zhideck.models.channels import ChannelInstance, ChannelSnapshot

        with self.session_factory.begin() as db:
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name="Channel bot", draft_config={})
            db.add(assistant)
            db.flush()
            channel = ChannelInstance(tenant_id=self.tenant_id, name="Site", assistant_id=assistant.id, site_key="bw_site_pgtrigger0000000001")
            db.add(channel)
            db.flush()
            snapshot = ChannelSnapshot(tenant_id=self.tenant_id, channel_id=channel.id, version_seq=1, snapshot={"k": "v"})
            db.add(snapshot)
            db.flush()
            snapshot_id = snapshot.id
        with self.engine.begin() as connection:
            with self.assertRaises(DBAPIError) as caught:
                connection.execute(text("UPDATE channel_snapshots SET snapshot = '{}' WHERE id = :id"), {"id": snapshot_id})
            self.assertIn("immutable", str(caught.exception))
        with self.session_factory() as db:
            self.assertEqual(db.get(ChannelSnapshot, snapshot_id).snapshot, {"k": "v"})

    def _approval_fixture(self, approvers: int = 4) -> tuple[UUID, UUID, list[UUID]]:
        from zhideck.approvals import approval_action

        try:
            approval_action("pg.noop")(lambda _db, _context: None)
        except RuntimeError:  # already registered by an earlier test in this process
            pass
        with self.session_factory.begin() as db:
            requester = User(email="pg-requester@example.com", display_name="Req", password_hash="x")
            admins = [User(email=f"pg-approver-{i}@example.com", display_name=f"A{i}", password_hash="x") for i in range(approvers)]
            db.add_all([requester, *admins])
            db.flush()
            db.add(Membership(tenant_id=self.tenant_id, user_id=requester.id, organization_id=self.organization_id, role="builder"))
            for admin in admins:
                db.add(Membership(tenant_id=self.tenant_id, user_id=admin.id, organization_id=self.organization_id, role="tenant_admin"))
            ensure_policies(db, self.tenant_id)
            return requester.id, uuid4(), [admin.id for admin in admins]

    def test_concurrent_approvals_decide_a_request_exactly_once(self) -> None:
        requester_id, object_id, approver_ids = self._approval_fixture()
        with self.session_factory.begin() as db:
            result = submit_change(
                db, tenant_id=self.tenant_id, event="publish", action="pg.noop", object_type="assistant",
                object_id=object_id, title="t", requester_id=requester_id,
            )
            approval_id = result.approval.id
        barrier = threading.Barrier(len(approver_ids))

        def approve(user_id: UUID) -> str:
            with self.session_factory() as db:
                barrier.wait()
                try:
                    request = load_for_update(db, self.tenant_id, approval_id)
                    decide(db, request, user_id, approve=True)
                    db.commit()
                    return "ok"
                except ApiError as exc:
                    db.rollback()
                    return exc.code

        with ThreadPoolExecutor(max_workers=len(approver_ids)) as pool:
            outcomes = list(pool.map(approve, approver_ids))
        self.assertEqual(sorted(outcomes), ["approval.not_pending"] * 3 + ["ok"])
        with self.session_factory() as db:
            self.assertEqual(db.get(ApprovalRequest, approval_id).status, "approved")
            applies = list(db.scalars(select(Job).where(Job.kind == "approvals.apply")))
            self.assertEqual(len(applies), 1)

    def test_concurrent_submissions_leave_one_pending_request_per_object(self) -> None:
        requester_id, object_id, _ = self._approval_fixture(2)
        barrier = threading.Barrier(4)

        def submit(_index: int) -> str:
            with self.session_factory() as db:
                barrier.wait()
                try:
                    submit_change(
                        db, tenant_id=self.tenant_id, event="publish", action="pg.noop", object_type="assistant",
                        object_id=object_id, title="t", requester_id=requester_id,
                    )
                    db.commit()
                    return "ok"
                except ApiError as exc:
                    db.rollback()
                    return exc.code

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(submit, range(4)))
        self.assertEqual(sorted(outcomes), ["approval.pending_exists"] * 3 + ["ok"])
        with self.session_factory() as db:
            pending = list(db.scalars(select(ApprovalRequest).where(ApprovalRequest.status == "pending")))
            self.assertEqual(len(pending), 1)

    def test_concurrent_test_run_starts_create_a_single_batch(self) -> None:
        from test_runtime import make_model
        from zhideck.models import TenantModelSelection
        from zhideck.models.testcases import AssistantTestCase, AssistantTestRun

        with self.session_factory.begin() as db:
            db.get(Tenant, self.tenant_id).plan = "enterprise"
            model = make_model(f"Concurrent {uuid4().hex[:8]}")
            db.add(model)
            environment = TenantModelEnvironment(
                tenant_id=self.tenant_id, environment="production", gateway_sync_status="synced", gateway_key_encrypted="x"
            )
            db.add(environment)
            db.flush()
            db.add(TenantModelSelection(environment_id=environment.id, model_id=model.id, model_type="chat", is_default=True))
            assistant = Assistant(
                tenant_id=self.tenant_id, organization_id=self.organization_id, name="Runs", description="d",
                draft_config={"prompt": "p", "model_id": str(model.id)},
            )
            db.add(assistant)
            db.flush()
            for index in range(3):
                db.add(AssistantTestCase(tenant_id=self.tenant_id, assistant_id=assistant.id, name=f"c{index}", input="hi", expected="hello"))
            assistant_id = assistant.id
        barrier = threading.Barrier(5)

        def start(_index: int) -> int:
            client = TestClient(app)
            login = client.post("/api/v1/auth/login", json={"email": "pg-admin@example.com", "password": "postgres admin password"})
            self.assertEqual(login.status_code, 200, login.text)
            barrier.wait()
            response = client.post(
                f"/api/v1/assistants/{assistant_id}/test-runs", json={},
                headers={"X-Tenant-ID": str(self.tenant_id), "X-CSRF-Token": client.cookies.get("zhideck_csrf")},
            )
            return response.status_code

        with ThreadPoolExecutor(max_workers=5) as pool:
            statuses = list(pool.map(start, range(5)))
        self.assertEqual(sorted(statuses), [202, 409, 409, 409, 409])
        with self.session_factory() as db:
            self.assertEqual(len(list(db.scalars(select(AssistantTestRun)))), 1)
            self.assertEqual(len(list(db.scalars(select(Job).where(Job.kind == "testcases.run")))), 1)

    def test_concurrent_failed_logins_lock_the_account_exactly_once(self) -> None:
        from zhideck.models import LoginThrottle
        from zhideck.models.notifications import InAppNotification

        with self.session_factory.begin() as db:
            victim = User(email="pg-victim@example.com", display_name="Victim", password_hash=hash_password("the right password"))
            db.add(victim)
            db.flush()
            db.add(Membership(tenant_id=self.tenant_id, user_id=victim.id, organization_id=self.organization_id, role="builder"))
        barrier = threading.Barrier(8)

        def fail(_index: int) -> int:
            client = TestClient(app)
            barrier.wait()
            return client.post("/api/v1/auth/login", json={"email": "pg-victim@example.com", "password": "wrong password!"}).status_code

        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(fail, range(8)))
        self.assertTrue(set(statuses) <= {401, 423, 429}, statuses)
        with self.session_factory() as db:
            locks = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "auth.account_locked")))
            self.assertEqual(len(locks), 1)
            row = db.scalar(select(LoginThrottle).where(LoginThrottle.scope == "account"))
            self.assertIsNotNone(row.locked_until)
            self.assertGreaterEqual(row.failed_count, 5)
            self.assertEqual(len(list(db.scalars(select(InAppNotification).where(InAppNotification.type == "security.account_locked")))), 1)
        correct = TestClient(app).post("/api/v1/auth/login", json={"email": "pg-victim@example.com", "password": "the right password"})
        self.assertEqual((correct.status_code, correct.json()["code"]), (423, "auth.locked"))

    def test_concurrent_usage_pulls_count_each_gateway_request_once(self) -> None:
        from datetime import UTC, datetime, timedelta
        from decimal import Decimal

        from test_usage import FakeSpendLogs, spend_row
        from zhideck import usage

        now = datetime.now(UTC).replace(microsecond=0)
        gateway = FakeSpendLogs()
        for index in range(30):
            gateway.rows.append(spend_row(f"pg-{index}", now - timedelta(minutes=20), self.tenant_id, tokens_in=1000, tokens_out=0))
        with self.engine.begin() as connection:
            connection.execute(text("TRUNCATE usage_records, usage_seen, usage_sync_state, usage_alerts"))
        barrier = threading.Barrier(4)

        def pull() -> int:
            barrier.wait()
            with self.session_factory() as db, gateway.client() as client:
                return usage.pull_usage(db, client, now=now).counted

        with ThreadPoolExecutor(max_workers=4) as pool:
            counted = list(pool.map(lambda _: pull(), range(4)))
        self.assertEqual(sum(counted), 30)  # the advisory lock serialises the pulls; the others see every request as seen
        with self.session_factory() as db:
            self.assertEqual(usage.month_points_decimal(db, self.tenant_id, now.date()), Decimal(0))  # unpriced: no model row
            records = list(db.scalars(select(usage.UsageRecord).where(usage.UsageRecord.tenant_id == self.tenant_id)))
            self.assertEqual(sum(record.requests for record in records), 30)

    def test_concurrent_workers_claim_each_job_once(self) -> None:
        with self.session_factory.begin() as db:
            for index in range(8):
                enqueue(db, "noop.echo", {"index": index})

        def claim(worker_index: int) -> list[UUID]:
            with self.session_factory.begin() as db:
                return [job.id for job in claim_jobs(db, f"worker-{worker_index}", limit=8)]

        with ThreadPoolExecutor(max_workers=2) as pool:
            claimed = list(pool.map(claim, range(2)))
        claimed_ids = [job_id for group in claimed for job_id in group]
        self.assertEqual(len(claimed_ids), 8)
        self.assertEqual(len(set(claimed_ids)), 8)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(text("count(*)")).select_from(Job)), 8)

    def test_concurrent_enqueue_with_same_key_yields_one_job(self) -> None:
        """The loser blocks on the unique index, then gets the winner's job instead of an error."""
        winner_inserted = threading.Event()
        release_winner = threading.Event()

        def winner() -> UUID:
            with self.session_factory.begin() as db:
                job = enqueue(db, "audit.retention", {}, idempotency_key="pg-race")
                winner_inserted.set()
                release_winner.wait(10)
                return job.id

        def loser() -> UUID:
            winner_inserted.wait(10)
            with self.session_factory.begin() as db:
                return enqueue(db, "audit.retention", {}, idempotency_key="pg-race").id

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(winner)
            second = pool.submit(loser)
            winner_inserted.wait(10)
            time.sleep(0.5)  # let the loser reach the blocked INSERT
            release_winner.set()
            self.assertEqual(first.result(15), second.result(15))
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(text("count(*)")).select_from(Job)), 1)

    def test_late_status_change_serializes_with_dashboard_refresh(self) -> None:
        now = datetime.now(UTC)
        day = (now - timedelta(days=4)).date()
        with self.session_factory() as db:
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name="Support")
            db.add(assistant)
            db.flush()
            conversation = Conversation(
                tenant_id=self.tenant_id, assistant_id=assistant.id, environment="production",
                source="api", status="in_progress",
                started_at=datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=4),
            )
            db.add(conversation)
            db.flush()
            db.add(Message(tenant_id=self.tenant_id, conversation_id=conversation.id, seq=1, role="assistant", content="ok"))
            conversation_id, assistant_id = conversation.id, assistant.id
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)

        updated, release, refreshed = threading.Event(), threading.Event(), threading.Event()

        def finish() -> None:
            with self.session_factory() as db:
                end_conversation(db, db.get(Conversation, conversation_id), now)
                updated.set()
                if not release.wait(10):
                    raise TimeoutError("dashboard refresh did not start")
                db.commit()

        def refresh() -> None:
            with self.session_factory() as db:
                refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)
            refreshed.set()

        with ThreadPoolExecutor(max_workers=2) as pool:
            finish_future = pool.submit(finish)
            try:
                self.assertTrue(updated.wait(10))
                refresh_future = pool.submit(refresh)
                self.assertFalse(refreshed.wait(0.3))
            finally:
                release.set()
            finish_future.result(timeout=10)
            refresh_future.result(timeout=10)

        with self.session_factory() as db:
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == assistant_id, DailyAssistantStat.day == day,
                DailyAssistantStat.environment == "production",
            ))
            self.assertEqual((stat.conversations, stat.ended, stat.resolved), (1, 1, 1))

    def test_concurrent_idle_workers_end_a_conversation_once(self) -> None:
        now = datetime.now(UTC)
        day = (now - timedelta(days=200)).date()
        with self.session_factory() as db:
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name="Support")
            db.add(assistant)
            db.flush()
            conversation = Conversation(
                tenant_id=self.tenant_id, assistant_id=assistant.id, environment="production", source="api",
                status="in_progress", started_at=datetime.combine(day, datetime.min.time(), tzinfo=UTC),
                last_active_at=now - timedelta(hours=1),
            )
            db.add(conversation)
            db.flush()
            db.add(Message(tenant_id=self.tenant_id, conversation_id=conversation.id, seq=1, role="assistant", content="ok"))
            assistant_id = assistant.id
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)

        locked, release = threading.Event(), threading.Event()

        def finish(db, conversation, current):
            locked.set()
            if not release.wait(10):
                raise TimeoutError("second worker did not run")
            return end_conversation(db, conversation, current)

        def worker():
            with self.session_factory() as db:
                return end_inactive_conversations(db, now)

        from unittest.mock import patch

        with patch("zhideck.conversations.end_conversation", side_effect=finish):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(worker)
                try:
                    self.assertTrue(locked.wait(10))
                    second = pool.submit(worker)
                    self.assertEqual(second.result(timeout=10), 0)
                finally:
                    release.set()
                self.assertEqual(first.result(timeout=10), 1)

        with self.session_factory() as db:
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == assistant_id, DailyAssistantStat.day == day,
                DailyAssistantStat.environment == "production",
            ))
            self.assertEqual((stat.conversations, stat.ended, stat.resolved), (1, 1, 1))

    def test_delayed_usage_serializes_with_dashboard_refresh(self) -> None:
        now = datetime.now(UTC)
        day = (now - timedelta(days=4)).date()
        started = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=12)
        with self.session_factory.begin() as db:
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name="Support")
            db.add(assistant)
            db.flush()
            assistant_id = assistant.id

        day_locked, fact_written = threading.Event(), threading.Event()

        def refresh():
            with self.session_factory() as db:
                _lock_day(db, self.tenant_id, day)
                day_locked.set()
                if not fact_written.wait(10):
                    raise TimeoutError("usage fact was not written")
                refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)

        def add_usage():
            if not day_locked.wait(10):
                raise TimeoutError("dashboard did not acquire the day lock")
            with self.session_factory() as db:
                fact = UsageFact(
                    request_id="delayed", tenant_id=self.tenant_id, assistant_id=assistant_id,
                    dashboard_organization_id=self.organization_id, environment="production",
                    source="api", started_at=started, points=Decimal("2"),
                )
                db.add(fact)
                db.add(UsageRecord(
                    tenant_id=self.tenant_id, assistant_id=assistant_id, environment="production",
                    source="api", day=day, points=Decimal("2"),
                ))
                db.flush()
                fact_written.set()
                apply_dashboard_usage_facts(db, [fact], now=now)
                db.commit()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(refresh)
            second = pool.submit(add_usage)
            first.result(timeout=15)
            second.result(timeout=15)
        with self.session_factory() as db:
            points = db.scalars(select(DailyAssistantStat.points).where(
                DailyAssistantStat.tenant_id == self.tenant_id, DailyAssistantStat.assistant_id == assistant_id,
                DailyAssistantStat.environment == "production", DailyAssistantStat.day == day,
            )).all()
            self.assertEqual(sum(points), Decimal("2"))

    def test_idle_workers_lock_historical_days_in_the_same_order(self) -> None:
        from unittest.mock import patch

        from zhideck.dashboard_stats import lock_historical_conversation_days

        now = datetime.now(UTC)
        with self.session_factory.begin() as db:
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name="Support")
            db.add(assistant)
            db.flush()
            for index, days_ago in enumerate((4, 5, 5, 4)):
                db.add(Conversation(
                    tenant_id=self.tenant_id, assistant_id=assistant.id,
                    dashboard_organization_id=self.organization_id, environment="production",
                    source="api", status="in_progress", started_at=now - timedelta(days=days_ago),
                    last_active_at=now - timedelta(hours=2, minutes=4 - index),
                ))

        first_selected = threading.Event()
        selected = threading.Barrier(2)

        def lock_days(db, conversations):
            first_selected.set()
            selected.wait(timeout=10)
            lock_historical_conversation_days(db, conversations)

        def worker():
            with self.session_factory() as db:
                db.execute(text("SET LOCAL lock_timeout = '8s'"))
                return end_inactive_conversations(db, now, batch=2)

        with patch("zhideck.dashboard_stats.lock_historical_conversation_days", side_effect=lock_days):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(worker)
                self.assertTrue(first_selected.wait(10))
                second = pool.submit(worker)
                self.assertEqual(first.result(timeout=15), 2)
                self.assertEqual(second.result(timeout=15), 2)

    def test_conversation_snapshot_lock_does_not_deadlock_dashboard_refresh(self) -> None:
        day = (datetime.now(UTC) - timedelta(days=4)).date()
        with self.session_factory() as db:
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name="Support")
            visitor = EndUser(tenant_id=self.tenant_id, channel_type="web", external_id="visitor")
            db.add_all([assistant, visitor])
            db.flush()
            conversation = Conversation(
                tenant_id=self.tenant_id, assistant_id=assistant.id, dashboard_organization_id=self.organization_id,
                environment="production", source="api", status="resolved",
                started_at=datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=4),
            )
            db.add(conversation)
            db.flush()
            assistant_id, visitor_id, conversation_id = assistant.id, visitor.id, conversation.id
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)

        assistant_locked, day_locked = threading.Event(), threading.Event()

        def chat():
            with self.session_factory() as db:
                db.execute(text("SET LOCAL lock_timeout = '8s'"))
                start_conversation(
                    db, assistant=db.get(Assistant, assistant_id), end_user=db.get(EndUser, visitor_id),
                    source="debug", environment="production", created_by=None,
                )
                assistant_locked.set()
                if not day_locked.wait(5):
                    raise TimeoutError("refresh did not acquire the day lock")
                update_historical_conversation_status(db, db.get(Conversation, conversation_id), "in_progress")
                db.commit()

        def refresh():
            with self.session_factory() as db:
                db.execute(text("SET LOCAL lock_timeout = '8s'"))
                if not assistant_locked.wait(5):
                    raise TimeoutError("conversation did not acquire the assistant lock")
                _lock_day(db, self.tenant_id, day)
                day_locked.set()
                refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(chat)
            second = pool.submit(refresh)
            first.result(timeout=15)
            second.result(timeout=15)

    def test_dashboard_year_queries_stay_under_500ms_p95(self) -> None:
        today = date(2026, 3, 1)
        start = today - timedelta(days=364)
        with self.session_factory.begin() as db:
            assistants = [
                Assistant(tenant_id=self.tenant_id, organization_id=self.organization_id, name=f"Metrics {index}")
                for index in range(12)
            ]
            end_user = EndUser(tenant_id=self.tenant_id, channel_type="web", external_id="metrics-user")
            db.add_all([*assistants, end_user])
            db.flush()
            stats = []
            active_users = []
            for offset in range(365):
                day = start + timedelta(days=offset)
                for assistant in assistants:
                    stats.append(DailyAssistantStat(
                        tenant_id=self.tenant_id,
                        environment="production",
                        day=day,
                        organization_id=self.organization_id,
                        assistant_id=assistant.id,
                        conversations=5,
                        ended=4,
                        resolved=2,
                        handoff=1,
                        abandoned=1,
                        active_users=1,
                        points=Decimal("1.5000"),
                        first_token_count=2,
                        first_token_total_ms=120,
                        call_count=2,
                        success_count=2,
                    ))
                    active_users.append(DailyAssistantActiveUser(
                        tenant_id=self.tenant_id,
                        environment="production",
                        day=day,
                        organization_id=self.organization_id,
                        assistant_id=assistant.id,
                        end_user_id=end_user.id,
                    ))
            db.add_all([*stats, *active_users])
        client = TestClient(app)
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "pg-admin@example.com", "password": "postgres admin password"},
        )
        self.assertEqual(login.status_code, 200, login.text)
        headers = {"X-Tenant-ID": str(self.tenant_id)}
        urls = [
            (
                "/api/v1/dashboard/overview",
                {"environment": "production", "start_date": start.isoformat(), "end_date": today.isoformat()},
            ),
            (
                "/api/v1/dashboard/report",
                {
                    "environment": "production",
                    "start_date": start.isoformat(),
                    "end_date": today.isoformat(),
                },
            ),
        ]
        for path, params in urls:
            durations = []
            for _ in range(20):
                started = time.perf_counter()
                response = client.get(path, params=params, headers=headers)
                durations.append((time.perf_counter() - started) * 1_000)
                self.assertEqual(response.status_code, 200, response.text)
                if path.endswith("/overview"):
                    assistants = response.json()["top_assistants"]
                    self.assertEqual(len(assistants), 5)
                    self.assertTrue(all(item["trend"] == [5] * 365 for item in assistants))
            p95 = sorted(durations)[18]
            print(f"{path} 365-day P95: {p95:.1f} ms")
            self.assertLess(p95, 500, f"{path} 365-day P95 was {p95:.1f} ms")

    def _tenant_id(self) -> UUID:
        with self.session_factory.begin() as db:
            tenant = Tenant(name="Events", slug=f"events-{uuid4().hex[:8]}")
            db.add(tenant)
            db.flush()
            return tenant.id

    def test_concurrent_run_event_publish_assigns_unique_sequence(self) -> None:
        tenant_id = self._tenant_id()
        run_id = uuid4()

        class _NoValkey:
            def publish(self, *_args):
                return 0

        def publish(index: int) -> int:
            with self.session_factory() as db:
                return publish_run_event(
                    db, run_id, "token", {"i": index}, tenant_id=tenant_id, redis_client=_NoValkey()
                ).seq

        with ThreadPoolExecutor(max_workers=8) as pool:
            seqs = sorted(pool.map(publish, range(24)))
        self.assertEqual(seqs, list(range(1, 25)))

    def test_the_valkey_token_bucket_is_shared_and_exact_under_concurrency(self) -> None:
        import redis

        from zhideck.config import settings
        from zhideck.ratelimit import Limiter, ValkeyStore

        try:
            client = redis.Redis.from_url(settings.valkey_url)
            client.ping()
        except redis.RedisError:
            self.skipTest("Valkey is not reachable")
        key = f"it:{uuid4()}"
        # Several "instances" (separate Limiter objects) share one bucket through Valkey.
        limiters = [Limiter(primary=ValkeyStore(client)) for _ in range(4)]
        barrier = threading.Barrier(12)

        def hit(index: int) -> bool:
            barrier.wait()
            return limiters[index % 4].check(key, per_second=0.01, burst=5).allowed

        with ThreadPoolExecutor(max_workers=12) as pool:
            allowed = list(pool.map(hit, range(12)))
        self.assertEqual(sum(allowed), 5)  # exactly the burst, never more
        denied = limiters[0].check(key, per_second=0.01, burst=5)
        self.assertFalse(denied.allowed)
        self.assertGreaterEqual(denied.retry_after, 1)
        self.assertTrue(limiters[0].check(f"{key}:other", per_second=0.01, burst=5).allowed)
        client.delete(f"bw:ratelimit:{key}", f"bw:ratelimit:{key}:other")

    def test_stream_receives_live_events_through_real_valkey(self) -> None:
        import redis

        from zhideck.config import settings

        try:
            probe = redis.Redis.from_url(settings.valkey_url)
            probe.ping()
            probe.close()
        except redis.RedisError:
            self.skipTest("Valkey is not reachable")
        tenant_id = self._tenant_id()
        run_id = uuid4()
        with self.session_factory() as db:
            publish_run_event(db, run_id, "queued", {}, tenant_id=tenant_id)
        received: list[str] = []
        started = time.monotonic()

        def consume() -> None:
            with self.session_factory() as db:
                # A long poll proves delivery comes from Valkey wake-ups, not polling.
                for item in stream_run_events(db, run_id, poll_seconds=30):
                    received.append(item["type"])

        consumer = threading.Thread(target=consume, daemon=True)
        consumer.start()
        time.sleep(0.5)
        for event_type in ("token", "token", "done"):
            with self.session_factory() as db:
                publish_run_event(db, run_id, event_type, {}, tenant_id=tenant_id)
        consumer.join(10)
        self.assertFalse(consumer.is_alive(), "stream did not finish")
        self.assertEqual(received, ["queued", "token", "token", "done"])
        self.assertLess(time.monotonic() - started, 10)


if __name__ == "__main__":
    unittest.main()
