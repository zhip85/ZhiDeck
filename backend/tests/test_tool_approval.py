"""T-181: agent tool calls that need a human approval."""

import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import zhideck.api  # noqa: F401
import zhideck.schemas  # noqa: F401
from zhideck.approvals import apply_approved, decide, ensure_policies
from zhideck.models import Base, Membership, Organization, Tenant, User
from zhideck.models.approvals import ApprovalRequest
from zhideck.models.assistants import Assistant
from zhideck.models.capability_registry import CapabilityEntry
from zhideck.models.conversations import Conversation, Message
from zhideck.models.tools import ToolInvocation
from zhideck.tools.executor import (
    PROVIDERS,
    ToolConfirmationRequired,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
    invoke_tool,
)


class Provider:
    def __init__(self, tenant_id: UUID, source_id: UUID) -> None:
        self.tenant_id = tenant_id
        self.executed: list[tuple[str, dict]] = []
        self.specs = {
            f"api:{source_id}:refund": ToolSpec(f"api:{source_id}:refund", "api", source_id, {"type": "object"}, writes=True, description="Refund an order"),
            f"api:{source_id}:weather": ToolSpec(f"api:{source_id}:weather", "api", source_id, {"type": "object"}),
        }

    def lookup(self, db, ctx, name):
        return self.specs.get(name) if ctx.tenant_id == self.tenant_id else None

    def execute(self, db, ctx, spec, args):
        self.executed.append((spec.name, args))
        return ToolOutput("done")


class ToolApprovalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(cls.engine, "connect")
        def fk(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        cls.factory = sessionmaker(bind=cls.engine, expire_on_commit=False)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        self.db = self.factory()
        self.addCleanup(self.db.close)
        tenant = Tenant(name="Acme", slug="acme")
        self.db.add(tenant)
        self.db.flush()
        root, admin = Organization(tenant_id=tenant.id, name="Acme"), User(email="admin@example.com", display_name="Admin", password_hash="x")
        self.db.add_all([root, admin])
        self.db.flush()
        self.db.add(Membership(tenant_id=tenant.id, user_id=admin.id, organization_id=root.id, role="tenant_admin"))
        self.assistant = Assistant(tenant_id=tenant.id, organization_id=root.id, name="SupportBot", description="Customer support assistant")
        self.db.add(self.assistant)
        self.db.flush()
        self.conversation = Conversation(tenant_id=tenant.id, assistant_id=self.assistant.id)
        self.db.add(self.conversation)
        self.db.commit()
        self.admin = admin
        self.tenant_id, self.source_id = tenant.id, uuid4()
        self.provider = Provider(self.tenant_id, self.source_id)
        self.saved = dict(PROVIDERS)
        PROVIDERS["api"] = self.provider
        self.addCleanup(lambda: (PROVIDERS.clear(), PROVIDERS.update(self.saved)))
        self.refund, self.weather = f"api:{self.source_id}:refund", f"api:{self.source_id}:weather"

    def entry(self, identifier: str, mode: str, writes: bool = False) -> None:
        self.db.add(CapabilityEntry(tenant_id=self.tenant_id, kind="api_tool", source_id=self.source_id, identifier=identifier, name=identifier, writes=writes, approval_mode=mode))
        self.db.commit()

    def ctx(self, conversation_id: UUID | None = None) -> ToolContext:
        return ToolContext(
            tenant_id=self.tenant_id,
            allowed=frozenset({self.refund, self.weather}),
            run_id=uuid4(),
            conversation_id=conversation_id,
            assistant_id=self.assistant.id,
        )

    def requests(self) -> list[ApprovalRequest]:
        return list(self.db.scalars(select(ApprovalRequest)))

    def test_a_gated_call_opens_an_approval_and_does_not_run(self) -> None:
        self.entry("refund", "writes", writes=True)
        result = invoke_tool(self.db, self.ctx(), self.refund, {"amount": 5, "note": "call me 13800138000"})
        self.assertEqual((result.status, result.code), ("error", "tool.approval_pending"))
        self.assertEqual(self.provider.executed, [])
        (request,) = self.requests()
        self.assertEqual((request.policy_event, request.action, request.status), ("tool_call", "tool.call", "pending"))
        self.assertNotIn("13800138000", str(request.change_diff))  # what the approver reads is redacted
        self.assertEqual([row.error_code for row in self.db.scalars(select(ToolInvocation))], ["tool.approval_pending"])

    def test_approval_runs_the_call_exactly_once_and_rejection_never_does(self) -> None:
        self.entry("refund", "always", writes=True)
        invoke_tool(self.db, self.ctx(), self.refund, {"amount": 5})
        (request,) = self.requests()
        request.status, request.apply_status = "approved", "pending"
        self.db.commit()
        apply_approved(self.db, {"approval_id": str(request.id)})
        self.db.commit()
        apply_approved(self.db, {"approval_id": str(request.id)})
        self.assertEqual(self.provider.executed, [(self.refund, {"amount": 5})])
        ok = [row for row in self.db.scalars(select(ToolInvocation)) if row.status == "ok"]
        self.assertEqual([row.idempotency_key for row in ok], [f"approval:{request.id}"])

        invoke_tool(self.db, self.ctx(), self.refund, {"amount": 9})
        rejected = [r for r in self.requests() if r.id != request.id][0]
        rejected.status = "rejected"
        self.db.commit()
        apply_approved(self.db, {"approval_id": str(rejected.id)})
        self.assertEqual(len(self.provider.executed), 1)

    def test_writes_mode_leaves_reads_alone_and_always_gates_them(self) -> None:
        self.entry("weather", "writes")
        self.assertEqual(invoke_tool(self.db, self.ctx(), self.weather, {}).status, "ok")
        self.assertEqual(self.requests(), [])

    def test_always_mode_gates_a_read_tool(self) -> None:
        self.entry("weather", "always")
        self.assertEqual(invoke_tool(self.db, self.ctx(), self.weather, {}).code, "tool.approval_pending")

    def test_without_any_approver_the_call_is_refused_not_crashed(self) -> None:
        self.entry("refund", "always", writes=True)
        for membership in self.db.scalars(select(Membership)):
            self.db.delete(membership)
        self.db.commit()
        result = invoke_tool(self.db, self.ctx(), self.refund, {"amount": 1})
        self.assertEqual((result.status, result.code), ("error", "tool.approval_unavailable"))
        self.assertEqual((self.provider.executed, self.requests()), ([], []))

    def test_a_capability_test_call_is_not_gated(self) -> None:
        self.entry("refund", "always", writes=True)
        ctx = self.ctx()
        ctx.allow_unavailable = True
        self.assertEqual(invoke_tool(self.db, ctx, self.refund, {}, confirmed=True).status, "ok")

    def test_with_the_policy_off_the_ordinary_flow_applies(self) -> None:
        self.entry("refund", "always", writes=True)
        policy = ensure_policies(self.db, self.tenant_id)["tool_call"]
        policy.enabled = False
        self.db.commit()
        with self.assertRaises(ToolConfirmationRequired):  # not gated, and a write still needs confirmation
            invoke_tool(self.db, self.ctx(), self.refund, {"amount": 1})
        self.assertEqual((self.provider.executed, self.requests()), ([], []))

    def test_hitl_approval_success_appends_execution_message_to_conversation(self) -> None:
        self.entry("refund", "always", writes=True)
        ctx = self.ctx(conversation_id=self.conversation.id)
        result = invoke_tool(self.db, ctx, self.refund, {"amount": 50})
        self.assertEqual(result.code, "tool.approval_pending")
        (request,) = self.requests()
        self.assertEqual(request.payload.get("conversation_id"), str(self.conversation.id))
        self.assertEqual(request.payload.get("tool_title"), "Refund an order")

        request.status, request.apply_status = "approved", "pending"
        self.db.commit()
        apply_approved(self.db, {"approval_id": str(request.id)})
        self.db.commit()

        messages = list(self.db.scalars(select(Message).where(Message.conversation_id == self.conversation.id)))
        self.assertEqual(len(messages), 1)
        msg = messages[0]
        self.assertEqual(msg.role, "assistant")
        self.assertEqual(msg.generator, "hitl_approval")
        self.assertIn("【操作已执行】", msg.content)
        self.assertIn("Refund an order", msg.content)
        self.assertIn("done", msg.content)

    def test_hitl_approval_rejection_appends_rejection_message_to_conversation(self) -> None:
        self.entry("refund", "always", writes=True)
        ctx = self.ctx(conversation_id=self.conversation.id)
        invoke_tool(self.db, ctx, self.refund, {"amount": 50})
        (request,) = self.requests()

        decide(self.db, request, self.admin.id, approve=False, comment="单笔退款超出权限限制")
        self.db.commit()

        messages = list(self.db.scalars(select(Message).where(Message.conversation_id == self.conversation.id)))
        self.assertEqual(len(messages), 1)
        msg = messages[0]
        self.assertEqual(msg.role, "assistant")
        self.assertEqual(msg.generator, "hitl_approval")
        self.assertIn("【操作未获批准】", msg.content)
        self.assertIn("Refund an order", msg.content)
        self.assertIn("审批意见：单笔退款超出权限限制", msg.content)

    def test_hitl_rejection_rollback_does_not_leave_feedback(self) -> None:
        self.entry("refund", "always", writes=True)
        conversation_id = self.conversation.id
        invoke_tool(self.db, self.ctx(conversation_id=conversation_id), self.refund, {"amount": 50})
        (request,) = self.requests()
        request_id = request.id

        decide(self.db, request, self.admin.id, approve=False, comment="不批准")
        self.db.rollback()

        self.assertIsNone(self.db.scalar(select(Message).where(Message.conversation_id == conversation_id)))
        self.assertEqual(self.db.get(ApprovalRequest, request_id).status, "pending")

    def test_hitl_feedback_failure_does_not_mark_successful_call_failed(self) -> None:
        self.entry("refund", "always", writes=True)
        ctx = self.ctx(conversation_id=self.conversation.id)
        invoke_tool(self.db, ctx, self.refund, {"amount": 50})
        (request,) = self.requests()
        request_id = request.id
        request.status, request.apply_status = "approved", "pending"
        self.db.commit()

        with patch("zhideck.conversations.append_message", side_effect=RuntimeError("feedback write failed")) as append:
            apply_approved(self.db, {"approval_id": str(request_id)})
            self.db.commit()

        append.assert_called_once()
        self.assertIsNotNone(self.db.scalar(select(ToolInvocation).where(
            ToolInvocation.idempotency_key == f"approval:{request_id}", ToolInvocation.status == "ok",
        )))
        self.assertEqual(self.db.get(ApprovalRequest, request_id).apply_status, "succeeded")

    def test_hitl_approval_withdrawal_appends_cancelled_message_to_conversation(self) -> None:
        from zhideck.approvals import _withdraw

        self.entry("refund", "always", writes=True)
        ctx = self.ctx(conversation_id=self.conversation.id)
        invoke_tool(self.db, ctx, self.refund, {"amount": 50})
        (request,) = self.requests()

        _withdraw(self.db, request, self.admin.id)
        self.db.commit()

        messages = list(self.db.scalars(select(Message).where(Message.conversation_id == self.conversation.id)))
        self.assertEqual(len(messages), 1)
        msg = messages[0]
        self.assertIn("【操作已取消】", msg.content)
        self.assertIn("撤回", msg.content)

    def test_hitl_approval_execution_error_appends_failure_message_to_conversation(self) -> None:
        self.entry("refund", "always", writes=True)
        self.provider.execute = lambda db, ctx, spec, args: (_ for _ in ()).throw(ToolError("timeout", "第三方网关连接超时"))
        ctx = self.ctx(conversation_id=self.conversation.id)
        invoke_tool(self.db, ctx, self.refund, {"amount": 50})
        (request,) = self.requests()

        request.status, request.apply_status = "approved", "pending"
        self.db.commit()
        apply_approved(self.db, {"approval_id": str(request.id)})
        self.db.commit()

        self.assertEqual(request.apply_status, "failed")
        messages = list(self.db.scalars(select(Message).where(Message.conversation_id == self.conversation.id)))
        self.assertEqual(len(messages), 1)
        msg = messages[0]
        self.assertIn("【操作执行失败】", msg.content)
        self.assertIn("第三方网关连接超时", msg.content)

    def test_hitl_approval_cross_tenant_isolation(self) -> None:
        tenant_b = Tenant(name="Beta", slug="beta")
        self.db.add(tenant_b)
        self.db.flush()
        root_b = Organization(tenant_id=tenant_b.id, name="Beta")
        self.db.add(root_b)
        self.db.flush()
        assistant_b = Assistant(tenant_id=tenant_b.id, organization_id=root_b.id, name="BotB", description="")
        self.db.add(assistant_b)
        self.db.flush()
        conv_b = Conversation(tenant_id=tenant_b.id, assistant_id=assistant_b.id)
        self.db.add(conv_b)
        self.db.commit()

        self.entry("refund", "always", writes=True)
        ctx = self.ctx(conversation_id=conv_b.id)
        invoke_tool(self.db, ctx, self.refund, {"amount": 50})
        (request,) = self.requests()

        request.status, request.apply_status = "approved", "pending"
        self.db.commit()
        apply_approved(self.db, {"approval_id": str(request.id)})
        self.db.commit()

        messages = list(self.db.scalars(select(Message).where(Message.conversation_id == conv_b.id)))
        self.assertEqual(messages, [])


if __name__ == "__main__":
    unittest.main()
