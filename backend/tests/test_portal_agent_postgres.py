"""PostgreSQL locking and migration rollback protection for the builtin Agent."""
import importlib.util
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

import test_assistants  # noqa: F401
from zhideck import portal_agent_settings as service
from zhideck.errors import ApiError
from zhideck.models import Base, Tenant, User
from zhideck.models.portal_agent import PortalAgentSettings


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "requires disposable PostgreSQL database")
class PortalAgentPostgresTests(unittest.TestCase):
    def setUp(self):
        self.schema = "t183_" + uuid4().hex
        self.admin_engine = create_engine(os.environ["TEST_DATABASE_URL"])
        with self.admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{self.schema}"'))
        self.engine = create_engine(os.environ["TEST_DATABASE_URL"], connect_args={"options": f"-csearch_path={self.schema}"})
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        Base.metadata.create_all(self.engine)
        with self.factory.begin() as db:
            tenant = Tenant(name="Concurrent", slug="concurrent")
            actor = User(email="actor@example.com", display_name="Actor", password_hash="unused", is_platform_admin=True)
            db.add_all([tenant, actor])
            db.flush()
            self.tenant_id, self.actor_id = tenant.id, actor.id

    def tearDown(self):
        self.engine.dispose()
        with self.admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
        self.admin_engine.dispose()

    def test_two_initial_saves_only_one_accepts_version_zero(self):
        barrier = Barrier(2)
        def save(number):
            with self.factory() as db:
                barrier.wait(timeout=10)
                try:
                    service.change(db, self.tenant_id, self.actor_id, 0, config={"welcome": str(number)})
                    return 200
                except ApiError as error:
                    db.rollback()
                    return error.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, [1, 2]))
        self.assertEqual(sorted(results), [200, 409])
        with self.factory() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(PortalAgentSettings)), 1)

    def test_downgrade_refuses_to_orphan_an_internal_identity(self):
        # Guard must execute before dropping any schema, even when no portal conversation exists yet.
        with self.factory.begin() as db:
            from zhideck.models import Organization
            from zhideck.models.assistants import Assistant
            organization = Organization(tenant_id=self.tenant_id, name="Root")
            db.add(organization)
            db.flush()
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=organization.id, name="企业 AI", status="builtin", draft_config={})
            db.add(assistant)
            db.flush()
            db.add(PortalAgentSettings(scope=str(self.tenant_id), tenant_id=self.tenant_id, assistant_id=assistant.id, draft={}, row_version=0))
        spec = importlib.util.spec_from_file_location("portal_migration", Path(__file__).parents[1] / "migrations/versions/0091_portal_builtin_agent.py")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with self.engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
            with self.assertRaisesRegex(RuntimeError, "不可直接降级"):
                migration.downgrade()
        with self.factory() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(PortalAgentSettings)), 1)


    def test_migration_preserves_legacy_mode_and_protects_published_rows(self):
        from sqlalchemy.exc import DBAPIError

        from zhideck.models import Organization
        from zhideck.models.assistants import Assistant
        from zhideck.models.portal import PortalSettings
        with self.factory.begin() as db:
            root = Organization(tenant_id=self.tenant_id, name="Root")
            db.add(root)
            db.flush()
            assistant = Assistant(tenant_id=self.tenant_id, organization_id=root.id, name="Legacy", draft_config={})
            db.add(assistant)
            db.flush()
            db.add(PortalSettings(tenant_id=self.tenant_id, default_assistant_id=assistant.id))
        # Recreate the exact pre-T-183 shape, then exercise the real upgrade SQL.
        with self.engine.begin() as connection:
            connection.execute(text("DROP TABLE portal_agent_versions"))
            connection.execute(text("DROP TABLE portal_agent_settings"))
            connection.execute(text("ALTER TABLE conversations DROP COLUMN portal_agent_snapshot"))
            spec = importlib.util.spec_from_file_location("portal_upgrade", Path(__file__).parents[1] / "migrations/versions/0091_portal_builtin_agent.py")
            migration = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(migration)
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
        with self.factory.begin() as db:
            row = db.get(PortalAgentSettings, str(self.tenant_id))
            self.assertTrue(row.legacy_mode)
            db.get(PortalSettings, self.tenant_id).default_assistant_id = None
        with self.factory() as db:
            self.assertEqual(service.effective(db, self.tenant_id)["mode"], "legacy_assistant")
            service.change(db, None, self.actor_id, 0, config={})
            service.change(db, None, self.actor_id, 1, publish=True)
            with self.assertRaises(DBAPIError), db.begin_nested():
                db.execute(text("UPDATE portal_agent_versions SET config = '{}'::json WHERE scope = 'platform'"))
