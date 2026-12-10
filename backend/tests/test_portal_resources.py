"""Portal resource authority: real API persistence and controlled execution seams."""

import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import select

from test_portal_chat import PortalChatTests
from zhideck import portal_resources as service
from zhideck.errors import ApiError
from zhideck.models import AuditEvent, Membership, Organization, User
from zhideck.models.capabilities import Capability, Skill
from zhideck.models.capability_registry import CapabilityEntry
from zhideck.models.conversations import Conversation
from zhideck.models.portal_resources import PortalResourceAccess
from zhideck.models.runtime import Run
from zhideck.portal_resource_runtime import allowed_bindings, authorize_tool, filter_entries
from zhideck.tools.executor import PROVIDERS, ToolContext, ToolOutput, ToolSpec, invoke_tool

PATH = "/api/v1/portal/agent/resources"


class PortalResourceTests(PortalChatTests):
    def tool(self):
        with self.session_factory.begin() as db:
            cap = Capability(
                tenant_id=self.ids["tenant"],
                kind="skill",
                name="Authorized task",
                status="available",
            )
            db.add(cap)
            db.flush()
            db.add(Skill(capability_id=cap.id, tenant_id=cap.tenant_id, security_status="passed"))
            source_id = cap.id
        with self.session_factory() as db:
            entry = db.scalar(select(CapabilityEntry).where(CapabilityEntry.source_id == source_id))
            binding = {
                "entry_id": str(entry.id),
                "version": service.token(db, entry),
                "app_id": None,
            }
        return binding, f"skill:{source_id}"

    def publish(self, bindings, rollback=None):
        h = self.login("admin")
        s = self.client.get(PATH, headers=h).json()
        if rollback is None:
            r = self.client.put(
                PATH,
                headers=h,
                json={"row_version": s["row_version"], "config": {"bindings": bindings}},
            )
            self.assertEqual(r.status_code, 200, r.text)
            s = r.json()
        r = self.client.post(
            PATH + "/publish",
            headers=h,
            json={"row_version": s["row_version"], "rollback_version_id": rollback},
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def acl(self, binding, enabled=True, audience="all", orgs=None):
        h = self.login("admin")
        state = self.client.get(PATH, headers=h).json()
        option = next(o for o in state["options"] if o["entry_id"] == binding["entry_id"])
        r = self.client.put(
            PATH + f"/{binding['entry_id']}/access",
            headers=h,
            json={
                "row_version": option["access"]["row_version"],
                "enabled": enabled,
                "audience": audience,
                "organization_ids": orgs or [],
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def principal(self, bindings, name="emp1"):
        # Create a real basic portal run first; attach the selected frozen resources for low-level boundary tests.
        r = self.ask_without_an_app(self.emp(name))
        self.assertEqual(r.status_code, 200, r.text)
        with self.session_factory.begin() as db:
            conversation = db.get(Conversation, UUID(r.json()["conversation_id"]))
            conversation.portal_agent_snapshot = {
                **conversation.portal_agent_snapshot,
                "resources": {"bindings": bindings},
            }
            run = db.get(Run, UUID(r.json()["run_id"]))
            return ToolContext(
                tenant_id=run.tenant_id,
                run_id=run.id,
                conversation_id=conversation.id,
                assistant_id=run.assistant_id,
                allowed=frozenset(),
            )

    def test_skill_package_revision_invalidates_frozen_binding(self):
        binding, _ = self.tool()
        with self.session_factory.begin() as db:
            entry = db.get(CapabilityEntry, UUID(binding["entry_id"]))
            self.assertEqual(service.token(db, entry), binding["version"])
            db.get(Skill, entry.source_id).package_version += 1
            db.flush()
            self.assertNotEqual(service.token(db, entry), binding["version"])
            self.assertFalse(service.available(db, entry.tenant_id, entry, binding, frozen=True))

    def test_builtin_skill_content_revision_invalidates_binding(self):
        from zhideck.models.capabilities import PlatformSkill

        binding, _ = self.tool()
        with self.session_factory.begin() as db:
            entry = db.get(CapabilityEntry, UUID(binding["entry_id"]))
            builtin = PlatformSkill(slug="portal-version-test", name="Versioned", content="first")
            db.add(builtin)
            db.flush()
            db.get(Skill, entry.source_id).platform_skill_id = builtin.id
            db.flush()
            first = service.token(db, entry)
            builtin.content = "second"
            db.flush()
            self.assertNotEqual(service.token(db, entry), first)

    def test_publish_rejects_over_100_tools_on_one_mount(self):
        from types import SimpleNamespace

        from zhideck.schemas.portal_resources import ResourcePolicy

        source = uuid4()
        entries = {
            str(uuid4()): SimpleNamespace(kind="api_tool", source_id=source) for _ in range(101)
        }
        bindings = [{"entry_id": key, "version": "version"} for key in entries]
        with (
            self.session_factory() as db,
            patch.object(service, "policy", return_value=ResourcePolicy()),
            patch.object(
                service, "entry_for_member", side_effect=lambda _db, _m, key: entries[str(key)]
            ),
            patch.object(service, "available", return_value=True),
            patch.object(service, "ensure_entitlement"),
        ):
            with self.assertRaises(ApiError) as raised:
                service.validate_bindings(
                    db, SimpleNamespace(tenant_id=self.ids["tenant"]), {"bindings": bindings}
                )
            self.assertEqual(raised.exception.code, "portal.resource_limit")

    def test_platform_disable_filters_existing_conversation_immediately(self):
        binding, _ = self.tool()
        ctx = self.principal([binding])
        self.publish([binding])
        self.acl(binding)
        with self.session_factory.begin() as db:
            self.assertIn(binding["entry_id"], allowed_bindings(db, ctx.tenant_id, ctx.run_id))
            db.get(User, self.ids["admin"]).is_platform_admin = True
        h = self.login("admin")
        path = "/api/v1/platform/portal-agent/resources"
        state = self.client.get(path, headers=h).json()
        body = {"row_version": state["row_version"], "config": {"enabled": False}}
        draft = self.client.put(path, headers=h, json=body)
        self.assertEqual(draft.status_code, 200, draft.text)
        published = self.client.post(
            path + "/publish", headers=h, json={"row_version": draft.json()["row_version"]}
        )
        self.assertEqual(published.status_code, 200, published.text)
        with self.session_factory() as db:
            self.assertEqual(allowed_bindings(db, ctx.tenant_id, ctx.run_id), {})

    def test_empty_by_default_and_platform_cannot_supply_customer_ids(self):
        h = self.login("admin")
        self.assertEqual(self.client.get(PATH, headers=h).json()["effective"], {"bindings": []})
        self.assertEqual(self.ask_without_an_app(self.emp()).status_code, 200)
        with self.session_factory.begin() as db:
            db.get(User, self.ids["admin"]).is_platform_admin = True
        h = self.login("admin")
        r = self.client.put(
            "/api/v1/platform/portal-agent/resources",
            headers=h,
            json={"row_version": 0, "config": {"bindings": [{"entry_id": str(uuid4())}]}},
        )
        self.assertEqual(r.status_code, 422)

    def test_draft_preview_publication_audit_and_conflict(self):
        binding, _ = self.tool()
        h = self.login("admin")
        body = {"row_version": 0, "config": {"bindings": [binding]}}
        preview = self.client.post(PATH + "/preview", headers=h, json=body)
        self.assertTrue(preview.json()["can_publish"], preview.text)
        self.assertEqual(self.client.get(PATH, headers=h).json()["row_version"], 0)
        r = self.client.put(PATH, headers=h, json=body)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["effective"]["bindings"], [])
        self.assertEqual(self.client.put(PATH, headers=h, json=body).status_code, 409)
        r = self.client.post(PATH + "/publish", headers=h, json={"row_version": 1})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(
            self.client.post(PATH + "/publish", headers=h, json={"row_version": 1}).status_code, 409
        )
        with self.session_factory() as db:
            events = list(
                db.scalars(select(AuditEvent).where(AuditEvent.action.like("portal_resources.%")))
            )
            self.assertEqual(len(events), 2)

    def test_invalid_versions_duplicate_ids_permissions_csrf_and_cross_tenant(self):
        b, _ = self.tool()
        h = self.login("admin")
        self.assertEqual(
            self.client.post(
                PATH + "/preview",
                headers=h,
                json={"row_version": 0, "config": {"bindings": [{**b, "version": "stale"}]}},
            ).json()["can_publish"],
            False,
        )
        self.assertEqual(
            self.client.put(
                PATH, headers=h, json={"row_version": 0, "config": {"bindings": [b, b]}}
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.put(
                PATH,
                headers={"X-Tenant-ID": h["X-Tenant-ID"]},
                json={"row_version": 0, "config": {}},
            ).status_code,
            403,
        )
        for name in ("viewer", "emp1"):
            h = self.login(name)
            self.assertEqual(
                self.client.put(PATH, headers=h, json={"row_version": 0, "config": {}}).status_code,
                403,
            )
        h = self.login("foreign", self.ids["other"])
        self.assertEqual(
            self.client.put(
                PATH, headers=h, json={"row_version": 0, "config": {"bindings": [b]}}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(
                PATH + f"/{b['entry_id']}/access",
                headers=h,
                json={"row_version": 0, "enabled": True, "audience": "all"},
            ).status_code,
            404,
        )

    def test_acl_requires_explicit_organizations_and_is_audited_and_versioned(self):
        b, _ = self.tool()
        h = self.login("admin")
        url = PATH + f"/{b['entry_id']}/access"
        self.assertEqual(
            self.client.put(
                url, headers=h, json={"row_version": 0, "enabled": True, "audience": "orgs"}
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.put(
                url,
                headers=h,
                json={
                    "row_version": 0,
                    "enabled": True,
                    "audience": "orgs",
                    "organization_ids": [str(uuid4())],
                },
            ).status_code,
            404,
        )
        self.acl(b)
        h = self.login("admin")
        self.assertEqual(
            self.client.put(url, headers=h, json={"row_version": 0, "enabled": False}).status_code,
            409,
        )
        with self.session_factory() as db:
            self.assertIsNotNone(
                db.scalar(
                    select(AuditEvent).where(AuditEvent.action == "portal_resources.access_changed")
                )
            )

    def test_published_resource_is_granted_to_all_by_default_and_can_be_revoked(self):
        b, name = self.tool()
        ctx = self.principal([b])
        self.publish([b])
        with self.session_factory() as db:
            self.assertIn(b["entry_id"], allowed_bindings(db, ctx.tenant_id, ctx.run_id))
            authorize_tool(db, ctx, name)
        self.acl(b, enabled=False)
        with self.session_factory() as db:
            with self.assertRaises(ApiError):
                authorize_tool(db, ctx, name)
        self.publish([])  # publication is still required even with the default grant
        with self.session_factory() as db:
            self.assertEqual(allowed_bindings(db, ctx.tenant_id, ctx.run_id), {})

    def test_revocation_is_immediate_even_in_a_retained_executor_session(self):
        b, name = self.tool()
        ctx = self.principal([b])
        self.publish([b])
        self.acl(b)
        with self.session_factory() as db:
            authorize_tool(db, ctx, name)
            self.acl(b, enabled=False)
            with self.assertRaises(ApiError):
                authorize_tool(db, ctx, name)

    def test_rollback_does_not_restore_revoked_employee_access(self):
        b, _ = self.tool()
        first = self.publish([b])
        self.acl(b)
        self.publish([])
        restored = self.publish(None, rollback=first["live_version_id"])
        self.assertNotEqual(first["live_version_id"], restored["live_version_id"])
        with self.session_factory() as db:
            self.assertFalse(
                db.get(PortalResourceAccess, (self.ids["tenant"], UUID(b["entry_id"]))).enabled
            )

    def test_old_conversations_do_not_acquire_newly_authorized_resources(self):
        b, _ = self.tool()
        ctx = self.principal([])
        self.publish([b])
        self.acl(b)
        with self.session_factory() as db:
            self.assertEqual(allowed_bindings(db, ctx.tenant_id, ctx.run_id), {})

    def test_member_disabled_source_disabled_and_org_scope_are_checked_at_execution(self):
        b, name = self.tool()
        ctx = self.principal([b])
        self.publish([b])
        self.acl(b)
        with self.session_factory.begin() as db:
            org = Organization(tenant_id=ctx.tenant_id, name="Unrelated")
            db.add(org)
            db.flush()
            org_id = org.id
        self.acl(b, audience="orgs", orgs=[str(org_id)])
        with self.session_factory() as db:
            self.assertEqual(allowed_bindings(db, ctx.tenant_id, ctx.run_id), {})
        self.acl(b)
        with self.session_factory.begin() as db:
            member = db.scalar(select(Membership).where(Membership.user_id == self.ids["emp1"]))
            member.status = "inactive"
        with self.session_factory() as db:
            with self.assertRaises(ApiError):
                authorize_tool(db, ctx, name)

    def test_executed_tool_succeeds_then_never_calls_provider_after_revoke(self):
        b, name = self.tool()
        ctx = self.principal([b])
        ctx.allowed = frozenset({name})
        self.publish([b])
        self.acl(b)
        spec = ToolSpec(name, "skill", UUID(name.split(":")[1]), {"type": "object"})
        with patch.dict(
            PROVIDERS,
            {
                "skill": type(
                    "Provider",
                    (),
                    {
                        "lookup": lambda *args: spec,
                        "execute": lambda *args: ToolOutput("actual test executor"),
                    },
                )()
            },
        ):
            with self.session_factory() as db:
                self.assertEqual(invoke_tool(db, ctx, name).status, "ok")
            self.acl(b, enabled=False)
            with self.session_factory() as db:
                self.assertEqual(invoke_tool(db, ctx, name).code, "portal.resource_denied")

    def test_revoked_resource_is_not_in_recall_or_discovery(self):
        b, _ = self.tool()
        ctx = self.principal([b])
        self.publish([b])
        self.acl(b)
        with self.session_factory() as db:
            entry = db.get(CapabilityEntry, UUID(b["entry_id"]))
            self.assertEqual(len(filter_entries(db, ctx.tenant_id, ctx.run_id, [entry])), 1)
        self.acl(b, enabled=False)
        with self.session_factory() as db:
            self.assertEqual(filter_entries(db, ctx.tenant_id, ctx.run_id, [entry]), [])

    def test_approval_wait_does_not_preserve_revoked_authority(self):
        from zhideck.approvals import apply_approved, ensure_policies
        from zhideck.models.approvals import ApprovalRequest

        b, name = self.tool()
        ctx = self.principal([b])
        ctx.allowed = frozenset({name})
        self.publish([b])
        self.acl(b)
        with self.session_factory.begin() as db:
            db.get(CapabilityEntry, UUID(b["entry_id"])).approval_mode = "always"
            ensure_policies(db, ctx.tenant_id)["tool_call"].enabled = True
        calls = []
        spec = ToolSpec(name, "skill", UUID(name.split(":")[1]), {"type": "object"})

        class Provider:
            def lookup(self, *args):
                return spec

            def execute(self, *args):
                calls.append(True)
                return ToolOutput("executed")

        with patch.dict(PROVIDERS, {"skill": Provider()}):
            with self.session_factory() as db:
                result = invoke_tool(db, ctx, name)
                self.assertEqual(result.code, "tool.approval_pending")
                request_id = db.scalar(select(ApprovalRequest.id))
            self.acl(b, enabled=False)
            with self.session_factory() as db:
                request = db.get(ApprovalRequest, request_id)
                request.status, request.apply_status = "approved", "pending"
                db.commit()
                apply_approved(db, {"approval_id": str(request_id)})
                db.commit()
                db.refresh(request)
                self.assertEqual(request.apply_status, "failed")
            self.assertEqual(calls, [])

    def test_plan_downgrade_and_source_disable_prevent_execution(self):
        from zhideck.models.plans import TenantSubscription

        b, name = self.tool()
        ctx = self.principal([b])
        self.publish([b])
        self.acl(b)
        with self.session_factory.begin() as db:
            subscription = db.scalar(
                select(TenantSubscription).where(
                    TenantSubscription.tenant_id == ctx.tenant_id,
                    TenantSubscription.is_current.is_(True),
                )
            )
            subscription.entitlements = {**subscription.entitlements, "skills": False}
        with self.session_factory() as db:
            with self.assertRaises(ApiError):
                authorize_tool(db, ctx, name)
        with self.session_factory.begin() as db:
            subscription = db.scalar(
                select(TenantSubscription).where(
                    TenantSubscription.tenant_id == ctx.tenant_id,
                    TenantSubscription.is_current.is_(True),
                )
            )
            subscription.entitlements = {**subscription.entitlements, "skills": True}
            db.get(Capability, UUID(name.split(":")[1])).status = "disabled"
        with self.session_factory() as db:
            with self.assertRaises(ApiError):
                authorize_tool(db, ctx, name)

    def test_seat_recovery_is_checked_by_background_execution(self):
        from zhideck.models.plans import TenantSubscription
        from zhideck.models.portal_seats import PortalSeatAssignment

        b, name = self.tool()
        ctx = self.principal([b])
        self.publish([b])
        self.acl(b)
        with self.session_factory.begin() as db:
            sub = db.scalar(
                select(TenantSubscription).where(
                    TenantSubscription.tenant_id == ctx.tenant_id,
                    TenantSubscription.is_current.is_(True),
                )
            )
            sub.entitlements = {**sub.entitlements, "portal_mode": "named"}
            sub.quotas = {**sub.quotas, "portal_seats": 10}
            db.add(
                PortalSeatAssignment(
                    tenant_id=ctx.tenant_id,
                    user_id=self.ids["emp1"],
                    status="assigned",
                    source="manual",
                )
            )
        with self.session_factory() as db:
            authorize_tool(db, ctx, name)
            with self.session_factory.begin() as other:
                row = other.scalar(
                    select(PortalSeatAssignment).where(
                        PortalSeatAssignment.user_id == self.ids["emp1"]
                    )
                )
                row.status, row.excluded = "none", True
            with self.assertRaises(ApiError):
                authorize_tool(db, ctx, name)

    def test_employee_organization_intersection_is_not_console_permission(self):
        b, name = self.tool()
        with self.session_factory.begin() as db:
            root = db.scalar(
                select(Organization).where(Organization.tenant_id == self.ids["tenant"])
            )
            a = Organization(tenant_id=root.tenant_id, parent_id=root.id, name="A")
            z = Organization(tenant_id=root.tenant_id, parent_id=root.id, name="Z")
            db.add_all([a, z])
            db.flush()
            for username, org in (("emp1", a), ("emp2", z)):
                db.scalar(
                    select(Membership).where(Membership.user_id == self.ids[username])
                ).organization_id = org.id
            a_id = str(a.id)
        first = self.principal([b], "emp1")
        second = self.principal([b], "emp2")
        self.publish([b])
        self.acl(b, audience="orgs", orgs=[a_id])
        with self.session_factory() as db:
            authorize_tool(db, first, name)
            with self.assertRaises(ApiError):
                authorize_tool(db, second, name)

    def test_global_budget_includes_delegated_tool_calls(self):
        from zhideck.models.portal_resources import PortalResourceSettings, PortalResourceVersion
        from zhideck.portal_resource_runtime import reserve_call

        b, _ = self.tool()
        ctx = self.principal([b])
        self.publish([b])
        self.acl(b)
        with self.session_factory.begin() as db:
            row = PortalResourceSettings(scope="platform", draft={}, row_version=0)
            db.add(row)
            db.flush()
            version = PortalResourceVersion(
                scope="platform",
                sequence=1,
                config={"max_tool_calls": 1},
                actor_id=self.ids["admin"],
            )
            db.add(version)
            db.flush()
            row.live_version_id = version.id
        with self.session_factory() as db:
            reserve_call(db, ctx)
            ctx.depth = 2
            with self.assertRaises(ApiError) as error:
                reserve_call(db, ctx)
            self.assertEqual(error.exception.code, "tool.limit_reached")

    def test_delegation_requires_visible_listed_app_and_frozen_version(self):
        with self.session_factory() as db:
            entry = db.scalar(
                select(CapabilityEntry).where(
                    CapabilityEntry.kind == "agent",
                    CapabilityEntry.source_id == UUID(self.assistant_id),
                )
            )
            binding = {
                "entry_id": str(entry.id),
                "version": service.token(db, entry),
                "app_id": self.app_id,
            }
        ctx = self.principal([binding])
        self.publish([binding])
        self.acl(binding)
        name = "agent:" + self.assistant_id
        with self.session_factory() as db:
            authorize_tool(db, ctx, name)
        self.set_app(status="delisted")
        with self.session_factory() as db:
            with self.assertRaises(ApiError):
                authorize_tool(db, ctx, name)

    def test_resources_are_visible_in_existing_dependency_checks(self):
        from zhideck.capability_catalog import references_to

        b, name = self.tool()
        self.publish([b])
        with self.session_factory() as db:
            refs = references_to(db, self.ids["tenant"], "skill", UUID(name.split(":")[1]))
            self.assertTrue(any(r.type == "portal_resources" and "live" in r.layers for r in refs))

    def knowledge(self):
        from zhideck.models.faq import Faq
        from zhideck.models.knowledge import KnowledgeBase

        with self.session_factory.begin() as db:
            root = db.scalar(
                select(Organization).where(Organization.tenant_id == self.ids["tenant"])
            )
            kb = KnowledgeBase(
                tenant_id=root.tenant_id,
                organization_id=root.id,
                name="Employee handbook",
                engine="dify",
                engine_faq_dataset_id="test-dataset",
                sync_status="synced",
            )
            db.add(kb)
            db.flush()
            db.add(
                Faq(
                    tenant_id=root.tenant_id,
                    kb_id=kb.id,
                    question="FAQ?",
                    answer="Allowed content",
                    status="published",
                    sync_status="synced",
                )
            )
            kb_id = kb.id
        with self.session_factory() as db:
            entry = db.scalar(select(CapabilityEntry).where(CapabilityEntry.source_id == kb_id))
            return {
                "entry_id": str(entry.id),
                "version": service.token(db, entry),
                "app_id": None,
            }, kb_id

    def test_knowledge_rechecks_each_search_and_drops_revoked_results(self):
        from zhideck.knowledge_mounts import resolve_knowledge_bases
        from zhideck.portal_resource_runtime import PortalRetriever
        from zhideck.runtime.retrieval import RetrievalResult, RetrievedChunk

        binding, kb_id = self.knowledge()
        ctx = self.principal([binding])
        self.publish([binding])
        self.acl(binding)
        with self.session_factory() as db:
            bases = resolve_knowledge_bases(db, ctx.tenant_id, [kb_id])
            run = db.get(Run, ctx.run_id)
        calls = []
        test = self

        class Retriever:
            def retrieve(self, **kwargs):
                calls.append(kwargs["bases"])
                test.acl(binding, enabled=False)
                return RetrievalResult(
                    [RetrievedChunk("Employee handbook", "chunk", "must not leak after revoke", 1)],
                    "stub",
                )

        wrapper = PortalRetriever(self.engine, run, Retriever())
        result = wrapper.retrieve(tenant_id=ctx.tenant_id, query="FAQ?", bases=bases, top_k=5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result.chunks, [])
        wrapper.retrieve(tenant_id=ctx.tenant_id, query="FAQ?", bases=bases, top_k=5)
        self.assertEqual(len(calls), 1)

    def test_all_tool_kinds_have_versioned_grants_and_cross_tenant_checks(self):
        from zhideck.models.capabilities import ApiPlugin, McpConnection
        from zhideck.models.flow_connections import FlowConnection

        source_ids = []
        with self.session_factory.begin() as db:
            for kind in ("mcp", "api"):
                cap = Capability(
                    tenant_id=self.ids["tenant"], kind=kind, name=kind, status="available"
                )
                db.add(cap)
                db.flush()
                cls = McpConnection if kind == "mcp" else ApiPlugin
                db.add(
                    cls(
                        capability_id=cap.id,
                        tenant_id=cap.tenant_id,
                        tools=[
                            {"name": "read", "input_schema": {"type": "object"}, "read_only": True}
                        ],
                        selected_tools=["read"],
                    )
                )
                source_ids.append(cap.id)
            for kind in ("workflow", "chatflow"):
                conn = FlowConnection(
                    tenant_id=self.ids["tenant"],
                    kind=kind,
                    name=kind,
                    base_url="https://dify.example.com/v1",
                    app_id="test",
                    status="enabled",
                )
                db.add(conn)
                db.flush()
                source_ids.append(conn.id)
        with self.session_factory() as db:
            entries = list(
                db.scalars(select(CapabilityEntry).where(CapabilityEntry.source_id.in_(source_ids)))
            )
            bindings = [
                {"entry_id": str(e.id), "version": service.token(db, e), "app_id": None}
                for e in entries
            ]
        self.assertEqual(len(bindings), 4)
        self.publish(bindings)
        for binding in bindings:
            with self.subTest(entry=binding["entry_id"]):
                self.acl(binding)
                h = self.login("foreign", self.ids["other"])
                self.assertEqual(
                    self.client.put(
                        PATH + f"/{binding['entry_id']}/access",
                        headers=h,
                        json={"row_version": 0, "enabled": True, "audience": "all"},
                    ).status_code,
                    404,
                )

    def test_unauthorized_app_and_foreign_published_version_are_not_rebound(self):
        with self.session_factory() as db:
            e = db.scalar(
                select(CapabilityEntry).where(
                    CapabilityEntry.kind == "agent",
                    CapabilityEntry.source_id == UUID(self.assistant_id),
                )
            )
            binding = {"entry_id": str(e.id), "version": str(uuid4()), "app_id": self.app_id}
        h = self.login("admin")
        result = self.client.post(
            PATH + "/preview", headers=h, json={"row_version": 0, "config": {"bindings": [binding]}}
        )
        self.assertFalse(result.json()["can_publish"])
        binding["app_id"] = str(uuid4())
        self.assertEqual(
            self.client.post(
                PATH + "/preview",
                headers=h,
                json={"row_version": 0, "config": {"bindings": [binding]}},
            ).status_code,
            404,
        )


    def test_access_defaults_to_company_wide_before_any_grant_is_saved(self):
        b, _ = self.tool()
        state = self.client.get(PATH, headers=self.login("admin")).json()
        option = next(option for option in state["options"] if option["entry_id"] == b["entry_id"])
        self.assertEqual((option["access"]["enabled"], option["access"]["audience"]), (True, "all"))

    def test_employee_picker_lists_published_resources_by_kind(self):
        skill, _ = self.tool()
        knowledge, _ = self.knowledge()
        self.publish([skill, knowledge])  # no explicit ACL: published resources are visible to all employees
        response = self.client.get("/api/v1/portal/me/agent-resources", headers=self.emp())
        self.assertEqual(response.status_code, 200, response.text)
        items = response.json()["items"]
        self.assertEqual({item["kind"] for item in items}, {"skill", "kb"})
        self.assertIn("Authorized task", [item["name"] for item in items])
        self.assertIn("Employee handbook", [item["name"] for item in items])

    def test_employee_picker_hides_resources_without_access(self):
        skill, _ = self.tool()
        self.publish([skill])
        self.acl(skill, enabled=False, audience="all")
        response = self.client.get("/api/v1/portal/me/agent-resources", headers=self.emp())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"], [])


def load_tests(loader, _tests, _pattern):
    return unittest.TestSuite(
        loader.loadTestsFromName(name, PortalResourceTests)
        for name in PortalResourceTests.__dict__
        if name.startswith("test_")
    )
