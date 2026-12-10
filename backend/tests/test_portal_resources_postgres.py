"""PostgreSQL serialization and downgrade safety for portal authorization."""

import importlib.util
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select

from test_portal_agent_postgres import PortalAgentPostgresTests
from zhideck import portal_resources as service
from zhideck.errors import ApiError
from zhideck.models import Membership, Organization
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation
from zhideck.models.portal_resources import PortalResourceBudget, PortalResourceVersion
from zhideck.models.runtime import Run
from zhideck.portal_resource_runtime import reserve_call
from zhideck.schemas.portal_resources import ResourcePolicy
from zhideck.tools.executor import ToolContext


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class PortalResourcePostgresTests(PortalAgentPostgresTests):
    def member(self):
        with self.factory.begin() as db:
            root = Organization(tenant_id=self.tenant_id, name="Root")
            db.add(root)
            db.flush()
            member = Membership(
                tenant_id=self.tenant_id,
                user_id=self.actor_id,
                organization_id=root.id,
                role="tenant_admin",
            )
            db.add(member)
            db.flush()
            return member

    def test_two_initial_saves_accept_only_one_version_zero(self):
        member = self.member()
        barrier = Barrier(2)

        def save(_):
            with self.factory() as db:
                barrier.wait(timeout=10)
                try:
                    service.change(
                        db, self.tenant_id, self.actor_id, 0, config={"bindings": []}, member=member
                    )
                    return 200
                except ApiError as exc:
                    return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(save, [1, 2])), [200, 409])

    def test_shared_run_budget_is_atomic_across_workers(self):
        member = self.member()
        with self.factory.begin() as db:
            agent = Assistant(
                tenant_id=self.tenant_id,
                organization_id=member.organization_id,
                name="Builtin",
                status="builtin",
                draft_config={},
            )
            db.add(agent)
            db.flush()
            run = Run(tenant_id=self.tenant_id, assistant_id=agent.id, status="running", config={})
            db.add(run)
            db.flush()
            run_id, assistant_id = run.id, agent.id
        barrier = Barrier(2)

        def reserve(_):
            with self.factory() as db:
                barrier.wait(timeout=10)
                ctx = ToolContext(
                    tenant_id=self.tenant_id,
                    run_id=run_id,
                    assistant_id=assistant_id,
                    allowed=frozenset(),
                )
                try:
                    reserve_call(db, ctx)
                    return 200
                except ApiError as exc:
                    return exc.code

        principal = ({}, SimpleNamespace(user_id=self.actor_id), {})
        with (
            patch("zhideck.portal_resource_runtime.context", return_value=principal),
            patch("zhideck.portal_resources.policy", return_value=ResourcePolicy(max_tool_calls=1)),
        ):
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertCountEqual(list(pool.map(reserve, [1, 2])), [200, "tool.limit_reached"])
        with self.factory() as db:
            self.assertEqual(db.get(PortalResourceBudget, run_id).calls, 1)

    def test_published_versions_are_immutable_in_postgres(self):
        from sqlalchemy import text
        from sqlalchemy.exc import DBAPIError

        member = self.member()
        spec = importlib.util.spec_from_file_location(
            "portal_resource_upgrade",
            Path(__file__).parents[1] / "migrations/versions/0093_portal_resources.py",
        )
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with self.engine.begin() as connection:
            connection.execute(text("DROP TABLE portal_resource_access"))
            connection.execute(text("DROP TABLE portal_resource_versions"))
            connection.execute(text("DROP TABLE portal_resource_settings"))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
        with self.factory() as db:
            service.change(
                db, self.tenant_id, self.actor_id, 0, config={"bindings": []}, member=member
            )
            service.change(db, self.tenant_id, self.actor_id, 1, publish=True, member=member)
        with self.factory() as db:
            with self.assertRaises(DBAPIError), db.begin_nested():
                db.execute(text("UPDATE portal_resource_versions SET config = '{}'::json"))
            self.assertEqual(len(list(db.scalars(select(PortalResourceVersion)))), 1)

    def test_downgrade_rejects_authorized_portal_history(self):
        member = self.member()
        with self.factory.begin() as db:
            agent = Assistant(
                tenant_id=self.tenant_id,
                organization_id=member.organization_id,
                name="Builtin",
                status="builtin",
                draft_config={},
            )
            db.add(agent)
            db.flush()
            db.add(
                Conversation(
                    tenant_id=self.tenant_id,
                    assistant_id=agent.id,
                    portal_agent_snapshot={
                        "kind": "builtin",
                        "resources": {"bindings": [{"entry_id": "retained"}]},
                    },
                )
            )
        spec = importlib.util.spec_from_file_location(
            "portal_resource_migration",
            Path(__file__).parents[1] / "migrations/versions/0093_portal_resources.py",
        )
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with (
            self.engine.begin() as connection,
            Operations.context(MigrationContext.configure(connection)),
        ):
            with self.assertRaisesRegex(RuntimeError, "不可直接降级"):
                migration.downgrade()


def load_tests(loader, _tests, _pattern):
    return unittest.TestSuite(
        loader.loadTestsFromName(name, PortalResourcePostgresTests)
        for name in PortalResourcePostgresTests.__dict__
        if name.startswith("test_")
    )
