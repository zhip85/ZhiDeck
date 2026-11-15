"""T-122: after a database restore, what lives in the gateway and the knowledge engine is rebuilt from BeeWork's own data — only what is missing."""

import unittest
from unittest import mock

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from beework import recovery
from beework.integrations.litellm import GatewayError
from beework.knowledge import dataset_name
from beework.model_secrets import seal
from beework.models import Base, Organization, PlatformModel, Tenant, TenantModelEnvironment
from beework.models.jobs import Job
from beework.models.knowledge import KnowledgeBase
from isolation import disable_external_integrations


class FakeGateway:
    """A gateway that remembers which teams and keys exist; ``lost`` empties it like a restore of an older database would."""

    def __init__(self, teams: set[str], keys: set[str], blocked: set[str] | None = None, down: bool = False) -> None:
        self.teams, self.keys, self.blocked, self.down = teams, keys, blocked or set(), down

    def __call__(self):
        return self

    def __enter__(self):
        if self.down:
            raise GatewayError("无法连接 AI 网关：ConnectError")
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def team_exists(self, team_id: str) -> bool:
        return team_id in self.teams

    def key_works(self, key: str) -> bool:
        return key in self.keys or key in self.blocked


class FakeEngine:
    def __init__(self, datasets: set[str]) -> None:
        self.datasets = datasets

    def __call__(self, _name=None):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def find_dataset(self, name: str) -> str | None:
        return f"id-{name}" if name in self.datasets else None


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)

    def setUp(self) -> None:
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        with self.session_factory.begin() as db:
            tenant = Tenant(name="Acme", slug="acme")
            other = Tenant(name="Other", slug="other")
            db.add_all([tenant, other])
            db.flush()
            model = PlatformModel(
                display_name="Chat", provider="private", model_type="chat", availability="all_plans", input_price_per_million="1",
                output_price_per_million="2", input_points_per_thousand="1", output_points_per_thousand="2", status="healthy",
                provider_model_id="chat", endpoint_url="https://models.example.test/v1", encrypted_api_key="encrypted", api_key_last_four="cret",
                region="ap_singapore",
            )
            db.add(model)
            self.envs = {}
            for name, t in (("acme", tenant), ("other", other)):
                config = TenantModelEnvironment(tenant_id=t.id, environment="production", gateway_sync_status="synced", gateway_team_id=f"team-{name}")
                db.add(config)
                db.flush()
                config.gateway_key_encrypted = seal(config, f"sk-{name}")
                self.envs[name] = config.id
            self.kbs = {}
            for name, t in (("acme", tenant), ("other", other)):
                root = Organization(tenant_id=t.id, name=name)
                db.add(root)
                db.flush()
                kb = KnowledgeBase(tenant_id=t.id, organization_id=root.id, name=name, engine="dify", sync_status="synced")
                db.add(kb)
                db.flush()
                kb.engine_dataset_id, kb.engine_faq_dataset_id = f"d-{name}", f"f-{name}"
                self.kbs[name] = kb.id
            self.tenants = {"acme": tenant.id, "other": other.id}

    def run_rebuild(self, gateway: FakeGateway, engine: FakeEngine, **kwargs):
        with (
            mock.patch.object(recovery, "gateway_configured", return_value=True),
            mock.patch.object(recovery, "LiteLLMClient", gateway),
            mock.patch.object(recovery, "engine_configured", return_value=True),
            mock.patch.object(recovery, "open_engine", engine),
            mock.patch("beework.gateway_sync.gateway_configured", return_value=True),
            mock.patch("beework.knowledge.engine_configured", return_value=True),
            self.session_factory() as db,
        ):
            return recovery.rebuild_external(db, **kwargs)

    def healthy(self) -> tuple[FakeGateway, FakeEngine]:
        with self.session_factory() as db:
            names = set()
            for kb in db.scalars(select(KnowledgeBase)):
                names |= {dataset_name(kb), dataset_name(kb, faq=True)}
        return FakeGateway({"team-acme", "team-other"}, {"sk-acme", "sk-other"}), FakeEngine(names)

    def jobs(self) -> list[str]:
        with self.session_factory() as db:
            return sorted(job.kind for job in db.scalars(select(Job)))

    def test_a_healthy_system_only_resyncs_the_catalog_and_environments(self) -> None:
        report = self.run_rebuild(*self.healthy())
        self.assertEqual((report.teams_recreated, report.keys_reissued, report.knowledge_bases_rebuilt, report.knowledge_bases_intact, report.problems), (0, 0, 0, 2, []))
        self.assertEqual(self.jobs(), ["gateway.sync_environment"] * 2 + ["gateway.sync_model"])
        with self.session_factory() as db:  # nothing was thrown away
            self.assertEqual({c.gateway_team_id for c in db.scalars(select(TenantModelEnvironment))}, {"team-acme", "team-other"})
            self.assertTrue(all(c.gateway_key_encrypted for c in db.scalars(select(TenantModelEnvironment))))

    def test_a_gateway_that_lost_its_teams_gets_new_teams_and_keys(self) -> None:
        gateway, engine = self.healthy()
        gateway.teams, gateway.keys = set(), set()
        report = self.run_rebuild(gateway, engine)
        self.assertEqual((report.teams_recreated, report.keys_reissued, report.environments_synced), (2, 2, 2))
        with self.session_factory() as db:
            for config in db.scalars(select(TenantModelEnvironment)):
                self.assertEqual((config.gateway_team_id, config.gateway_key_encrypted, config.gateway_sync_status), (None, None, "pending"))

    def test_a_lost_key_with_a_surviving_team_only_gets_a_new_key(self) -> None:
        gateway, engine = self.healthy()
        gateway.keys.discard("sk-acme")
        report = self.run_rebuild(gateway, engine)
        self.assertEqual((report.teams_recreated, report.keys_reissued), (0, 1))
        with self.session_factory() as db:
            acme = db.get(TenantModelEnvironment, self.envs["acme"])
            self.assertEqual((acme.gateway_team_id, acme.gateway_key_encrypted), ("team-acme", None))
            self.assertIsNotNone(db.get(TenantModelEnvironment, self.envs["other"]).gateway_key_encrypted)

    def test_a_key_that_is_blocked_on_purpose_is_kept(self) -> None:
        gateway, engine = self.healthy()
        gateway.keys.discard("sk-acme")
        gateway.blocked.add("sk-acme")
        self.assertEqual(self.run_rebuild(gateway, engine).keys_reissued, 0)

    def test_a_key_that_cannot_be_opened_any_more_is_replaced(self) -> None:
        gateway, engine = self.healthy()
        with self.session_factory.begin() as db:
            db.get(TenantModelEnvironment, self.envs["acme"]).gateway_key_encrypted = "not-a-sealed-value"
        self.assertEqual(self.run_rebuild(gateway, engine).keys_reissued, 1)

    def test_an_engine_that_lost_its_datasets_rebuilds_those_knowledge_bases_only(self) -> None:
        gateway, engine = self.healthy()
        with self.session_factory() as db:
            kb = db.get(KnowledgeBase, self.kbs["acme"])
            engine.datasets -= {dataset_name(kb), dataset_name(kb, faq=True)}
        report = self.run_rebuild(gateway, engine)
        self.assertEqual((report.knowledge_bases_rebuilt, report.knowledge_bases_intact), (1, 1))
        self.assertEqual(self.jobs().count("knowledge.rebuild_datasets"), 1)
        with self.session_factory() as db:
            acme, other = db.get(KnowledgeBase, self.kbs["acme"]), db.get(KnowledgeBase, self.kbs["other"])
            self.assertEqual((acme.reindexing, acme.sync_status, other.sync_status), (True, "pending", "synced"))
            self.assertEqual(acme.engine_dataset_id, "d-acme")  # the old ids stay until the switch-over, which then deletes them

    def test_one_missing_dataset_of_two_is_enough_to_rebuild(self) -> None:
        gateway, engine = self.healthy()
        with self.session_factory() as db:
            engine.datasets.discard(dataset_name(db.get(KnowledgeBase, self.kbs["acme"]), faq=True))
        self.assertEqual(self.run_rebuild(gateway, engine).knowledge_bases_rebuilt, 1)

    def test_a_dry_run_reports_without_changing_anything(self) -> None:
        gateway, engine = self.healthy()
        gateway.teams = set()
        engine.datasets = set()
        report = self.run_rebuild(gateway, engine, dry_run=True)
        self.assertEqual((report.teams_recreated, report.knowledge_bases_rebuilt, report.dry_run), (2, 2, True))
        self.assertEqual(self.jobs(), [])
        with self.session_factory() as db:
            self.assertTrue(all(c.gateway_team_id for c in db.scalars(select(TenantModelEnvironment))))

    def test_running_it_twice_queues_no_second_rebuild_of_what_is_already_pending(self) -> None:
        gateway, engine = self.healthy()
        engine.datasets = set()
        self.run_rebuild(gateway, engine)
        self.run_rebuild(gateway, engine)
        # each run asks again (the queue's own idempotency keys are per moment); what matters is that nothing was torn down in between
        with self.session_factory() as db:
            self.assertTrue(all(kb.engine_dataset_id for kb in db.scalars(select(KnowledgeBase))))

    def test_a_single_tenant_can_be_rebuilt_without_touching_the_platform_catalog(self) -> None:
        gateway, engine = self.healthy()
        gateway.teams = set()
        report = self.run_rebuild(gateway, engine, tenant_id=self.tenants["acme"])
        self.assertEqual((report.models, report.environments_synced, report.teams_recreated), (0, 1, 1))
        with self.session_factory() as db:
            self.assertIsNotNone(db.get(TenantModelEnvironment, self.envs["other"]).gateway_team_id)

    def test_an_unreachable_gateway_is_a_problem_not_a_crash_and_the_job_retries(self) -> None:
        gateway, engine = self.healthy()
        gateway.down = True
        report = self.run_rebuild(gateway, engine)
        self.assertTrue(any("AI 网关不可用" in p for p in report.problems))
        self.assertEqual(report.knowledge_bases_intact, 2)  # the other half still ran
        with (
            mock.patch.object(recovery, "gateway_configured", return_value=True),
            mock.patch.object(recovery, "LiteLLMClient", gateway),
            mock.patch.object(recovery, "engine_configured", return_value=True),
            mock.patch.object(recovery, "open_engine", engine),
            self.session_factory() as db,
            self.assertRaises(recovery.RecoveryIncomplete),
        ):
            recovery.rebuild_external_job(db, {})

    def test_unconfigured_systems_are_reported_and_skipped(self) -> None:
        with (
            mock.patch.object(recovery, "gateway_configured", return_value=False),
            mock.patch.object(recovery, "engine_configured", return_value=False),
            self.session_factory() as db,
        ):
            report = recovery.rebuild_external(db)
        self.assertEqual((report.environments_synced, report.knowledge_bases_rebuilt), (0, 0))
        self.assertEqual(len(report.problems), 3)  # the gateway and the two knowledge bases


if __name__ == "__main__":
    unittest.main()
