import json
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock
from uuid import UUID, uuid4

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from isolation import disable_external_integrations, stub_public_dns
from test_runtime import ScriptedChat, make_model
from zhideck import conversations as conv
from zhideck import main as beework_main
from zhideck import memory as mem
from zhideck import memory_jobs
from zhideck.db import get_db
from zhideck.models import (
    AuditEvent,
    Base,
    Membership,
    Organization,
    Tenant,
    TenantModelEnvironment,
    TenantModelSelection,
    User,
)
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation, EndUser
from zhideck.models.jobs import Job
from zhideck.models.memory import EndUserMemory
from zhideck.models.runtime import Run
from zhideck.runtime.dsl import AssistantDSLv1
from zhideck.runtime.llm import build_chat_model
from zhideck.runtime.oc import OCConfig
from zhideck.security import hash_password
from zhideck.worker.queue import claim_jobs, execute_job

PASSWORD = "correct horse battery"
NOW = datetime(2026, 10, 28, 12, 0, tzinfo=UTC)


def reply(**payload) -> ScriptedChat:
    return ScriptedChat(chunks=[json.dumps(payload, ensure_ascii=False)])


class _Sequence:
    """A model that answers one scripted reply per call (the extraction, then the comparison)."""

    def __init__(self, answers: list[str | AIMessage]) -> None:
        self.answers = list(answers)
        self.requests = []

    def invoke(self, messages, **kwargs):
        answer = self.answers[min(len(self.requests), len(self.answers) - 1)]
        self.requests.append((messages, kwargs))
        return AIMessage(content=answer) if isinstance(answer, str) else answer


class MemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        stub_public_dns()
        # A file database with one connection per session: graph nodes use their own sessions in worker
        # threads, which a shared in-memory connection (StaticPool) cannot serve safely.
        cls._db_dir = tempfile.mkdtemp(prefix="beework-test-")
        cls.engine = create_engine(
            f"sqlite:///{cls._db_dir}/test.db", connect_args={"check_same_thread": False, "timeout": 30}
        )

        @event.listens_for(cls.engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)

        def override_get_db():
            with cls.session_factory() as session:
                yield session

        beework_main.app.dependency_overrides[get_db] = override_get_db

    @classmethod
    def tearDownClass(cls) -> None:
        beework_main.app.dependency_overrides.clear()
        cls.engine.dispose()
        shutil.rmtree(cls._db_dir, ignore_errors=True)

    def setUp(self) -> None:
        raw = self.engine.raw_connection()
        raw.cursor().execute("PRAGMA foreign_keys=OFF")
        raw.close()
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        self.client = TestClient(beework_main.app)
        with self.session_factory.begin() as db:
            tenant = Tenant(name="Acme", slug="acme", plan="enterprise", seat_limit=20)
            other = Tenant(name="Other", slug="other", plan="enterprise", seat_limit=20)
            db.add_all([tenant, other])
            db.flush()
            root = Organization(tenant_id=tenant.id, name="Acme")
            other_root = Organization(tenant_id=other.id, name="Other")
            db.add_all([root, other_root])
            db.flush()
            users = {}
            for email in ("admin@example.com", "second@example.com"):
                users[email] = User(email=email, display_name=email.split("@")[0], password_hash=hash_password(PASSWORD))
                db.add(users[email])
            db.flush()
            db.add_all([
                Membership(tenant_id=tenant.id, user_id=users["admin@example.com"].id, organization_id=root.id, role="tenant_admin"),
                Membership(tenant_id=tenant.id, user_id=users["second@example.com"].id, organization_id=root.id, role="tenant_admin"),
            ])
            chat = make_model("Chat Mem")
            db.add(chat)
            db.flush()
            environment = TenantModelEnvironment(
                tenant_id=tenant.id, environment="production", gateway_sync_status="synced", gateway_key_encrypted="x"
            )
            db.add(environment)
            db.flush()
            db.add(TenantModelSelection(environment_id=environment.id, model_id=chat.id, model_type="chat", is_default=True))
            assistants = []
            for name in ("Helper", "Second Helper"):
                assistant = Assistant(
                    tenant_id=tenant.id, organization_id=root.id, name=name, description="d",
                    draft_config={"prompt": "You are helpful.", "model_id": str(chat.id)},
                )
                db.add(assistant)
                assistants.append(assistant)
            foreign_assistant = Assistant(tenant_id=other.id, organization_id=other_root.id, name="Foreign", draft_config={})
            db.add(foreign_assistant)
            db.flush()
            end_users = {}
            for key, tenant_id, external in (("a", tenant.id, "u-a"), ("b", tenant.id, "u-b"), ("foreign", other.id, "u-f")):
                end_users[key] = EndUser(tenant_id=tenant_id, channel_type="web", external_id=external, name=key)
                db.add(end_users[key])
            db.flush()
            self.ids = {
                "tenant": tenant.id, "other": other.id,
                "assistant": assistants[0].id, "assistant2": assistants[1].id, "foreign_assistant": foreign_assistant.id,
                "user_a": end_users["a"].id, "user_b": end_users["b"].id, "user_foreign": end_users["foreign"].id,
            }

    # -- helpers ----------------------------------------------------------------

    def add_memory(self, *, file="memory", text="likes tea", end_user="user_a", assistant="assistant", tenant="tenant",
                   age_days=0.0, expires_in_days: float | None = 100, kind="preference") -> UUID:
        with self.session_factory.begin() as db:
            row = EndUserMemory(
                tenant_id=self.ids[tenant], end_user_id=self.ids[end_user],
                assistant_id=None if file == "profile" else self.ids[assistant],
                file=file, type=kind if file == "memory" else None, content=text,
                created_at=NOW - timedelta(days=age_days),
                expires_at=None if expires_in_days is None else NOW + timedelta(days=expires_in_days),
            )
            db.add(row)
            db.flush()
            return row.id

    def load(self, query="tea", *, end_user="user_a", assistant="assistant", oc: OCConfig | None = None, tenant="tenant"):
        with self.session_factory() as db:
            return mem.load_memory_context(
                db, tenant_id=self.ids[tenant], end_user_id=self.ids[end_user], assistant_id=self.ids[assistant],
                oc=oc or OCConfig(), query=query, now=NOW,
            )

    def ended_conversation(self, end_user="user_a", turns=1, with_run=True, oc: dict | None = None) -> UUID:
        with self.session_factory.begin() as db:
            conversation = Conversation(
                tenant_id=self.ids["tenant"], assistant_id=self.ids["assistant"], end_user_id=self.ids[end_user],
                turns=turns, status="resolved", ended_at=NOW,
            )
            db.add(conversation)
            db.flush()
            for seq, (role, text) in enumerate((("user", "I prefer short answers, call me on 13812345678"), ("assistant", "Noted")), 1):
                db.add(conv.Message(tenant_id=self.ids["tenant"], conversation_id=conversation.id, seq=seq, role=role, content=text))
            if with_run:
                db.add(Run(
                    tenant_id=self.ids["tenant"], assistant_id=self.ids["assistant"], conversation_id=conversation.id,
                    status="succeeded", config={"prompt": "p", "model_alias": "bw-x", "oc": oc or {}},
                ))
            return conversation.id

    def extract(self, conversation_id: UUID, llm: ScriptedChat):
        with self.session_factory() as db:
            return mem.extract_conversation_memory(db, conversation_id, llm_factory=lambda *_: llm, now=NOW)

    def rows(self, **filters) -> list[EndUserMemory]:
        with self.session_factory() as db:
            statement = select(EndUserMemory).order_by(EndUserMemory.file, EndUserMemory.content)
            for key, value in filters.items():
                statement = statement.where(getattr(EndUserMemory, key) == value)
            return list(db.scalars(statement))

    # -- retrieval -----------------------------------------------------------------

    def test_relevance_beats_recency_but_recency_breaks_ties(self) -> None:
        self.add_memory(text="prefers green tea in the morning", age_days=20)
        self.add_memory(text="owns a red bicycle", age_days=1)
        self.add_memory(text="likes quiet hotels", age_days=2)
        ranked = [m["text"] for m in self.load("what tea do they drink")]
        self.assertEqual(ranked[0], "prefers green tea in the morning")
        self.assertEqual(ranked[1:], ["owns a red bicycle", "likes quiet hotels"])  # no overlap: newest first

    def test_chinese_text_is_matched_with_character_bigrams(self) -> None:
        self.add_memory(text="用户喜欢乌龙茶，不喜欢咖啡")
        self.add_memory(text="用户住在上海浦东")
        self.assertEqual(self.load("推荐一款乌龙茶")[0]["text"], "用户喜欢乌龙茶，不喜欢咖啡")

    def test_top_k_expiry_and_ordering_of_files(self) -> None:
        for index in range(6):
            self.add_memory(text=f"memory {index}", age_days=index)
        self.add_memory(text="expired fact", expires_in_days=-1)
        self.add_memory(file="profile", text="is a travel agent")
        self.add_memory(file="session", text="asked about tea last time")
        context = self.load("memory")
        self.assertEqual([m["file"] for m in context], ["UserProfile", "UserMemory", "UserMemory", "UserMemory", "Session"])
        self.assertNotIn("expired fact", [m["text"] for m in context])
        oc = OCConfig.model_validate({"memory": {"long_term": {"user_memory": {"top_k": 1}}}})
        self.assertEqual([m["file"] for m in self.load("memory", oc=oc)].count("UserMemory"), 1)

    def test_time_decay_halves_relevance_every_thirty_days(self) -> None:
        self.add_memory(text="likes tea", age_days=0)
        self.add_memory(text="likes tea too", age_days=60)
        with self.session_factory() as db:
            scores = [i.score for i in mem.KeywordMemoryRetriever().retrieve(
                db, tenant_id=self.ids["tenant"], end_user_id=self.ids["user_a"], assistant_id=self.ids["assistant"],
                file="memory", query="tea", top_k=5, now=NOW)]
        self.assertAlmostEqual(scores[1] / scores[0], 0.25 * 1.0, delta=0.05)  # two half-lives

    # -- isolation -----------------------------------------------------------------

    def test_memory_is_isolated_by_user_tenant_and_assistant(self) -> None:
        self.add_memory(text="a private to assistant one", assistant="assistant")
        self.add_memory(text="b belongs to user b", end_user="user_b")
        self.add_memory(file="profile", text="a shared profile")
        self.add_memory(text="foreign tenant secret", tenant="other", end_user="user_foreign", assistant="foreign_assistant")
        texts = lambda **kw: [m["text"] for m in self.load("a", **kw)]  # noqa: E731
        self.assertEqual(sorted(texts()), ["a private to assistant one", "a shared profile"])
        self.assertEqual(texts(assistant="assistant2"), ["a shared profile"])  # profile is shared, memory is private
        self.assertEqual([m["text"] for m in self.load("b", end_user="user_b")], ["b belongs to user b"])
        # Asking with the foreign tenant id never returns Acme's rows, and Acme's id never returns foreign rows.
        self.assertEqual(self.load("a", end_user="user_a", tenant="other"), [])
        self.assertEqual(self.load("secret", end_user="user_foreign", assistant="foreign_assistant", tenant="other"), [
            {"file": "UserMemory", "text": "foreign tenant secret"}])
        self.assertEqual([m for m in self.load("secret") if "secret" in m["text"]], [])

    def test_oc_switches_control_what_is_injected(self) -> None:
        self.add_memory(file="profile", text="profile fact")
        self.add_memory(text="memory fact")
        self.add_memory(file="session", text="session fact")

        def files(config: dict) -> list[str]:
            return [m["file"] for m in self.load("fact", oc=OCConfig.model_validate({"memory": {"long_term": config}}))]

        self.assertEqual(files({}), ["UserProfile", "UserMemory", "Session"])
        self.assertEqual(files({"enabled": False}), [])
        self.assertEqual(files({"user_profile": {"subscribe_enabled": False}}), ["UserMemory", "Session"])
        self.assertEqual(files({"user_memory": {"enabled": False}, "session": {"enabled": False}}), ["UserProfile"])
        self.assertEqual(self.load("fact", end_user="user_a", oc=OCConfig()), self.load("fact"))
        with self.session_factory() as db:
            self.assertEqual(mem.load_memory_context(db, tenant_id=self.ids["tenant"], end_user_id=None,
                                                     assistant_id=self.ids["assistant"], oc=OCConfig(), query="x"), [])

    # -- extraction ----------------------------------------------------------------

    def test_extraction_writes_whitelisted_types_redacted_with_the_right_scope(self) -> None:
        conversation_id = self.ended_conversation()
        llm = reply(
            user_memory=[
                {"type": "preference", "text": "prefers short answers, phone 13812345678"},
                {"type": "history", "text": "asked about refunds twice"},
                {"type": "fact", "text": "is travelling this week"},  # not in the default whitelist
            ],
            profile=[{"text": "travel agent, call me Ada"}],
            session_summary="Short refund chat.",
        )
        self.assertEqual(self.extract(conversation_id, llm), {"memory": 2, "profile": 1, "tools": 0, "session": 1})
        by_file = {f: self.rows(file=f) for f in ("memory", "profile", "session")}
        self.assertEqual([r.content for r in by_file["memory"]], ["asked about refunds twice", "prefers short answers, phone [手机号]"])
        self.assertEqual({r.type for r in by_file["memory"]}, {"preference", "history"})
        self.assertTrue(all(r.assistant_id == self.ids["assistant"] for r in by_file["memory"] + by_file["session"]))
        self.assertIsNone(by_file["profile"][0].assistant_id)  # shared across assistants
        self.assertTrue(all(r.end_user_id == self.ids["user_a"] and r.source_conversation_id == conversation_id
                            for rows in by_file.values() for r in rows))
        self.assertEqual(by_file["memory"][0].expires_at.replace(tzinfo=UTC), NOW + timedelta(days=180))
        self.assertEqual(by_file["profile"][0].expires_at.replace(tzinfo=UTC), NOW + timedelta(days=365))
        self.assertEqual(by_file["session"][0].expires_at.replace(tzinfo=UTC), NOW + timedelta(days=30))

    def test_extraction_is_idempotent_and_replaces_its_own_output(self) -> None:
        conversation_id = self.ended_conversation()
        first = reply(user_memory=[{"type": "preference", "text": "likes tea"}], session_summary="chat one")
        self.extract(conversation_id, first)
        self.extract(conversation_id, first)
        self.assertEqual(len(self.rows()), 2)  # no duplicates after a retry
        self.extract(conversation_id, reply(user_memory=[{"type": "preference", "text": "likes coffee"}], session_summary="chat two"))
        self.assertEqual([r.content for r in self.rows()], ["likes coffee", "chat two"])
        # Another conversation's memories are not touched by re-extraction.
        other_conversation = self.ended_conversation()
        self.extract(other_conversation, reply(user_memory=[{"type": "preference", "text": "likes biking"}]))
        self.extract(conversation_id, first)
        self.assertEqual(sorted(r.content for r in self.rows(file="memory")), ["likes biking", "likes tea"])

    def test_oc_settings_gate_what_extraction_writes(self) -> None:
        payload = dict(user_memory=[{"type": "preference", "text": "p"}], profile=[{"text": "who"}], session_summary="s")
        off = self.ended_conversation(oc={"memory": {"long_term": {"user_profile": {"write_enabled": False}}}})
        self.assertEqual(self.extract(off, reply(**payload)), {"memory": 1, "tools": 0, "session": 1})  # no "profile" key: not written
        self.assertEqual(self.rows(file="profile"), [])
        no_short = self.ended_conversation(oc={"memory": {"short_term": {"enabled": False}}})
        self.assertNotIn("memory", self.extract(no_short, reply(**payload)))  # short-term memory off: nothing written to UserMemory
        disabled = self.ended_conversation(oc={"memory": {"long_term": {"enabled": False}}})
        before = len(self.rows())
        self.assertEqual(self.extract(disabled, reply(**payload)), {})
        self.assertEqual(len(self.rows()), before)
        facts = self.ended_conversation(oc={"memory": {"short_term": {"type_whitelist": ["fact"]}}})
        self.assertEqual(self.extract(facts, reply(user_memory=[{"type": "fact", "text": "f"}, {"type": "preference", "text": "p"}]))["memory"], 1)

    # -- reconciling with what the user already has (T-056) ------------------------------------

    def test_a_repeated_preference_is_not_stored_twice(self) -> None:
        self.add_memory(text="用户喜欢简短的回答", age_days=3)
        llm = _Sequence([
            json.dumps({"user_memory": [{"type": "preference", "text": "用户喜欢简短一点的回答"}]}, ensure_ascii=False),
            json.dumps({"ops": [{"op": "none", "candidate": 1}]}),
        ])
        written = self.extract(self.ended_conversation(), llm)
        self.assertEqual(written["memory"], 0)
        self.assertEqual([r.content for r in self.rows(file="memory")], ["用户喜欢简短的回答"])

    def test_a_newer_statement_replaces_the_old_entry_and_restarts_its_retention(self) -> None:
        old = self.add_memory(text="用户用微信联系", age_days=40, expires_in_days=10)
        llm = _Sequence([
            json.dumps({"user_memory": [{"type": "preference", "text": "用户改用邮件联系"}]}, ensure_ascii=False),
            json.dumps({"ops": [{"op": "update", "candidate": 1, "id": 1, "text": "用户改用邮件联系，不再用微信"}]}, ensure_ascii=False),
        ])
        self.extract(self.ended_conversation(), llm)
        rows = self.rows(file="memory")
        self.assertEqual([(r.id, r.content) for r in rows], [(old, "用户改用邮件联系，不再用微信")])  # the same entry, new words
        self.assertEqual(rows[0].expires_at.replace(tzinfo=UTC), NOW + timedelta(days=180))

    def test_a_contradicted_entry_can_be_deleted_and_new_information_is_added(self) -> None:
        self.add_memory(text="用户住在北京", age_days=30)
        llm = _Sequence([
            json.dumps({"user_memory": [{"type": "preference", "text": "喜欢喝茶"}]}, ensure_ascii=False),
            json.dumps({"ops": [{"op": "add", "candidate": 1}, {"op": "delete", "id": 1}]}),
        ])
        self.extract(self.ended_conversation(), llm)
        self.assertEqual([r.content for r in self.rows(file="memory")], ["喜欢喝茶"])

    def test_the_model_cannot_touch_an_entry_it_was_not_shown_or_of_another_user(self) -> None:
        other = self.add_memory(text="别人的记忆", end_user="user_b")
        self.add_memory(text="用户的记忆")
        llm = _Sequence([
            json.dumps({"user_memory": [{"type": "preference", "text": "新偏好"}]}, ensure_ascii=False),
            json.dumps({"ops": [{"op": "delete", "id": 99}, {"op": "delete", "id": 0}, {"op": "update", "candidate": 1, "id": 7, "text": "x"}, {"op": "add", "candidate": 1}]}),
        ])
        self.extract(self.ended_conversation(), llm)
        self.assertIn(other, [r.id for r in self.rows(file="memory")])
        self.assertEqual(sorted(r.content for r in self.rows(file="memory", end_user_id=self.ids["user_a"])), ["新偏好", "用户的记忆"])

    def test_an_unusable_comparison_keeps_what_was_extracted(self) -> None:
        self.add_memory(text="已有的一条")
        llm = _Sequence([json.dumps({"user_memory": [{"type": "preference", "text": "新的一条"}]}, ensure_ascii=False), "不是 JSON"])
        written = self.extract(self.ended_conversation(), llm)
        self.assertEqual(written["memory"], 1)
        self.assertEqual(sorted(r.content for r in self.rows(file="memory")), ["已有的一条", "新的一条"])

    def test_comparing_again_after_a_retry_gives_the_same_result(self) -> None:
        self.add_memory(text="用户用微信联系")
        conversation_id = self.ended_conversation()
        script = [
            json.dumps({"user_memory": [{"type": "preference", "text": "用户改用邮件联系"}]}, ensure_ascii=False),
            json.dumps({"ops": [{"op": "update", "candidate": 1, "id": 1, "text": "用户改用邮件联系"}]}, ensure_ascii=False),
        ]
        self.extract(conversation_id, _Sequence(script))
        self.extract(conversation_id, _Sequence([script[0], json.dumps({"ops": [{"op": "none", "candidate": 1}]})]))  # the retry finds it already there
        self.assertEqual([r.content for r in self.rows(file="memory")], ["用户改用邮件联系"])

    def test_entry_types_follow_the_candidates_when_an_empty_one_comes_first(self) -> None:
        self.add_memory(text="已有的一条")
        llm = _Sequence([
            json.dumps({"user_memory": [{"type": "preference", "text": ""}, {"type": "history", "text": "项目周五上线"}]}, ensure_ascii=False),
            json.dumps({"ops": [{"op": "add", "candidate": 1}]}),
        ])
        self.extract(self.ended_conversation(), llm)
        added = [r for r in self.rows(file="memory") if r.content == "项目周五上线"]
        self.assertEqual([r.type for r in added], ["history"])

    def test_loose_ids_and_a_second_operation_on_the_same_entry_are_ignored(self) -> None:
        self.add_memory(text="用户用微信联系")
        llm = _Sequence([
            json.dumps({"user_memory": [{"type": "preference", "text": "用户改用邮件"}]}, ensure_ascii=False),
            json.dumps({"ops": [{"op": "delete", "id": True}, {"op": "update", "candidate": "1", "id": 1, "text": "x"},
                                {"op": "update", "candidate": 1, "id": 1, "text": "用户改用邮件"}, {"op": "delete", "id": 1}]}, ensure_ascii=False),
        ])
        self.extract(self.ended_conversation(), llm)
        self.assertEqual([r.content for r in self.rows(file="memory")], ["用户改用邮件"])

    def test_a_merged_entry_survives_re_extracting_the_conversation_that_first_wrote_it(self) -> None:
        first = self.ended_conversation()
        self.extract(first, reply(user_memory=[{"type": "preference", "text": "用户住在北京"}]))
        second = self.ended_conversation()
        llm = _Sequence([
            json.dumps({"user_memory": [{"type": "history", "text": "用户搬到上海"}]}, ensure_ascii=False),
            json.dumps({"ops": [{"op": "update", "candidate": 1, "id": 1, "text": "用户住在上海（原先在北京）"}]}, ensure_ascii=False),
        ])
        self.extract(second, llm)
        self.extract(first, reply(user_memory=[{"type": "preference", "text": "用户住在北京"}]))
        self.assertIn("用户住在上海（原先在北京）", [r.content for r in self.rows(file="memory")])

    # -- the plan decides what long-term memory does (PLT-081) ---------------------------------------

    def test_the_standard_plan_has_the_conversation_window_only(self) -> None:
        self.add_memory(text="likes tea")
        with mock.patch.object(mem, "memory_tier", lambda *_: "short"):
            self.assertEqual(self.load("tea"), [])
            before = len(self.rows())
            self.assertEqual(self.extract(self.ended_conversation(), reply(user_memory=[{"type": "preference", "text": "p"}])), {})
            self.assertEqual(len(self.rows()), before)

    def test_the_profile_is_shared_across_assistants_only_on_the_enterprise_plan(self) -> None:
        with mock.patch.object(mem, "memory_tier", lambda *_: "short_long"):
            self.extract(self.ended_conversation(), reply(profile=[{"text": "销售经理"}]))
            profile = self.rows(file="profile")[0]
            self.assertEqual(profile.assistant_id, self.ids["assistant"])  # the professional plan: this assistant's own
            self.assertEqual([m["text"] for m in self.load("销售", assistant="assistant")], ["销售经理"])
            self.assertEqual([m["text"] for m in self.load("销售", assistant="assistant2") if m["file"] == "UserProfile"], [])
        with mock.patch.object(mem, "memory_tier", lambda *_: "all_cross_assistant"):
            self.add_memory(file="profile", text="跨助理画像")
            self.assertEqual([m["text"] for m in self.load("画像", assistant="assistant2") if m["file"] == "UserProfile"], ["跨助理画像"])
        with mock.patch.object(mem, "memory_tier", lambda *_: "short_long"):  # downgraded: the shared profile stops being read
            self.assertEqual([m["text"] for m in self.load("画像", assistant="assistant2") if m["file"] == "UserProfile"], [])

    # -- the Tools file -------------------------------------------------------------------------------

    def test_the_tools_file_records_which_tools_were_used_without_arguments(self) -> None:
        from zhideck.models.tools import ToolInvocation

        conversation_id = self.ended_conversation()
        with self.session_factory.begin() as db:
            run = db.scalar(select(Run).where(Run.conversation_id == conversation_id))
            for _ in range(2):
                db.add(ToolInvocation(tenant_id=self.ids["tenant"], run_id=run.id, tool_name="mcp:00000000-0000-0000-0000-000000000001:search_orders", source="mcp", status="ok", duration_ms=5))
            db.add(ToolInvocation(tenant_id=self.ids["tenant"], run_id=run.id, tool_name="mcp:00000000-0000-0000-0000-000000000001:boom", source="mcp", status="error", duration_ms=5))
        written = self.extract(conversation_id, reply(session_summary="s"))
        self.assertEqual(written["tools"], 1)  # only the successful tool
        rows = self.rows(file="tools")
        self.assertIn("2 次", rows[0].content)
        self.assertEqual(rows[0].assistant_id, self.ids["assistant"])
        self.assertEqual([m["file"] for m in self.load("search_orders")].count("Tools"), 1)  # injected like the other files
        self.extract(conversation_id, reply(session_summary="s"))
        self.assertEqual(len(self.rows(file="tools")), 1)  # refreshed, not duplicated

    def test_extraction_skips_when_there_is_nothing_to_learn_from(self) -> None:
        llm = reply(session_summary="x")
        no_turns = self.ended_conversation(turns=0)
        no_run = self.ended_conversation(with_run=False)
        self.assertEqual(self.extract(no_turns, llm), {})
        self.assertEqual(self.extract(no_run, llm), {})
        with self.session_factory() as db:
            self.assertEqual(mem.extract_conversation_memory(db, uuid4(), llm_factory=lambda *_: llm), {})
        self.assertEqual(self.rows(), [])

    def test_unparsable_output_raises_so_the_job_is_retried(self) -> None:
        conversation_id = self.ended_conversation()
        with self.assertRaises(ValueError):
            self.extract(conversation_id, ScriptedChat(chunks=["sorry, no JSON here"]))
        self.assertEqual(self.rows(), [])

    def test_extraction_reads_only_text_from_response_blocks(self) -> None:
        llm = _Sequence([AIMessage(content=[
            {"type": "reasoning", "text": "Ignored reasoning {\"profile\": []}"},
            '{"session_',
            {"type": "text", "text": 'summary": "tea chat"}'},
        ])])
        self.assertEqual(self.extract(self.ended_conversation(), llm)["session"], 1)
        self.assertEqual([r.content for r in self.rows()], ["tea chat"])
        self.assertEqual(len(llm.requests), 1)

    def test_extraction_accepts_a_complete_object_with_nested_entries(self) -> None:
        llm = _Sequence([' \n{"profile":[{"text":"uses {braces}"}]}\n'])
        self.assertEqual(self.extract(self.ended_conversation(), llm)["profile"], 1)
        self.assertEqual([r.content for r in self.rows()], ["uses {braces}"])
        self.assertEqual(len(llm.requests), 1)

    def test_extraction_accepts_a_single_markdown_fenced_object_without_retrying(self) -> None:
        llm = _Sequence(['```json\n{"profile":[{"text":"uses {braces}"}]}\n```'])
        self.assertEqual(self.extract(self.ended_conversation(), llm)["profile"], 1)
        self.assertEqual([r.content for r in self.rows()], ["uses {braces}"])
        self.assertEqual(len(llm.requests), 1)

    def test_extraction_accepts_a_single_object_with_prose_without_retrying(self) -> None:
        for response, summary in (
            ('Result: {"session_summary": "tea chat"}. Done.', "tea chat"),
            ('Options [A/B]: {"session_summary":"ok"}.', "ok"),
            ('Result: {"session_summary":"ok"}. 例如：{示例}.', "ok"),
            ('[2026年 记忆总结]: {"session_summary":"ok"}.', "ok"),
            ('[A/B] {"session_summary":"label"}', "label"),
            ('[2026年 [会话 [内部]] 记忆总结]: {"session_summary":"nested label"}.', "nested label"),
        ):
            with self.subTest(response=response):
                conversation_id = self.ended_conversation()
                llm = _Sequence([response])
                self.assertEqual(self.extract(conversation_id, llm)["session"], 1)
                self.assertEqual([r.content for r in self.rows(source_conversation_id=conversation_id)], [summary])
                self.assertEqual(len(llm.requests), 1)

    def test_extraction_rejects_responses_that_are_not_single_json_objects(self) -> None:
        for response in (
            '{"profile": []}{"session_summary": "extra"}',
            'Results: {"profile": []} and {"session_summary": "extra"}.',
            'Results [A/B]: {"profile": []}. 例如：{示例}. {"session_summary": "extra"}.',
            '[{"session_summary": "nested object"}]',
            '[2026]',
            '[2026] {"session_summary": "extra"}.',
            '[[true]] {"session_summary": "extra"}.',
            '[[{"session_summary": "malformed array"}]',
            '[2026年 记忆总结]: {"profile": []} {"session_summary": "extra"}.',
            '[2026年 记忆总结: {"session_summary": "malformed array"}]',
            '[2026年 [会话]: {"session_summary": "unclosed label"}.',
            'Result: [{"session_summary": "nested object"}].',
            'Result: [true] {"session_summary": "extra"}.',
            'Result: {wrapper: {"session_summary": "nested object"}}.',
            'Result [A/B]: {wrapper: {"session_summary": "nested object"}}.',
            'Result: {"session_summary": "stray closing delimiter"}}.',
            '{"session_summary": NaN, "session_summary": "duplicate key"}',
            'Result: {"session_summary": Infinity}.',
            '```json\n{wrapper: {"session_summary": "nested object"}}\n```',
        ):
            with self.subTest(response=response):
                llm = _Sequence([response])
                with self.assertRaisesRegex(ValueError, "invalid_json"):
                    self.extract(self.ended_conversation(), llm)
                self.assertEqual(len(llm.requests), 2)
        self.assertEqual(self.rows(), [])

    def test_malformed_outer_object_triggers_correction_before_writing(self) -> None:
        llm = _Sequence([
            '{wrapper: {"session_summary":"Synthetic summary"}}',
            '{"profile":[{"text":"Synthetic profile"}],"session_summary":"Corrected summary"}',
        ])
        with self.assertLogs(mem.logger, "WARNING") as logs:
            written = self.extract(self.ended_conversation(), llm)
        self.assertIn("category=invalid_json", logs.output[0])
        first, correction = (request[0] for request in llm.requests)
        self.assertEqual(first[1], correction[1])
        self.assertIn("字段和类型", correction[0][1])
        self.assertEqual(written["session"], 1)
        self.assertEqual([r.content for r in self.rows(file="session")], ["Corrected summary"])
        self.assertEqual([r.content for r in self.rows(file="profile")], ["Synthetic profile"])

    def test_a_truncated_outer_object_cannot_be_recovered_from_a_complete_child(self) -> None:
        llm = _Sequence(['{"user_memory": [{"type":"history", "text":"one complete entry"}]'])
        with self.assertRaisesRegex(ValueError, "truncated"):
            self.extract(self.ended_conversation(), llm)
        self.assertEqual(self.rows(), [])
        self.assertEqual(len(llm.requests), 2)
        self.assertIn("摘要不超过 80 字", llm.requests[1][0][0][1])

    def test_extraction_rejects_invalid_schemas_without_writing(self) -> None:
        conversation_id = self.ended_conversation()
        for payload in (
            {}, {"other": []}, {"user_memory": "wrong"}, {"user_memory": [{"type": "preference"}]},
            {"user_memory": [{"type": "unknown", "text": "entry"}]}, {"profile": [{"text": 7}]},
            {"profile": [], "session_summary": None},
        ):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "invalid_schema"):
                self.extract(conversation_id, _Sequence([json.dumps(payload)]))
        self.assertEqual(self.rows(), [])

    def test_schema_correction_reuses_original_transcript_and_writes_only_valid_result(self) -> None:
        llm = _Sequence(['{"profile": "invalid"}', '{"session_summary": "corrected"}'])
        self.assertEqual(self.extract(self.ended_conversation(), llm)["session"], 1)
        self.assertEqual([r.content for r in self.rows()], ["corrected"])
        first, correction = (request[0] for request in llm.requests)
        self.assertEqual(first[1], correction[1])
        self.assertIn("字段和类型", correction[0][1])
        self.assertNotIn("invalid", correction[0][1])

    def test_extraction_logs_only_metadata_and_correction_failure_preserves_existing_rows(self) -> None:
        conversation_id = self.ended_conversation()
        self.extract(conversation_id, reply(session_summary="existing"))
        row_id = self.rows()[0].id
        with self.session_factory() as db:
            run_id = db.scalar(select(Run.id).where(Run.conversation_id == conversation_id))
        response = '{"session_summary":{"private":"sensitive output"}}'
        llm = _Sequence([AIMessage(
            content=response,
            response_metadata={"model_name": "provider-model", "finish_reason": "stop"},
            usage_metadata={"input_tokens": 10, "output_tokens": 23, "total_tokens": 33},
        )])
        with self.assertLogs(mem.logger, "WARNING") as logs, self.assertRaisesRegex(ValueError, "invalid_schema") as failure:
            self.extract(conversation_id, llm)
        self.assertEqual(len(llm.requests), 2)
        self.assertEqual([(r.id, r.content) for r in self.rows()], [(row_id, "existing")])
        self.assertEqual(len(logs.output), 2)
        for log in logs.output:
            for field in (
                f"conversation_id={conversation_id}", f"run_id={run_id}", "requested_model=bw-x",
                "response_model=provider-model", f"content_type=str content_length={len(response)}",
                "finish_reason=stop", "output_tokens=23", "category=invalid_schema",
            ):
                self.assertIn(field, log)
            self.assertNotIn("sensitive output", log)
            self.assertNotIn("13812345678", log)
        self.assertNotIn("sensitive output", str(failure.exception))

    def test_explicit_extraction_refusal_is_classified_without_reprompting(self) -> None:
        conversation_id = self.ended_conversation()
        for answer in (
            AIMessage(content="", additional_kwargs={"refusal": "private refusal"}),
            AIMessage(content=[{"type": "refusal", "refusal": "private refusal"}]),
            AIMessage(content="", response_metadata={"finish_reason": "content_filter"}),
        ):
            llm = _Sequence([answer])
            with self.assertLogs(mem.logger, "WARNING") as logs, self.assertRaisesRegex(ValueError, "refusal"):
                self.extract(conversation_id, llm)
            self.assertIn("category=refusal", logs.output[0])
            self.assertNotIn("private refusal", logs.output[0])
            self.assertEqual(len(llm.requests), 1)
        self.assertEqual(self.rows(), [])

    def test_gateway_exception_is_safe_for_the_worker_to_log(self) -> None:
        conversation_id = self.ended_conversation()
        llm = mock.Mock(spec=ScriptedChat)
        llm.invoke.side_effect = RuntimeError("upstream echoed private conversation")
        with self.assertLogs(mem.logger, "WARNING") as logs, self.assertRaisesRegex(ValueError, "gateway_error") as failure:
            self.extract(conversation_id, llm)
        llm.invoke.assert_called_once()
        self.assertIn("category=gateway_error", logs.output[0])
        self.assertNotIn("private conversation", logs.output[0])
        self.assertNotIn("private conversation", str(failure.exception))
        self.assertEqual(self.rows(), [])

    def test_only_extraction_requests_send_json_mode_to_the_gateway(self) -> None:
        conversation_id = self.ended_conversation()
        self.add_memory(text="existing memory")
        requests = []
        responses = [
            ('{"user_memory": [', "length"),
            ('{"user_memory": [{"type":"preference", "text":"new memory"}]}', "stop"),
            ('{"ops": [{"op":"add", "candidate":1}]}', "stop"),
        ]

        def gateway(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/v1/chat/completions")
            requests.append(json.loads(request.content))
            content, finish_reason = responses[len(requests) - 1]
            completion = {"id": "mock", "model": "reported-model", "created": 0}
            if requests[-1]["stream"]:
                chunk = {
                    **completion, "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": finish_reason}],
                }
                return httpx.Response(200, text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
                                      headers={"content-type": "text/event-stream"})
            return httpx.Response(200, json={
                **completion, "object": "chat.completion",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": finish_reason}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            })

        dsl = AssistantDSLv1(prompt="p", model_alias="bw-primary", temperature=0.7, limits={"max_tokens": 32})
        with httpx.Client(transport=httpx.MockTransport(gateway)) as client:
            with (
                mock.patch("zhideck.runtime.llm.settings.litellm_base_url", "https://litellm.invalid"),
                mock.patch("zhideck.runtime.llm.ChatOpenAI", side_effect=lambda **kw: ChatOpenAI(http_client=client, **kw)),
            ):
                llm = build_chat_model(dsl, api_key="test", metadata={"source": "memory.extract"}, fallbacks=["bw-backup"])
            with self.assertLogs(mem.logger, "WARNING") as logs:
                self.assertEqual(self.extract(conversation_id, llm)["memory"], 1)
        self.assertEqual(len(requests), 3)
        for request in requests[:2]:
            self.assertEqual(request["response_format"], {"type": "json_object"})
            self.assertEqual((request["temperature"], request["max_completion_tokens"], request["stream"]),
                             (0, mem.EXTRACTION_MAX_TOKENS, False))
            self.assertEqual(request["fallbacks"], ["bw-backup"])
            self.assertEqual(request["metadata"]["spend_logs_metadata"]["source"], "memory.extract")
        self.assertEqual(requests[0]["messages"][1], requests[1]["messages"][1])
        self.assertIn("两组各最多 2 条", requests[1]["messages"][0]["content"])
        self.assertNotIn("response_format", requests[2])
        self.assertEqual((requests[2]["temperature"], requests[2]["max_completion_tokens"], requests[2]["stream"]),
                         (0.7, 32, True))
        self.assertIn("requested_model=bw-primary response_model=reported-model", logs.output[0])
        self.assertIn("finish_reason=length output_tokens=10 category=truncated", logs.output[0])

    # -- hook, job, retention -------------------------------------------------------

    def test_ending_a_conversation_queues_extraction_and_the_job_writes_memory(self) -> None:
        with self.session_factory.begin() as db:
            conversation = Conversation(
                tenant_id=self.ids["tenant"], assistant_id=self.ids["assistant"], end_user_id=self.ids["user_a"],
                turns=1, last_active_at=datetime.now(UTC) - timedelta(hours=1),
            )
            db.add(conversation)
            db.flush()
            db.add(conv.Message(tenant_id=self.ids["tenant"], conversation_id=conversation.id, seq=1, role="user", content="I like tea"))
            db.add(Run(tenant_id=self.ids["tenant"], assistant_id=self.ids["assistant"], conversation_id=conversation.id,
                       status="succeeded", config={"prompt": "p", "model_alias": "bw-x"}))
            conversation_id = conversation.id
        with self.session_factory() as db:
            self.assertEqual(conv.end_inactive_conversations(db), 1)
        with self.session_factory() as db:
            job = db.scalar(select(Job).where(Job.kind == "memory.extract"))
            self.assertEqual(job.payload, {"conversation_id": str(conversation_id)})
            self.assertTrue(job.idempotency_key.startswith(f"memory.extract:{conversation_id}:"))
            self.assertEqual(job.tenant_id, self.ids["tenant"])
            claimed = claim_jobs(db, "w")
            db.commit()
            job_id = claimed[0].id
        llm = reply(user_memory=[{"type": "preference", "text": "likes tea"}], session_summary="tea chat")
        with mock.patch.object(memory_jobs, "gateway_extraction_llm", lambda *_: llm), self.session_factory() as db:
            execute_job(db, job_id)
            self.assertEqual(db.get(Job, job_id).status, "succeeded")
        self.assertEqual([r.content for r in self.rows()], ["likes tea", "tea chat"])

    def test_extraction_job_failure_is_retried_not_lost(self) -> None:
        conversation_id = self.ended_conversation()
        with self.session_factory.begin() as db:
            memory_jobs.enqueue_extraction(db, db.get(Conversation, conversation_id))
        with self.session_factory() as db:
            job_id = claim_jobs(db, "w")[0].id
            db.commit()
        with mock.patch.object(memory_jobs, "gateway_extraction_llm", lambda *_: ScriptedChat(chunks=["nope"])), \
                self.session_factory() as db:
            execute_job(db, job_id)
            job = db.get(Job, job_id)
            self.assertEqual((job.status, job.attempts), ("queued", 1))
            self.assertIn("JSON", job.last_error)

    def test_conversations_without_an_end_user_or_turns_are_not_queued(self) -> None:
        with self.session_factory.begin() as db:
            empty = Conversation(tenant_id=self.ids["tenant"], assistant_id=self.ids["assistant"], end_user_id=self.ids["user_a"], turns=0)
            anonymous = Conversation(tenant_id=self.ids["tenant"], assistant_id=self.ids["assistant"], turns=2)
            db.add_all([empty, anonymous])
            db.flush()
            memory_jobs.enqueue_extraction(db, empty)
            memory_jobs.enqueue_extraction(db, anonymous)
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(Job).where(Job.kind == "memory.extract")))

    def test_retention_purges_expired_entries(self) -> None:
        keep = self.add_memory(text="keep", expires_in_days=5)
        self.add_memory(text="gone", expires_in_days=-1)
        forever = self.add_memory(text="forever", expires_in_days=None)
        with self.session_factory() as db:
            self.assertEqual(mem.purge_expired_memories(db, NOW), 1)
            self.assertEqual(mem.purge_expired_memories(db, NOW), 0)
        self.assertEqual({r.id for r in self.rows()}, {keep, forever})
        with self.session_factory() as db:
            self.assertEqual(len(list(db.scalars(select(AuditEvent).where(AuditEvent.action == "memory.retention_purged")))), 1)

    # -- deletion ------------------------------------------------------------------

    def test_deleting_an_end_users_memory_removes_only_theirs_and_is_audited(self) -> None:
        self.add_memory(text="a one")
        self.add_memory(file="profile", text="a profile")
        self.add_memory(file="session", text="a session", assistant="assistant2")
        self.add_memory(text="b one", end_user="user_b")
        self.add_memory(text="foreign", tenant="other", end_user="user_foreign", assistant="foreign_assistant")
        with self.session_factory() as db:
            self.assertEqual(mem.delete_end_user_memories(db, self.ids["other"], self.ids["user_a"]), 0)  # wrong tenant
        self.assertEqual(len(self.rows()), 5)
        with self.session_factory() as db:
            self.assertEqual(mem.delete_end_user_memories(db, self.ids["tenant"], self.ids["user_a"]), 3)
        self.assertEqual(sorted(r.content for r in self.rows()), ["b one", "foreign"])
        self.assertEqual(self.load("a"), [])  # nothing is injected after deletion
        with self.session_factory() as db:
            audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "memory.user_deleted", AuditEvent.tenant_id == self.ids["tenant"]))
            self.assertEqual((audit.details["entries"], audit.details["end_user_id"]), ("3", str(self.ids["user_a"])))

    # -- runtime integration -------------------------------------------------------

    def login(self, email: str) -> dict[str, str]:
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).status_code, 200)
        return {"X-CSRF-Token": self.client.cookies.get("beework_csrf"), "X-Tenant-ID": str(self.ids["tenant"])}

    def run_message(self, headers: dict, message: str, llm: ScriptedChat, assistant: UUID | None = None) -> dict:
        from zhideck.runtime.executor import execute_run

        response = self.client.post(
            f"/api/v1/assistants/{assistant or self.ids['assistant']}/runs", json={"message": message}, headers=headers
        )
        self.assertEqual(response.status_code, 202, response.text)
        with self.session_factory() as db:
            execute_run(db, UUID(response.json()["run_id"]), llm_factory=lambda *_: llm)
        return response.json()

    def test_a_run_injects_the_callers_own_memory_into_the_system_prompt(self) -> None:
        headers = self.login("admin@example.com")
        first = self.run_message(headers, "hello", ScriptedChat(chunks=["hi"]))
        with self.session_factory() as db:
            console_user = db.get(Conversation, UUID(first["conversation_id"])).end_user_id
        with self.session_factory.begin() as db:
            now = datetime.now(UTC)
            db.add_all([
                EndUserMemory(tenant_id=self.ids["tenant"], end_user_id=console_user, assistant_id=self.ids["assistant"],
                              file="memory", type="preference", content="likes oolong tea", created_at=now),
                EndUserMemory(tenant_id=self.ids["tenant"], end_user_id=console_user, assistant_id=None,
                              file="profile", content="works as a travel agent", created_at=now),
                EndUserMemory(tenant_id=self.ids["tenant"], end_user_id=self.ids["user_b"], assistant_id=self.ids["assistant"],
                              file="memory", type="preference", content="someone else's secret", created_at=now),
            ])
        llm = ScriptedChat(chunks=["ok"])
        self.run_message(headers, "recommend a tea", llm)
        system = llm.seen_messages[0][0].content
        self.assertIn("# 记忆", system)
        self.assertIn("[UserProfile] works as a travel agent", system)
        self.assertIn("[UserMemory] likes oolong tea", system)
        self.assertNotIn("someone else's secret", system)
        # The second assistant sees the shared profile but not the private UserMemory.
        llm2 = ScriptedChat(chunks=["ok"])
        self.run_message(headers, "hi", llm2, assistant=self.ids["assistant2"])
        system2 = llm2.seen_messages[0][0].content
        self.assertIn("works as a travel agent", system2)
        self.assertNotIn("oolong", system2)
        # A different console user has a different end user, so none of it applies to them.
        other_headers = self.login("second@example.com")
        llm3 = ScriptedChat(chunks=["ok"])
        self.run_message(other_headers, "hi", llm3)
        self.assertNotIn("# 记忆", llm3.seen_messages[0][0].content)

    def test_memory_disabled_in_oc_injects_nothing(self) -> None:
        headers = self.login("admin@example.com")
        first = self.run_message(headers, "hello", ScriptedChat(chunks=["hi"]))
        with self.session_factory.begin() as db:
            console_user = db.get(Conversation, UUID(first["conversation_id"])).end_user_id
            db.add(EndUserMemory(tenant_id=self.ids["tenant"], end_user_id=console_user, assistant_id=self.ids["assistant"],
                                 file="memory", type="preference", content="likes oolong tea"))
            assistant = db.get(Assistant, self.ids["assistant"])
            assistant.draft_config = {**assistant.draft_config, "oc": {"memory": {"long_term": {"enabled": False}}}}
        llm = ScriptedChat(chunks=["ok"])
        self.run_message(headers, "tea?", llm)
        self.assertNotIn("oolong", llm.seen_messages[0][0].content)


if __name__ == "__main__":
    unittest.main()
