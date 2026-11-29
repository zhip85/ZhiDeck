"""T-184 review regressions: approved budgets and global FAQ precedence."""

import time
import unittest
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import create_engine, select

from beework.approvals import apply_approved, ensure_policies
from beework.integrations.knowledge_engine import EngineChunk
from beework.intent_service import faq_direct_decision
from beework.models import User, utc_now
from beework.models.approvals import ApprovalRequest
from beework.models.capability_registry import CapabilityEntry
from beework.models.conversations import Message
from beework.models.runtime import Run
from beework.models.tools import ToolInvocation
from beework.portal_resource_runtime import PortalRetriever, constrain_approved_execution
from beework.runtime.dsl import KnowledgeBaseRef
from beework.runtime.errors import RunTimedOut
from beework.runtime.retrieval import EngineRetriever
from beework.tools.executor import PROVIDERS, ToolOutput, ToolSpec, invoke_tool
from beework.tools.http import CALL_TIMEOUT
from test_portal_resources import PortalResourceTests


class PortalApprovalBudgetTests(PortalResourceTests):
    def approval_fixture(self, run_seconds=60):
        binding, name = self.tool()
        ctx = self.principal([binding])
        ctx.allowed = frozenset({name})
        self.publish([binding])
        self.acl(binding)
        with self.session_factory.begin() as db:
            db.get(User, self.ids["admin"]).is_platform_admin = True
            db.get(CapabilityEntry, UUID(binding["entry_id"])).approval_mode = "always"
            ensure_policies(db, ctx.tenant_id)["tool_call"].enabled = True
            run = db.get(Run, ctx.run_id)
            run.config = {
                **run.config,
                "limits": {**run.config["limits"], "timeout_seconds": run_seconds},
            }
            run.started_at = utc_now() - timedelta(days=1)
        headers = self.login("admin")
        path = "/api/v1/platform/portal-agent/resources"
        state = self.client.get(path, headers=headers).json()
        draft = self.client.put(
            path,
            headers=headers,
            json={"row_version": state["row_version"], "config": {"timeout_seconds": 5}},
        )
        self.assertEqual(draft.status_code, 200, draft.text)
        published = self.client.post(
            path + "/publish", headers=headers, json={"row_version": draft.json()["row_version"]}
        )
        self.assertEqual(published.status_code, 200, published.text)
        return ctx, name

    def apply(self, ctx, name, execute):
        spec = ToolSpec(name, "skill", UUID(name.split(":")[1]), {"type": "object"})

        class Provider:
            def lookup(self, *args):
                return spec

            def execute(self, db, actual, spec, args):
                return execute(actual)

        with patch.dict(PROVIDERS, {"skill": Provider()}):
            with self.session_factory() as db:
                pending = invoke_tool(db, ctx, name)
                self.assertEqual(pending.code, "tool.approval_pending")
                request = db.scalar(select(ApprovalRequest))
                request.status, request.apply_status = "approved", "pending"
                db.commit()
                apply_approved(db, {"approval_id": str(request.id)})
                db.commit()
                db.refresh(request)
                return request.apply_status

    def test_approval_execution_gets_current_platform_timeout_after_waiting(self):
        ctx, name = self.approval_fixture()
        observed = []

        def execute(actual):
            observed.append(CALL_TIMEOUT.get())
            self.assertIsNotNone(actual.deadline)
            actual.check_stop()
            with patch("time.monotonic", return_value=actual.deadline + 1):
                self.assertRaises(RunTimedOut, actual.check_stop)
            return ToolOutput("completed")

        self.assertEqual(self.apply(ctx, name, execute), "succeeded")
        self.assertEqual(len(observed), 1)
        self.assertGreater(observed[0], 0)
        self.assertLessEqual(observed[0], 5)

    def test_approval_preserves_the_smaller_frozen_run_budget(self):
        ctx, name = self.approval_fixture(run_seconds=2)
        observed = []
        self.assertEqual(
            self.apply(
                ctx,
                name,
                lambda actual: (observed.append(CALL_TIMEOUT.get()), ToolOutput("completed"))[1],
            ),
            "succeeded",
        )
        self.assertGreater(observed[0], 0)
        self.assertLessEqual(observed[0], 2)

    def test_timeout_inside_delegation_is_not_hidden_as_a_provider_bug(self):
        ctx, name = self.approval_fixture()

        def execute(actual):
            with patch("time.monotonic", return_value=actual.deadline + 1):
                actual.check_stop()
            self.fail("Expired execution must stop")

        self.assertEqual(self.apply(ctx, name, execute), "failed")
        with self.session_factory() as db:
            invocation = db.scalar(
                select(ToolInvocation).where(
                    ToolInvocation.run_id == ctx.run_id,
                    ToolInvocation.error_code == "runtime.timeout",
                )
            )
            self.assertIsNotNone(invocation)
            feedback = db.scalar(
                select(Message).where(
                    Message.run_id == ctx.run_id, Message.generator == "hitl_approval"
                )
            )
            self.assertIn("5 秒", feedback.content)

    def test_non_approval_provider_errors_keep_the_existing_invocation_record(self):
        binding, name = self.tool()
        ctx = self.principal([binding])
        ctx.allowed = frozenset({name})
        self.publish([binding])
        self.acl(binding)
        spec = ToolSpec(name, "skill", UUID(name.split(":")[1]), {"type": "object"})

        class Provider:
            def lookup(self, *args):
                return spec

            def execute(self, *args):
                raise RunTimedOut(5)

        with patch.dict(PROVIDERS, {"skill": Provider()}), self.session_factory() as db:
            result = invoke_tool(db, ctx, name)
            self.assertEqual(result.code, "tool.failed")
            invocation = db.scalar(
                select(ToolInvocation).where(ToolInvocation.run_id == ctx.run_id)
            )
            self.assertEqual(invocation.error_code, "tool.failed")

    def test_missing_builtin_run_cannot_bypass_approved_execution_limits(self):
        ctx, name = self.approval_fixture()
        ctx.approval_id = uuid4()
        with self.session_factory.begin() as db:
            db.delete(db.get(Run, ctx.run_id))
        with self.session_factory() as db:
            result = invoke_tool(db, ctx, name)
            self.assertEqual(result.code, "portal.resource_denied")

    def test_approval_timeout_is_recorded_and_reported_without_executing(self):
        ctx, name = self.approval_fixture()
        executions = []

        def expire(db, actual):
            constrain_approved_execution(db, actual)
            actual.deadline = time.monotonic() - 1

        with patch(
            "beework.portal_resource_runtime.constrain_approved_execution", side_effect=expire
        ):
            self.assertEqual(
                self.apply(ctx, name, lambda actual: executions.append(True)), "failed"
            )
        self.assertEqual(executions, [])
        with self.session_factory() as db:
            invocation = db.scalar(
                select(ToolInvocation).where(
                    ToolInvocation.run_id == ctx.run_id,
                    ToolInvocation.error_code == "runtime.timeout",
                )
            )
            self.assertIsNotNone(invocation)
            self.assertEqual(invocation.status, "error")
            feedback = db.scalar(
                select(Message).where(
                    Message.run_id == ctx.run_id, Message.generator == "hitl_approval"
                )
            )
            self.assertIn("操作执行失败", feedback.content)
            self.assertIn("5 秒", feedback.content)


class PortalFAQPriorityTests(unittest.TestCase):
    def test_multi_base_fallback_keeps_faqs_ahead_of_higher_scoring_documents(self):
        calls = []

        class Engine:
            def search(self, ids, query, **kwargs):
                dataset = ids[0]
                calls.append(dataset)
                if dataset == "faq-a":
                    return [
                        EngineChunk(dataset, "f1", "FAQ", "answer 1", 0.8),
                        EngineChunk(dataset, "f2", "FAQ", "answer 2", 0.78),
                    ]
                return [
                    EngineChunk(dataset, str(i), "Document", "lower priority", 0.99)
                    for i in range(6)
                ]

        @contextmanager
        def open_client(_):
            yield Engine()

        bases = [
            KnowledgeBaseRef(kb_id=uuid4(), name="A", faq_dataset_id="faq-a"),
            KnowledgeBaseRef(kb_id=uuid4(), name="B", dataset_id="doc-b"),
        ]
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        delegate = EngineRetriever(open_client=open_client)
        args = dict(tenant_id=uuid4(), query="policy", top_k=6)
        baseline = delegate.retrieve(bases=bases, **args)
        self.assertEqual(
            faq_direct_decision(bases[0], baseline.chunks), (False, "margin_too_small")
        )
        for ordered in (bases, list(reversed(bases))):
            calls.clear()
            with patch(
                "beework.portal_resource_runtime.filter_bases",
                side_effect=lambda db, t, r, values: values,
            ):
                result = PortalRetriever(engine, SimpleNamespace(id=uuid4()), delegate).retrieve(
                    bases=ordered, **args
                )
            self.assertEqual(result.chunks, baseline.chunks)
            self.assertEqual(calls, ["faq-a"])

    def test_documents_are_searched_only_after_all_faqs_miss_with_current_access(self):
        calls, revoked = [], set()
        a, b = uuid4(), uuid4()

        class Engine:
            def search(self, ids, query, **kwargs):
                dataset = ids[0]
                calls.append(dataset)
                if dataset.startswith("faq"):
                    if dataset == "faq-a":
                        revoked.add(a)
                    return []
                return [EngineChunk(dataset, dataset, "Document", "answer", 0.9)]

        @contextmanager
        def open_client(_):
            yield Engine()

        bases = [
            KnowledgeBaseRef(kb_id=a, faq_dataset_id="faq-a", dataset_id="doc-a"),
            KnowledgeBaseRef(kb_id=b, faq_dataset_id="faq-b", dataset_id="doc-b"),
        ]
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        with patch(
            "beework.portal_resource_runtime.filter_bases",
            side_effect=lambda db, t, r, values: [
                base for base in values if base.kb_id not in revoked
            ],
        ):
            result = PortalRetriever(
                engine, SimpleNamespace(id=uuid4()), EngineRetriever(open_client=open_client)
            ).retrieve(tenant_id=uuid4(), query="policy", bases=bases, top_k=6)
        self.assertEqual(calls, ["faq-a", "faq-b", "doc-b"])
        self.assertEqual([c.kind for c in result.chunks], ["document"])
        self.assertEqual(result.chunks[0].chunk_id, "doc-b")


def load_tests(loader, _tests, _pattern):
    return unittest.TestSuite(
        [
            *(
                loader.loadTestsFromName(name, PortalApprovalBudgetTests)
                for name in PortalApprovalBudgetTests.__dict__
                if name.startswith("test_")
            ),
            loader.loadTestsFromTestCase(PortalFAQPriorityTests),
        ]
    )
