"""T-080: live conversations, preview and detail, feedback and CSAT, the quality score, and the monthly count."""

import json
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import select

import test_channels
from test_webhooks import PASSWORD, Base_
from zhideck import conversation_quality as quality
from zhideck import conversations as conv
from zhideck.config import settings
from zhideck.models import AuditEvent, Membership, Organization, TenantRole, User
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation, EndUser, Message
from zhideck.models.jobs import Job, RunEvent
from zhideck.models.memory import EndUserMemory
from zhideck.models.runtime import Run
from zhideck.models.testcases import AssistantTestCase
from zhideck.security import hash_password

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


class Fixture(Base_):
    """Two tenants; in "mine": two organizations with one agent each, a member scoped to the first organization, a viewer and an admin."""

    def setUp(self) -> None:
        super().setUp()
        with self.session_factory.begin() as db:
            tenant = self.ids["mine"]
            org_a, org_b = Organization(tenant_id=tenant, name="OrgA"), Organization(tenant_id=tenant, name="OrgB")
            db.add_all([org_a, org_b])
            db.flush()
            org = org_a.id
            self.agents = {}
            for name, owner in (("alpha", org_a.id), ("beta", org_b.id)):
                assistant = Assistant(tenant_id=tenant, organization_id=owner, name=name, draft_config={}, visibility="own_org")
                db.add(assistant)
                db.flush()
                self.agents[name] = assistant.id
            other_org = db.scalar(select(Membership.organization_id).where(Membership.tenant_id == self.ids["other"]))
            theirs = Assistant(tenant_id=self.ids["other"], organization_id=other_org, name="theirs", draft_config={})
            db.add(theirs)
            db.flush()
            self.agents["theirs"] = theirs.id
            role = TenantRole(tenant_id=tenant, name="org-a-only", scope="organization", scope_organization_id=org_a.id, permissions={"conversations": ["view"], "assistants": ["view"], "annotations": ["view", "edit"]})
            db.add(role)
            db.flush()
            scoped = User(email="scoped@mine.example.com", display_name="scoped", password_hash=hash_password(PASSWORD))
            db.add(scoped)
            db.flush()
            db.add(Membership(tenant_id=tenant, user_id=scoped.id, organization_id=org, role="operator", custom_role_id=role.id))

    def conversation(self, agent: str = "alpha", *, code: str = "mine", status: str = "in_progress", source: str = "website", user: str = "Alice", minutes_ago: int = 5, **fields) -> Conversation:
        with self.session_factory.begin() as db:
            end_user = EndUser(tenant_id=self.ids[code], channel_type=source, external_id=f"id-{uuid4().hex[:8]}", name=user)
            db.add(end_user)
            db.flush()
            row = Conversation(
                tenant_id=self.ids[code], assistant_id=self.agents[agent], source=source, environment=fields.pop("environment", "production"), end_user_id=end_user.id, end_user_name=user,
                status=status, turns=fields.pop("turns", 1), started_at=datetime.now(UTC) - timedelta(minutes=minutes_ago + 1), last_active_at=datetime.now(UTC) - timedelta(minutes=minutes_ago), **fields,
            )
            db.add(row)
            db.flush()
            return row

    def say(self, conversation: Conversation, role: str, text: str, **fields) -> Message:
        with self.session_factory.begin() as db:
            seq = (db.scalar(select(Message.seq).where(Message.conversation_id == conversation.id).order_by(Message.seq.desc())) or 0) + 1
            message = Message(tenant_id=conversation.tenant_id, conversation_id=conversation.id, seq=seq, role=role, content=text, **fields)
            db.add(message)
            db.flush()
            return message

    def get(self, headers, path: str, **params):
        return self.client.get(f"/api/v1{path}", params=params, headers=headers)

    def items(self, headers, **params) -> list[dict]:
        response = self.get(headers, "/live-conversations", **params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["items"]


class ListTests(Fixture):
    def test_the_list_filters_by_search_agent_time_channel_status_and_environment(self) -> None:
        admin = self.login()
        a = self.conversation("alpha", user="Alice Wang", status="resolved")
        b = self.conversation("beta", user="Bob Li", source="h5")
        old = self.conversation("alpha", user="Old Olga", minutes_ago=60 * 24 * 3)
        dev = self.conversation("alpha", user="Dev Dan", environment="development")
        ids = lambda **p: {i["id"] for i in self.items(admin, **p)}  # noqa: E731
        self.assertEqual(ids(), {str(a.id), str(b.id)})  # the last 24 hours, in production
        self.assertEqual(ids(q="alice"), {str(a.id)})
        self.assertEqual(ids(q=str(b.id)), {str(b.id)})  # a conversation id
        with self.session_factory() as db:
            identity = db.get(EndUser, a.end_user_id).external_id
        self.assertEqual(ids(q=identity), {str(a.id)})  # or the visitor's identity
        self.assertEqual(ids(assistant_ids=str(self.agents["beta"])), {str(b.id)})
        self.assertEqual(ids(channel="h5"), {str(b.id)})
        self.assertEqual(ids(status="resolved"), {str(a.id)})
        self.assertEqual(ids(range="7d"), {str(a.id), str(b.id), str(old.id)})
        self.assertEqual(ids(range="1h", q="alice"), {str(a.id)})
        self.assertEqual(ids(environment="development"), {str(dev.id)})  # the top bar's environment
        self.assertEqual(self.get(admin, "/live-conversations", range="century").status_code, 422)

    def test_the_status_bar_counts_each_status_under_the_other_filters(self) -> None:
        admin = self.login()
        for status in ("in_progress", "in_progress", "resolved", "handoff", "abandoned"):
            self.conversation("alpha", status=status)
        self.conversation("beta", status="resolved")
        page = self.get(admin, "/live-conversations", assistant_ids=str(self.agents["alpha"]), status="resolved").json()
        self.assertEqual(page["counts"], {"in_progress": 2, "handoff": 1, "resolved": 1, "abandoned": 1})  # all statuses of alpha, though the rows are the resolved one
        self.assertEqual((page["total"], len(page["items"])), (1, 1))

    def test_rows_are_newest_activity_first_and_paged(self) -> None:
        admin = self.login()
        rows = [self.conversation(user=f"U{n}", minutes_ago=n * 10) for n in range(1, 4)]
        self.assertEqual([i["user_label"] for i in self.items(admin)], ["U1", "U2", "U3"])
        page = self.get(admin, "/live-conversations", limit=2, offset=2).json()
        self.assertEqual((page["total"], [i["id"] for i in page["items"]]), (3, [str(rows[2].id)]))

    def test_quality_and_latency_show_when_known_and_a_running_conversation_has_none(self) -> None:
        admin = self.login()
        scored = self.conversation(status="resolved", quality_score=82, intent="退货")
        running = self.conversation()
        with self.session_factory.begin() as db:
            for ms in (1000, 3000):
                db.add(Run(tenant_id=self.ids["mine"], assistant_id=self.agents["alpha"], conversation_id=scored.id, status="succeeded", latency_ms=ms, config={}, input={}))
        rows = {i["id"]: i for i in self.items(admin)}
        self.assertEqual((rows[str(scored.id)]["quality_score"], rows[str(scored.id)]["latency_ms"], rows[str(scored.id)]["intent"]), (82, 2000, "退货"))
        self.assertEqual((rows[str(running.id)]["quality_score"], rows[str(running.id)]["latency_ms"]), (None, None))  # shown as “—”

    def test_members_only_see_their_scope_and_never_other_tenants_or_portal_conversations(self) -> None:
        a, b = self.conversation("alpha"), self.conversation("beta")
        self.conversation("theirs", code="other")
        self.conversation("alpha", source="portal")
        scoped = self.login("scoped")
        self.assertEqual({i["id"] for i in self.items(scoped)}, {str(a.id)})  # beta is outside the role's organization
        self.assertEqual(self.get(scoped, f"/live-conversations/{b.id}").status_code, 404)
        self.assertEqual(self.get(scoped, f"/live-conversations/{b.id}/preview").status_code, 404)
        admin = self.login()
        self.assertEqual({i["id"] for i in self.items(admin)}, {str(a.id), str(b.id)})
        other = self.login("admin", "other")
        self.assertEqual(self.get(other, f"/live-conversations/{a.id}").status_code, 404)  # another tenant's conversation looks like none
        self.assertEqual(len(self.items(other)), 1)

    def test_everyone_with_the_view_permission_may_read_the_list(self) -> None:
        self.conversation()
        self.assertEqual(len(self.items(self.login("viewer"))), 1)


class PreviewAndDetailTests(Fixture):
    def test_the_preview_shows_the_latest_question_and_each_stage_with_its_time(self) -> None:
        admin = self.login()
        c = self.conversation(status="resolved", country="CN")
        self.say(c, "user", "第一个问题")
        self.say(c, "assistant", "第一个回答")
        self.say(c, "user", "我的订单到哪了")
        with self.session_factory.begin() as db:
            run = Run(tenant_id=self.ids["mine"], assistant_id=self.agents["alpha"], conversation_id=c.id, status="succeeded", config={}, input={}, trace_url="https://langfuse.example/trace/abc")
            db.add(run)
            db.flush()
            run_id = run.id
            events = [
                {"type": "step", "name": "pii_input", "status": "started"}, {"type": "step", "name": "pii_input", "status": "completed", "duration_ms": 28, "hits": []},
                {"type": "step", "name": "route", "status": "started"},
                {"type": "step", "name": "route", "status": "completed", "duration_ms": 184, "route": {"path": "A", "target": {"name": "查询订单"}}},
                {"type": "step", "name": "execute", "status": "completed", "duration_ms": 412, "retrieval_mode": "faq"},
            ]
            for seq, data in enumerate(events, start=1):
                db.add(RunEvent(tenant_id=self.ids["mine"], run_id=run.id, seq=seq, type="step", data=data))
        shown = self.get(admin, f"/live-conversations/{c.id}/preview").json()
        self.assertEqual((shown["last_question"], shown["run_id"], shown["trace_available"], shown["country"]), ("我的订单到哪了", str(run_id), True, "CN"))
        steps = {s["name"]: s for s in shown["steps"]}
        self.assertEqual((steps["pii_input"]["duration_ms"], steps["pii_input"]["detail"]), (28, "已通过"))
        self.assertEqual((steps["route"]["detail"], steps["route"]["duration_ms"]), ("路径 A · 查询订单", 184))
        self.assertEqual(steps["execute"]["detail"], "检索：faq")
        self.assertEqual([s["name"] for s in shown["steps"]], ["pii_input", "route", "execute"])

    def test_the_detail_carries_the_dialogue_the_user_the_metadata_and_the_memory_rights(self) -> None:
        admin = self.login()
        c = self.conversation(status="resolved", quality_score=80, quality_detail={"understanding": 90, "grounded": 70, "resolved": 80}, tokens=420, csat=Decimal("0.50"), assistant_version="v1.0")
        self.say(c, "user", "你好")
        reply = self.say(c, "assistant", "您好", feedback="up", citations=[{"document": "FAQ"}], trace_id="t1")
        shown = self.get(admin, f"/live-conversations/{c.id}").json()
        self.assertEqual([m["role"] for m in shown["messages"]], ["user", "assistant"])
        self.assertEqual((shown["messages"][1]["id"], shown["messages"][1]["feedback"], shown["messages"][1]["trace_id"]), (str(reply.id), "up", "t1"))
        self.assertEqual((shown["meta"]["quality_score"], shown["meta"]["quality_detail"], shown["meta"]["tokens"], shown["meta"]["csat"], shown["meta"]["assistant_version"]), (80, {"understanding": 90, "grounded": 70, "resolved": 80}, 420, 0.5, "v1.0"))
        self.assertEqual((shown["assistant_name"], shown["user"]["name"], shown["can_intervene"], shown["can_export"]), ("alpha", "Alice", True, True))
        viewer = self.get(self.login("viewer"), f"/live-conversations/{c.id}").json()
        self.assertEqual((viewer["can_intervene"], viewer["can_export"], viewer["can_delete_memory"]), (False, False, False))

    def test_a_viewer_reads_personal_data_masked_even_where_it_is_stored_in_clear(self) -> None:
        c = self.conversation(user="手机用户")
        self.say(c, "user", "我的手机号是 13800138000，邮箱 a.b@example.com")
        admin_view = self.get(self.login(), f"/live-conversations/{c.id}").json()["messages"][0]["content"]
        viewer_view = self.get(self.login("viewer"), f"/live-conversations/{c.id}").json()
        self.assertIn("13800138000", admin_view)
        self.assertNotIn("13800138000", viewer_view["messages"][0]["content"])
        self.assertNotIn("a.b@example.com", viewer_view["messages"][0]["content"])
        self.assertNotIn("13800138000", self.get(self.login("viewer"), f"/live-conversations/{c.id}/preview").json()["last_question"])
        identity = viewer_view["user"]["identity"]
        self.assertIn("•", identity)  # the visitor's identity on the channel is masked too

    def test_the_visitors_memory_can_be_read_and_one_entry_deleted_with_an_audit_trail(self) -> None:
        c = self.conversation()
        with self.session_factory.begin() as db:
            for assistant_id, text in ((self.agents["alpha"], "喜欢乌龙茶"), (None, "住在上海"), (self.agents["beta"], "beta 的记忆")):
                db.add(EndUserMemory(tenant_id=self.ids["mine"], end_user_id=c.end_user_id, assistant_id=assistant_id, file="memory", type="preference", content=text))
            theirs = EndUser(tenant_id=self.ids["mine"], channel_type="website", external_id="someone-else", name="Eve")
            db.add(theirs)
            db.flush()
            db.add(EndUserMemory(tenant_id=self.ids["mine"], end_user_id=theirs.id, assistant_id=None, file="profile", content="别人的"))
        admin = self.login()
        items = self.get(admin, f"/live-conversations/{c.id}/memory").json()["items"]
        self.assertEqual(sorted(i["content"] for i in items), ["住在上海", "喜欢乌龙茶"])  # this agent's and the shared profile; not beta's, not another visitor's
        gone = self.client.delete(f"/api/v1/live-conversations/{c.id}/memory/{items[0]['id']}", headers=admin)
        self.assertEqual(gone.status_code, 204, gone.text)
        self.assertEqual(len(self.get(admin, f"/live-conversations/{c.id}/memory").json()["items"]), 1)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(AuditEvent.action).where(AuditEvent.action == "memory.entry_deleted")), "memory.entry_deleted")
        viewer = self.login("viewer")
        self.assertEqual(self.client.delete(f"/api/v1/live-conversations/{c.id}/memory/{items[1]['id']}", headers=viewer).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/v1/live-conversations/{c.id}/memory/{uuid4()}", headers=self.login()).status_code, 404)


class AnnotationTests(Fixture):
    def test_create_list_filter_resolve_and_delete_annotation(self) -> None:
        admin = self.login()
        conversation = self.conversation(status="resolved")
        reply = self.say(conversation, "assistant", "错误的回答")
        created = self.client.post("/api/v1/annotations", headers=admin, json={
            "conversation_id": str(conversation.id),
            "message_id": str(reply.id),
            "label": "incorrect_answer",
            "note": "应该说明退货条件",
        })
        self.assertEqual(created.status_code, 201, created.text)
        item = created.json()
        self.assertEqual((item["label"], item["status"], item["assistant_name"]), ("incorrect_answer", "pending", "alpha"))

        page = self.get(admin, "/annotations", label="incorrect_answer", status="pending")
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(page.json()["total"], 1)
        detail = self.get(admin, f"/live-conversations/{conversation.id}/annotations")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()[0]["message_id"], str(reply.id))

        resolved = self.client.post(f"/api/v1/annotations/{item['id']}/resolve", headers=admin)
        self.assertEqual(resolved.status_code, 200, resolved.text)
        self.assertEqual(resolved.json()["status"], "resolved")
        deleted = self.client.delete(f"/api/v1/annotations/{item['id']}", headers=admin)
        self.assertEqual(deleted.status_code, 204, deleted.text)
        self.assertEqual(self.get(admin, "/annotations").json()["total"], 0)

    def test_permissions_and_cross_tenant_are_enforced(self) -> None:
        conversation = self.conversation()
        reply = self.say(conversation, "assistant", "回答")
        payload = {"conversation_id": str(conversation.id), "message_id": str(reply.id), "label": "correct", "note": None}

        viewer = self.login("viewer")
        self.assertEqual(self.client.post("/api/v1/annotations", headers=viewer, json=payload).status_code, 403)
        self.assertEqual(self.get(viewer, "/annotations").status_code, 200)

        theirs = self.conversation("theirs", code="other")
        other_reply = self.say(theirs, "assistant", "别人的回答")
        other_payload = {"conversation_id": str(theirs.id), "message_id": str(other_reply.id), "label": "correct"}
        admin = self.login()
        self.assertEqual(self.client.post("/api/v1/annotations", headers=admin, json=other_payload).status_code, 404)
        detail = self.get(admin, f"/live-conversations/{conversation.id}")
        self.assertTrue(detail.json()["can_annotate"])

    def test_wrong_message_role_and_wrong_message_conversation_are_rejected(self) -> None:
        admin = self.login()
        conversation = self.conversation()
        user_message = self.say(conversation, "user", "用户问题")
        user_payload = {"conversation_id": str(conversation.id), "message_id": str(user_message.id), "label": "correct"}
        self.assertEqual(self.client.post("/api/v1/annotations", headers=admin, json=user_payload).status_code, 422)

        other = self.conversation()
        other_reply = self.say(other, "assistant", "另一会话回复")
        wrong_payload = {"conversation_id": str(conversation.id), "message_id": str(other_reply.id), "label": "incorrect_answer"}
        self.assertEqual(self.client.post("/api/v1/annotations", headers=admin, json=wrong_payload).status_code, 404)

    def test_incorrect_answer_can_create_a_test_case(self) -> None:
        admin = self.login()
        conversation = self.conversation()
        self.say(conversation, "user", "退款多久到账")
        reply = self.say(conversation, "assistant", "可能三天")
        created = self.client.post("/api/v1/annotations", headers=admin, json={
            "conversation_id": str(conversation.id), "message_id": str(reply.id),
            "label": "incorrect_answer", "note": "时效答错",
        }).json()
        test_case = self.client.post(f"/api/v1/annotations/{created['id']}/test-case", headers=admin, json={
            "name": "退款时效回归",
            "expected": "应说明正式退款时效",
        })
        self.assertEqual(test_case.status_code, 201, test_case.text)
        body = test_case.json()
        self.assertEqual((body["input"], body["expected"], body["type"]), ("退款多久到账", "应说明正式退款时效", "knowledge"))

    def test_organization_scoped_member_cannot_list_or_process_other_org_annotation(self) -> None:
        admin = self.login()
        beta = self.conversation("beta")
        beta_reply = self.say(beta, "assistant", "beta 回复")
        created = self.client.post("/api/v1/annotations", headers=admin, json={
            "conversation_id": str(beta.id),
            "message_id": str(beta_reply.id),
            "label": "missing_knowledge",
        })
        self.assertEqual(created.status_code, 201, created.text)

        scoped = self.login("scoped")
        page = self.get(scoped, "/annotations")
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(page.json()["total"], 0)
        self.assertEqual(self.client.post(f"/api/v1/annotations/{created.json()['id']}/resolve", headers=scoped).status_code, 404)

    def test_test_case_generation_enforces_assistant_limit(self) -> None:
        admin = self.login()
        conversation = self.conversation()
        self.say(conversation, "user", "退款问题")
        reply = self.say(conversation, "assistant", "错误回答")
        created = self.client.post("/api/v1/annotations", headers=admin, json={
            "conversation_id": str(conversation.id),
            "message_id": str(reply.id),
            "label": "incorrect_answer",
        }).json()
        with self.session_factory.begin() as db:
            from zhideck.test_cases import MAX_CASES_PER_ASSISTANT
            for index in range(MAX_CASES_PER_ASSISTANT):
                db.add(AssistantTestCase(
                    tenant_id=self.ids["mine"],
                    assistant_id=self.agents["alpha"],
                    name=f"existing-{index}",
                    input="x",
                    expected="y",
                    type="knowledge",
                ))
        response = self.client.post(
            f"/api/v1/annotations/{created['id']}/test-case",
            headers=admin,
            json={"expected": "正确答案"},
        )
        self.assertEqual(response.status_code, 409, response.text)

    def test_generated_assets_are_idempotent_and_resolve_the_annotation(self) -> None:
        admin = self.login()
        conversation = self.conversation()
        self.say(conversation, "user", "什么是退款")
        reply = self.say(conversation, "assistant", "不知道")
        created = self.client.post("/api/v1/annotations", headers=admin, json={
            "conversation_id": str(conversation.id),
            "message_id": str(reply.id),
            "label": "missing_knowledge",
        }).json()
        with self.session_factory.begin() as db:
            from zhideck.models import Organization
            root = db.scalar(select(Organization.id).where(Organization.tenant_id == self.ids["mine"]))
            from zhideck.models.knowledge import KnowledgeBase
            kb = KnowledgeBase(
                tenant_id=self.ids["mine"], organization_id=root, name="退款知识",
                description="退款", kb_type="standard", engine="dify",
            )
            db.add(kb)
            db.flush()
            kb_id = kb.id
        first = self.client.post(f"/api/v1/annotations/{created['id']}/faq-draft", headers=admin, json={"kb_id": str(kb_id)})
        self.assertEqual(first.status_code, 201, first.text)
        second = self.client.post(f"/api/v1/annotations/{created['id']}/faq-draft", headers=admin, json={"kb_id": str(kb_id)})
        self.assertEqual(second.status_code, 409, second.text)
        detail = self.get(admin, f"/live-conversations/{conversation.id}/annotations").json()
        self.assertEqual(detail[0]["status"], "resolved")
        self.assertEqual(detail[0]["generated_faq_id"], first.json()["id"])

    def test_test_case_generation_is_idempotent(self) -> None:
        admin = self.login()
        conversation = self.conversation()
        self.say(conversation, "user", "退款多久")
        reply = self.say(conversation, "assistant", "不知道")
        created = self.client.post("/api/v1/annotations", headers=admin, json={
            "conversation_id": str(conversation.id),
            "message_id": str(reply.id),
            "label": "incorrect_answer",
        }).json()
        first = self.client.post(f"/api/v1/annotations/{created['id']}/test-case", headers=admin, json={
            "expected": "说明退款时效",
        })
        self.assertEqual(first.status_code, 201, first.text)
        second = self.client.post(f"/api/v1/annotations/{created['id']}/test-case", headers=admin, json={
            "expected": "说明退款时效",
        })
        self.assertEqual(second.status_code, 409, second.text)


class FeedbackTests(test_channels.ChannelBase):
    ORIGIN = "https://www.example.com"

    """The visitor's 赞 / 踩 through the widget and the open API, and the CSAT it produces."""

    def reply_ids(self, conversation_id: str) -> list[UUID]:
        with self.session_factory() as db:
            return list(db.scalars(select(Message.id).where(Message.conversation_id == UUID(conversation_id), Message.role == "assistant").order_by(Message.seq)))

    def csat(self, conversation_id: str):
        with self.session_factory() as db:
            return db.get(Conversation, UUID(conversation_id)).csat

    def test_an_api_caller_rates_replies_and_csat_is_the_share_of_ups(self) -> None:
        key = self.create_key()["key"]
        first = self.chat(key, "你好").json()
        self.assertIsNotNone(first["message_id"])
        second = self.chat(key, "再问一个", conversation_id=first["conversation_id"]).json()
        headers = {"Authorization": f"Bearer {key}"}
        url = lambda m: f"/v1/conversations/{first['conversation_id']}/messages/{m}/feedback"  # noqa: E731
        self.assertEqual(self.client.post(url(first["message_id"]), json={"value": "up"}, headers=headers).json()["csat"], 1.0)
        self.assertEqual(self.client.post(url(second["message_id"]), json={"value": "down"}, headers=headers).json()["csat"], 0.5)
        self.assertEqual(self.csat(first["conversation_id"]), Decimal("0.50"))
        self.assertEqual(self.client.post(url(second["message_id"]), json={"value": None}, headers=headers).json()["csat"], 1.0)  # taking a rating back
        self.assertEqual(self.client.post(url(first["message_id"]), json={"value": None}, headers=headers).json()["csat"], None)  # nobody rated: no CSAT
        with self.session_factory() as db:
            self.assertIsNone(db.get(Conversation, UUID(first["conversation_id"])).csat)

    def test_only_assistant_replies_of_the_callers_own_conversations_can_be_rated(self) -> None:
        key = self.create_key()["key"]
        chat = self.chat(key, "你好").json()
        headers = {"Authorization": f"Bearer {key}"}
        with self.session_factory() as db:
            user_message = db.scalar(select(Message.id).where(Message.conversation_id == UUID(chat["conversation_id"]), Message.role == "user"))
        self.assertEqual(self.client.post(f"/v1/conversations/{chat['conversation_id']}/messages/{user_message}/feedback", json={"value": "up"}, headers=headers).status_code, 422)
        self.assertEqual(self.client.post(f"/v1/conversations/{chat['conversation_id']}/messages/{uuid4()}/feedback", json={"value": "up"}, headers=headers).status_code, 404)
        self.assertEqual(self.client.post(f"/v1/conversations/{uuid4()}/messages/{chat['message_id']}/feedback", json={"value": "up"}, headers=headers).status_code, 404)  # right message, wrong conversation
        self.assertEqual(self.client.post(f"/v1/conversations/{chat['conversation_id']}/messages/{chat['message_id']}/feedback", json={"value": "meh"}, headers=headers).status_code, 422)
        self.assertEqual(self.client.post(f"/v1/conversations/{chat['conversation_id']}/messages/{chat['message_id']}/feedback", json={"value": "up"}).status_code, 401)  # no key

    def widget_session(self, site_key: str):
        self.client.cookies.clear()
        return self.client.post("/v1/widget/session", json={"site_key": site_key}, headers={"Origin": self.ORIGIN})

    def test_a_visitor_rates_only_their_own_conversation_through_the_widget(self) -> None:
        body = {"name": "Site", "assistant_id": self.assistant_id, "environment": "production", "allowed_origins": [self.ORIGIN], "experience": {}}
        channel = self.client.post("/api/v1/channels", json=body, headers=self.admin).json()
        channel = self.client.post(f"/api/v1/channels/{channel['id']}/publish", json={}, headers=self.admin).json()
        session = self.widget_session(channel["site_key"]).json()
        self.client.cookies.clear()
        reply = self.client.post("/v1/widget/chat", json={"message": "你好"}, headers={"Authorization": f"Bearer {session['token']}", "Origin": self.ORIGIN})
        self.assertEqual(reply.status_code, 200, reply.text)
        message_id = reply.json()["message_id"]
        origin = {"Authorization": f"Bearer {session['token']}", "Origin": self.ORIGIN}
        self.client.cookies.clear()
        rated = self.client.post(f"/v1/widget/messages/{message_id}/feedback", json={"value": "down"}, headers=origin)
        self.assertEqual((rated.status_code, rated.json()["csat"]), (200, 0.0))
        other_visitor = self.widget_session(channel["site_key"]).json()  # another visitor of the same channel
        stranger = self.client.post(f"/v1/widget/messages/{message_id}/feedback", json={"value": "up"}, headers={"Authorization": f"Bearer {other_visitor['token']}", "Origin": self.ORIGIN})
        self.assertEqual(stranger.status_code, 404)  # someone else's reply looks like a missing one
        self.assertEqual(self.client.post(f"/v1/widget/messages/{message_id}/feedback", json={"value": "up"}, headers={**origin, "Origin": "https://evil.example.com"}).status_code, 403)

    def test_the_done_event_names_the_message_to_rate(self) -> None:
        key = self.create_key()["key"]
        self.client.cookies.clear()
        streamed = self.client.post(f"/v1/assistants/{self.assistant_id}/chat", json={"message": "hi", "end_user": {"id": "v1"}, "stream": True}, headers={"Authorization": f"Bearer {key}"})
        done = [json.loads(block.split("data: ", 1)[1]) for block in streamed.text.split("\n\n") if block.startswith("event: done")][0]
        self.assertIn(UUID(done["message_id"]), self.reply_ids(done["message"]["content"] and self.conversation_of(done)))

    def conversation_of(self, done: dict) -> str:
        with self.session_factory() as db:
            return str(db.scalar(select(Message.conversation_id).where(Message.id == UUID(done["message_id"]))))


class QualityTests(Fixture):
    class Judge:
        def __init__(self, answer: str) -> None:
            self.answer, self.calls = answer, []

        def invoke(self, messages):
            self.calls.append(messages)
            return SimpleNamespace(content=self.answer)

    def judged(self, **fields) -> Conversation:
        c = self.conversation(**{"status": "resolved", "turns": 2, **fields})
        self.say(c, "user", "怎么退货")
        self.say(c, "assistant", "七天内可以退", citations=[{"document": "售后制度"}])
        with self.session_factory.begin() as db:
            db.add(Run(tenant_id=c.tenant_id, assistant_id=c.assistant_id, conversation_id=c.id, status="succeeded", config={}, input={}))
        return c

    def score(self, c: Conversation, answer: str):
        judge = self.Judge(answer)
        with self.session_factory() as db:
            result = quality.score_conversation(db, c.id, llm_factory=lambda *_: judge)
        return result, judge

    def test_the_score_is_the_equal_weight_average_of_the_three_dimensions_and_is_stored(self) -> None:
        c = self.judged()
        result, judge = self.score(c, '{"understanding": 90, "grounded": 80, "resolved": 70}')
        self.assertEqual(result, {"understanding": 90, "grounded": 80, "resolved": 70})
        with self.session_factory() as db:
            row = db.get(Conversation, c.id)
            self.assertEqual((row.quality_score, row.quality_detail), (80, {"understanding": 90, "grounded": 80, "resolved": 70}))
        prompt, transcript = judge.calls[0]
        self.assertIn("understanding", prompt[1])
        self.assertIn("用户：怎么退货", transcript[1])
        self.assertIn("引用来源：售后制度", transcript[1])  # the judge sees what the answer was based on

    def test_a_conversation_is_judged_once(self) -> None:
        c = self.judged()
        self.score(c, '{"understanding": 100, "grounded": 100, "resolved": 100}')
        again, judge = self.score(c, '{"understanding": 0, "grounded": 0, "resolved": 0}')
        self.assertIsNone(again)
        self.assertEqual(judge.calls, [])  # the judge is not even asked
        with self.session_factory() as db:
            self.assertEqual(db.get(Conversation, c.id).quality_score, 100)

    def test_the_judge_can_be_replaced_and_its_wrapping_prose_is_tolerated(self) -> None:
        c = self.judged()
        result, _ = self.score(c, '评分如下：\n```json\n{"understanding": 101, "grounded": -5, "resolved": 49.6}\n```')
        self.assertEqual(result, {"understanding": 100, "grounded": 0, "resolved": 50})  # clamped to 0–100

    def test_an_unusable_answer_raises_so_the_job_is_retried_and_nothing_is_stored(self) -> None:
        c = self.judged()
        for bad in ("没有 JSON", '{"understanding": 90}', '{"understanding": "high", "grounded": 1, "resolved": 1}'):
            with self.assertRaises((ValueError, KeyError), msg=bad):
                self.score(c, bad)
        with self.session_factory() as db:
            self.assertIsNone(db.get(Conversation, c.id).quality_score)

    def test_weights_and_prompt_come_from_configuration(self) -> None:
        old = (settings.quality_weights, settings.quality_prompt)
        try:
            settings.quality_weights, settings.quality_prompt = "2,1,1", "自定义评分提示词"
            self.assertEqual(quality.combine({"understanding": 100, "grounded": 0, "resolved": 0}), 50)
            self.assertEqual(quality.prompt(), "自定义评分提示词")
            settings.quality_weights = "nonsense"
            self.assertEqual(quality.combine({"understanding": 90, "grounded": 60, "resolved": 30}), 60)  # unusable weights fall back to equal
            settings.quality_weights, settings.quality_prompt = "0,0,0", ""
            self.assertEqual(quality.combine({"understanding": 90, "grounded": 60, "resolved": 30}), 60)
            self.assertIn("understanding", quality.prompt())
        finally:
            settings.quality_weights, settings.quality_prompt = old

    def test_test_and_portal_conversations_and_empty_ones_are_not_judged(self) -> None:
        for source in ("debug", "test", "portal"):
            c = self.judged(source=source)
            self.assertIsNone(self.score(c, '{"understanding": 1, "grounded": 1, "resolved": 1}')[0], source)
        empty = self.conversation(status="resolved", turns=0)
        self.assertIsNone(self.score(empty, '{"understanding": 1, "grounded": 1, "resolved": 1}')[0])

    def test_ending_a_conversation_queues_one_idempotent_judging_job(self) -> None:
        c = self.judged(status="in_progress")
        for _ in range(2):  # ended, reopened by a new message, ended again
            with self.session_factory.begin() as db:
                conv.end_conversation(db, db.get(Conversation, c.id), datetime.now(UTC))
        with self.session_factory() as db:
            jobs = db.scalars(select(Job).where(Job.kind == "conversations.score")).all()
            self.assertEqual([j.idempotency_key for j in jobs], [f"conversations.score:{c.id}"])
        debug = self.conversation(source="debug", turns=1)
        with self.session_factory.begin() as db:
            conv.end_conversation(db, db.get(Conversation, debug.id), datetime.now(UTC))
        with self.session_factory() as db:
            self.assertEqual(len(db.scalars(select(Job).where(Job.kind == "conversations.score")).all()), 1)  # none for the debug one


class MonthlyTests(Fixture):
    def test_the_monthly_count_is_real_traffic_of_this_month_in_the_callers_scope(self) -> None:
        for _ in range(3):
            self.conversation("alpha")
        self.conversation("beta")
        self.conversation("alpha", source="debug")  # tests do not count
        self.conversation("alpha", source="portal")
        self.conversation("alpha", minutes_ago=60 * 24 * 40)  # last month
        self.assertEqual(self.get(self.login(), "/assistants/summary").json()["monthly_conversations"], 4)
        self.assertEqual(self.get(self.login("scoped"), "/assistants/summary").json()["monthly_conversations"], 3)  # only what the role may see
        self.assertEqual(self.get(self.login("admin", "other"), "/assistants/summary").json()["monthly_conversations"], 0)


if __name__ == "__main__":
    unittest.main()
