"""T-143: employee portal conversations and projects — real runtime, privacy, features, availability."""

import io
import json
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock
from uuid import UUID, uuid4

from sqlalchemy import func, select

import test_open_api
from beework import conversations as conversation_service
from beework import entitlements, file_store, malware, object_store
from beework.config import settings
from beework.errors import ApiError
from beework.models import AuditEvent, Membership, Organization, Tenant, User
from beework.models.assistants import Assistant
from beework.models.conversations import Conversation, EndUser, TenantCompliancePolicy
from beework.models.jobs import RunEvent
from beework.models.portal_attachments import PortalAttachment
from beework.models.portal_seats import PortalSeatAssignment
from beework.models.runtime import Run
from beework.security import hash_password

PASSWORD = test_open_api.PASSWORD
SETTINGS = ("portal_name", "input_placeholder", "default_audience", "answer_style", "nav_search", "nav_projects", "nav_app_library",
            "nav_recent", "nav_pinned", "file_upload", "voice_input", "profile_edit", "personal_memory", "task_notifications", "delisted_history")


class PortalChatTests(test_open_api.OpenApiTests):
    def setUp(self) -> None:
        super().setUp()
        with self.session_factory.begin() as db:
            root = db.scalar(select(Organization).where(Organization.tenant_id == self.ids["tenant"]))
            other_root = db.scalar(select(Organization).where(Organization.tenant_id == self.ids["other"]))
            for name in ("emp1", "emp2"):
                account = User(email=f"{name}@example.com", display_name=name, password_hash=hash_password(PASSWORD))
                db.add(account)
                db.flush()
                db.add(Membership(tenant_id=self.ids["tenant"], user_id=account.id, organization_id=root.id, role="employee"))
                self.ids[name] = account.id
            other_employee = User(email="empforeign@example.com", display_name="empforeign", password_hash=hash_password(PASSWORD))
            db.add(other_employee)
            db.flush()
            db.add(Membership(tenant_id=self.ids["other"], user_id=other_employee.id, organization_id=other_root.id, role="employee"))
            db.add(PortalSeatAssignment(tenant_id=self.ids["other"], user_id=other_employee.id, status="assigned", source="manual"))
            self.ids["empforeign"] = other_employee.id
        storage = tempfile.mkdtemp(prefix="beework-portal-attachments-")
        previous_storage = settings.file_storage_dir
        settings.file_storage_dir = storage
        self.addCleanup(shutil.rmtree, storage, ignore_errors=True)
        self.addCleanup(setattr, settings, "file_storage_dir", previous_storage)
        self.admin = self.login("admin")
        created = self.client.post(
            "/api/v1/portal/apps",
            json={"source_type": "agent", "source_id": self.assistant_id, "name": "员工助手", "description": "问答", "category": "员工服务",
                  "audience": "all", "mode": "chat", "icon": "sparkles", "featured": False},
            headers=self.admin,
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.app_id = created.json()["id"]
        self.assertEqual(self.client.post(f"/api/v1/portal/apps/{self.app_id}/list", json={}, headers=self.admin).status_code, 200)

    # -- helpers --------------------------------------------------------------------------------

    def emp(self, name: str = "emp1") -> dict:
        return self.login(name)

    def send(self, headers, message="你好", **extra):
        body = {"app_id": self.app_id, "message": message, "stream": False, **extra}
        return self.client.post("/api/v1/portal/me/chat", json=body, headers=headers)

    def conversations(self, headers, **params) -> dict:
        response = self.client.get("/api/v1/portal/me/conversations", params=params, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def patch(self, headers, conversation_id, **body):
        return self.client.patch(f"/api/v1/portal/me/conversations/{conversation_id}", json=body, headers=headers)

    def settings(self, **changes) -> None:
        admin = self.login("admin")
        current = self.client.get("/api/v1/portal/settings", headers=admin).json()
        body = {**{k: current[k] for k in SETTINGS}, "row_version": current["row_version"], **changes}
        self.assertEqual(self.client.put("/api/v1/portal/settings", json=body, headers=admin).status_code, 200)

    def set_app(self, **values) -> None:
        from beework.models.portal import PortalApp

        with self.session_factory.begin() as db:
            app = db.get(PortalApp, UUID(self.app_id))
            for key, value in values.items():
                setattr(app, key, value)

    def upload_attachment(self, headers, filename="policy.md", data=b"# Policy\nKeep the original content private."):
        return self.client.post(
            "/api/v1/portal/me/attachments", params={"filename": filename}, content=data, headers=headers,
        )

    def clean_scanner(self):
        return mock.patch("beework.portal_attachments.malware.scan", return_value=malware.ScanResult("clean"))

    # -- the real runtime ---------------------------------------------------------------------------

    def test_a_message_runs_the_live_version_and_is_recorded_as_a_portal_conversation(self) -> None:
        headers = self.emp()
        reply = self.send(headers, "你好")
        self.assertEqual(reply.status_code, 200, reply.text)
        body = reply.json()
        self.assertEqual(body["message"]["content"], "[You are helpful.] echo: 你好")
        with self.session_factory() as db:
            conversation = db.get(Conversation, UUID(body["conversation_id"]))
            run = db.get(Run, UUID(body["run_id"]))
            end_user = db.get(EndUser, conversation.end_user_id)
            self.assertEqual((conversation.source, conversation.environment, run.source), ("portal", "production", "portal"))
            self.assertEqual((end_user.channel_type, end_user.external_id), ("portal", str(self.ids["emp1"])))  # bound to the member
            self.assertEqual((conversation.title, str(conversation.portal_app_id)), ("你好", self.app_id))
            self.assertIsNotNone(run.version_id)  # a frozen version, not the draft

    # -- the default agent: just ask, without choosing an app ---------------------------------------

    def ask_without_an_app(self, headers, message="你好", **extra):
        return self.client.post("/api/v1/portal/me/chat", json={"message": message, "stream": False, **extra}, headers=headers)

    def set_default_agent(self, assistant_id) -> int:
        admin = self.login("admin")
        current = self.client.get("/api/v1/portal/settings", headers=admin).json()
        body = {**{k: current[k] for k in SETTINGS}, "row_version": current["row_version"], "default_assistant_id": assistant_id}
        response = self.client.put("/api/v1/portal/settings", json=body, headers=admin)
        if response.status_code != 200:
            return response.status_code
        agent = self.client.get("/api/v1/portal/agent", headers=admin).json()
        saved = self.client.put("/api/v1/portal/agent", headers=admin,
            json={"row_version": agent["row_version"], "config": {"mode": "legacy_assistant" if assistant_id else "builtin"}})
        self.assertEqual(saved.status_code, 200, saved.text)
        return self.client.post("/api/v1/portal/agent/publish", headers=admin,
            json={"row_version": saved.json()["row_version"], "platform_version_id": saved.json()["platform_version_id"]}).status_code

    def test_without_a_selected_agent_the_builtin_agent_answers(self) -> None:
        refused = self.ask_without_an_app(self.emp())
        self.assertEqual(refused.status_code, 200, refused.text)
        config = self.client.get("/api/v1/portal/me/config", headers=self.emp()).json()
        self.assertTrue(config["has_default_agent"])

    def test_the_default_agent_answers_a_question_asked_without_an_app_and_the_conversation_keeps_working(self) -> None:
        self.assertEqual(self.set_default_agent(self.assistant_id), 200)
        headers = self.emp()
        self.assertTrue(self.client.get("/api/v1/portal/me/config", headers=headers).json()["has_default_agent"])
        first = self.ask_without_an_app(headers, "第一个问题")
        self.assertEqual(first.status_code, 200, first.text)
        conversation_id = first.json()["conversation_id"]
        listed = self.conversations(headers)["items"]
        self.assertEqual([(item["id"], item["app_id"]) for item in listed], [(conversation_id, None)])  # no app: the default agent's own conversation
        follow_up = self.ask_without_an_app(headers, "接着问", conversation_id=conversation_id)
        self.assertEqual((follow_up.status_code, follow_up.json()["conversation_id"]), (200, conversation_id))
        wrong_app = self.send(headers, "换个应用", conversation_id=conversation_id)  # a conversation without an app cannot be moved into one
        self.assertEqual(wrong_app.status_code, 404)

    def test_a_conversation_started_in_an_app_continues_in_it_without_naming_the_app_again(self) -> None:
        headers = self.emp()
        first = self.send(headers, "在应用里问")
        self.assertEqual(first.status_code, 200, first.text)
        conversation_id = first.json()["conversation_id"]
        again = self.ask_without_an_app(headers, "继续", conversation_id=conversation_id)
        self.assertEqual((again.status_code, again.json()["conversation_id"]), (200, conversation_id))
        self.assertEqual(self.conversations(headers)["items"][0]["app_id"], self.app_id)

    def test_only_a_published_agent_of_this_tenant_can_be_the_default(self) -> None:
        self.assertEqual(self.set_default_agent(str(uuid4())), 422)
        self.assertEqual(self.set_default_agent(None), 200)  # and it can be cleared again
        options = self.client.get("/api/v1/portal/settings", headers=self.login("admin")).json()["assistant_options"]
        self.assertIn(self.assistant_id, [item["id"] for item in options])

    # -- suggested questions on the employee side --------------------------------------------------

    def freeze_questions(self, items, *, shown: bool = True) -> None:
        """Set the questions on the agent's draft and publish it again, so the live version carries them."""
        from beework.models.assistants import Assistant

        with self.session_factory.begin() as db:
            assistant = db.get(Assistant, UUID(self.assistant_id))
            assistant.draft_config = {**assistant.draft_config, "suggested_items": items, "suggested_questions": shown}
        admin = self.login("admin")
        published = self.client.post(f"/api/v1/assistants/{self.assistant_id}/publish", json={}, headers=admin)
        self.assertEqual(published.status_code, 201, published.text)

    def test_an_app_offers_the_questions_of_its_published_agent(self) -> None:
        self.freeze_questions(["怎么请假？", "报销流程是什么？"])
        apps = self.client.get("/api/v1/portal/me/apps", headers=self.emp()).json()
        self.assertEqual([a["suggested_questions"] for a in apps], [["怎么请假？", "报销流程是什么？"]])

    def test_questions_the_agent_switched_off_are_not_offered(self) -> None:
        self.freeze_questions(["怎么请假？"], shown=False)
        apps = self.client.get("/api/v1/portal/me/apps", headers=self.emp()).json()
        self.assertEqual(apps[0]["suggested_questions"], [])

    def test_the_default_agents_questions_come_with_the_portal_config(self) -> None:
        self.freeze_questions(["默认问题一？"])
        self.assertEqual(self.set_default_agent(self.assistant_id), 200)
        config = self.client.get("/api/v1/portal/me/config", headers=self.emp()).json()
        self.assertEqual((config["has_default_agent"], config["default_agent_questions"]), (True, ["默认问题一？"]))

    def test_the_draft_never_answers_employees(self) -> None:
        with self.session_factory.begin() as db:
            assistant = db.get(Assistant, UUID(self.assistant_id))
            assistant.draft_config = {**assistant.draft_config, "prompt": "DRAFT PROMPT"}
        self.assertEqual(self.send(self.emp()).json()["message"]["content"], "[You are helpful.] echo: 你好")

    def test_streaming_relays_start_delta_and_done(self) -> None:
        # Under the default redacting policy (SET-070) a finished run's per-token events are scrubbed, so a relay that
        # reads after the worker finished sees only ``done``. Keep the tokens so the test does not depend on that timing.
        with self.session_factory.begin() as db:
            db.add(TenantCompliancePolicy(tenant_id=self.ids["tenant"], retention_days=30, redact_pii=False, allow_export=True))
        headers = self.emp()
        response = self.client.post("/api/v1/portal/me/chat", json={"app_id": self.app_id, "message": "hi", "stream": True}, headers=headers)
        self.assertEqual((response.status_code, response.headers["content-type"].split(";")[0]), (200, "text/event-stream"))
        frames = [chunk for chunk in response.text.split("\n\n") if chunk.startswith("event:")]
        names = [frame.split("\n")[0].removeprefix("event: ") for frame in frames]
        self.assertEqual((names[0], names[-1]), ("start", "done"))
        self.assertIn("delta", names)
        done = json.loads(frames[-1].split("data: ", 1)[1])
        self.assertEqual(done["message"]["content"], "[You are helpful.] echo: hi")

    def test_an_employee_can_confirm_or_reject_the_write_their_chat_paused_on(self) -> None:
        headers = self.emp()
        body = self.send(headers, "改一下").json()
        with self.session_factory.begin() as db:
            run = db.get(Run, UUID(body["run_id"]))
            last_seq = db.scalar(select(func.max(RunEvent.seq)).where(RunEvent.run_id == run.id)) or 0
            run.status = "awaiting"
            run.pending_confirmation = {
                "status": "pending", "seq": 0, "display_payload": {}, "alias": "mcp_1_update",
                "call_index": 1, "messages": [],
                "remaining_calls": [], "usage": {}, "text": "", "round": 0,
            }
            run_id = str(run.id)
            db.add(RunEvent(
                tenant_id=run.tenant_id, run_id=run.id, seq=last_seq + 1, type="confirmation_required",
                data={
                    "run_id": run_id, "tool": "mcp:update", "description": "update record",
                    "arguments": {"q": "***"}, "steps": [], "write_steps": [],
                },
            ))
            conversation_id = str(run.conversation_id)
        recovered = self.client.get(
            f"/api/v1/portal/me/conversations/{conversation_id}/messages", headers=headers,
        )
        self.assertEqual(
            (recovered.status_code, recovered.json()["pending_confirmation"]["run_id"],
             recovered.json()["pending_confirmation"]["arguments"]),
            (200, run_id, {"q": "***"}),
        )
        user_message = next(m for m in recovered.json()["messages"] if m["role"] == "user")
        self.assertEqual(recovered.json()["pending_confirmation"]["user_message_id"], user_message["id"])
        events = self.client.get(
            f"/api/v1/portal/me/chat/{run_id}/events?after_seq={last_seq}", headers=headers,
        )
        self.assertIn("event: confirmation_required", events.text)
        missing_decision = self.client.post(f"/api/v1/portal/me/chat/{run_id}/confirm", json={}, headers=headers)
        self.assertEqual(missing_decision.status_code, 422)
        # This test seeds the pending state without a checkpoint. The real worker resume is covered by AgentRuntimeTests.
        with mock.patch("beework.run_confirmation.enqueue") as enqueue_resume:
            approved = self.client.post(
                f"/api/v1/portal/me/chat/{run_id}/confirm", json={"approved": True, "confirmation_seq": 0}, headers=headers,
            )
        enqueue_resume.assert_called_once()
        self.assertEqual((approved.status_code, approved.json()["status"]), (200, "queued"), approved.text)
        with self.session_factory() as db:
            self.assertEqual(db.get(Run, UUID(run_id)).pending_confirmation["status"], "confirmed")
        repeated = self.client.post(f"/api/v1/portal/me/chat/{run_id}/confirm", json={"approved": True, "confirmation_seq": 0}, headers=headers)
        self.assertEqual(repeated.status_code, 409)
        recovered_after_approval = self.client.get(
            f"/api/v1/portal/me/conversations/{conversation_id}/messages", headers=headers,
        ).json()["pending_confirmation"]
        self.assertEqual(recovered_after_approval["status"], "confirmed")
        self.assertEqual(recovered_after_approval["user_message_id"], user_message["id"])
        self.assertGreater(recovered_after_approval["seq"], 1)
        # The same employee can reject another paused write; nothing is queued for it.
        with self.session_factory.begin() as db:
            run = db.get(Run, UUID(run_id))
            run.status = "awaiting"
            run.pending_confirmation = {**run.pending_confirmation, "status": "pending", "seq": 1}
        stale = self.client.post(
            f"/api/v1/portal/me/chat/{run_id}/confirm", json={"approved": True, "confirmation_seq": 0}, headers=headers,
        )
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "conflict.stale"))
        rejected = self.client.post(
            f"/api/v1/portal/me/chat/{run_id}/confirm", json={"approved": False, "confirmation_seq": 1}, headers=headers,
        )
        self.assertEqual((rejected.status_code, rejected.json()["status"]), (200, "cancelled"), rejected.text)
        with self.session_factory() as db:
            self.assertEqual(db.get(Run, UUID(run_id)).pending_confirmation, {"status": "rejected", "seq": 1})

    def test_confirming_a_write_is_scoped_to_the_employee_who_owns_the_chat(self) -> None:
        headers = self.emp()
        body = self.send(headers, "改一下").json()
        with self.session_factory.begin() as db:
            run = db.get(Run, UUID(body["run_id"]))
            run.status = "awaiting"
            run.pending_confirmation = {"status": "pending", "seq": 0, "tool": "mcp:update", "payload": {}}
            run_id = str(run.id)
        other_employee = self.login("emp2")
        self.assertEqual(self.client.post(f"/api/v1/portal/me/chat/{run_id}/confirm", json={"approved": True, "confirmation_seq": 0}, headers=other_employee).status_code, 404)
        foreign = self.login("empforeign", tenant=self.ids["other"])
        self.assertEqual(self.client.post(f"/api/v1/portal/me/chat/{run_id}/confirm", json={"approved": True, "confirmation_seq": 0}, headers=foreign).status_code, 404)

    def test_follow_up_messages_join_the_same_conversation(self) -> None:
        headers = self.emp()
        first = self.send(headers, "第一条").json()
        second = self.send(headers, "第二条", conversation_id=first["conversation_id"])
        self.assertEqual((second.status_code, second.json()["conversation_id"]), (200, first["conversation_id"]))
        messages = self.client.get(f"/api/v1/portal/me/conversations/{first['conversation_id']}/messages", headers=headers).json()
        self.assertEqual([(m["role"], m["content"]) for m in messages["messages"]][::2], [("user", "第一条"), ("user", "第二条")])
        self.assertEqual(len(messages["messages"]), 4)
        self.assertEqual(messages["conversation"]["app_name"], "员工助手")

    def test_usage_counts_the_portal_source(self) -> None:
        self.send(self.emp())
        with self.session_factory() as db:
            from beework.usage import month_conversations

            self.assertEqual(month_conversations(db, self.ids["tenant"]), 1)  # portal is billable, unlike debug / test

    # -- privacy -----------------------------------------------------------------------------------

    def test_nobody_else_can_read_change_or_delete_an_employees_conversation(self) -> None:
        conversation = self.send(self.emp("emp1")).json()["conversation_id"]
        other = self.emp("emp2")
        self.assertEqual(self.conversations(other)["items"], [])
        self.assertEqual(self.client.get(f"/api/v1/portal/me/conversations/{conversation}/messages", headers=other).status_code, 404)
        self.assertEqual(self.patch(other, conversation, title="x").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/v1/portal/me/conversations/{conversation}", headers=other).status_code, 404)
        self.assertEqual(self.send(other, "hi", conversation_id=conversation).status_code, 404)

    def test_administrators_cannot_see_portal_conversations(self) -> None:
        conversation = self.send(self.emp()).json()["conversation_id"]
        admin = self.login("admin")
        listed = self.client.get(f"/api/v1/assistants/{self.assistant_id}/conversations", headers=admin).json()
        self.assertEqual(listed["total"], 0)
        self.assertEqual(self.client.get(f"/api/v1/conversations/{conversation}", headers=admin).status_code, 404)
        # as a portal user the admin has their own, separate history
        self.assertEqual(self.conversations(admin)["items"], [])

    # -- private, scanned attachments -----------------------------------------------------------------

    def test_attachment_is_scanned_stored_and_used_only_as_this_turns_context(self) -> None:
        headers = self.emp()
        with self.clean_scanner():
            uploaded = self.upload_attachment(headers, "../../policy.md")
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        attachment = uploaded.json()
        self.assertEqual(attachment["filename"], "policy.md")
        with self.session_factory() as db:
            row = db.get(PortalAttachment, UUID(attachment["id"]))
            self.assertTrue(file_store.exists(row.file_key))
            self.assertEqual(row.scan_status, "clean")

        reply = self.send(headers, "Summarize this", attachment_ids=[attachment["id"]])
        self.assertEqual(reply.status_code, 200, reply.text)
        with self.session_factory() as db:
            run = db.get(Run, UUID(reply.json()["run_id"]))
            user_message = db.scalar(select(PortalAttachment).where(PortalAttachment.id == UUID(attachment["id"])))
            message_content = db.scalar(select(Conversation).where(Conversation.id == UUID(reply.json()["conversation_id"])))
            self.assertIn("Keep the original content private.", run.input["message"])
            self.assertIsNotNone(user_message.message_id)
            self.assertEqual(message_content.title, "Summarize this")
            actions = set(db.scalars(select(AuditEvent.action).where(
                AuditEvent.action.in_(("portal_attachment.uploaded", "portal_attachment.attached"))
            )))
            self.assertEqual(actions, {"portal_attachment.uploaded", "portal_attachment.attached"})
        history = self.client.get(
            f"/api/v1/portal/me/conversations/{reply.json()['conversation_id']}/messages", headers=headers,
        ).json()
        self.assertEqual(history["messages"][0]["content"], "Summarize this")
        self.assertEqual(history["messages"][0]["attachments"][0]["filename"], "policy.md")

    def test_attachment_can_be_uploaded_and_used_when_scanning_is_explicitly_disabled(self) -> None:
        headers = self.emp()
        with (
            mock.patch.object(settings, "malware_scanner", "off"),
            mock.patch.object(settings, "allow_unscanned_portal_attachments", True),
            self.assertLogs("beework.portal_attachments", level="INFO") as logs,
        ):
            uploaded = self.upload_attachment(headers)
            self.assertEqual(uploaded.status_code, 201, uploaded.text)
            self.assertIn("malware scan skipped", logs.output[0])
            attachment_id = uploaded.json()["id"]
            with self.session_factory() as db:
                row = db.get(PortalAttachment, UUID(attachment_id))
                self.assertEqual(row.scan_status, "skipped")
                audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "portal_attachment.uploaded"))
                self.assertEqual(audit.details["scan_status"], "skipped")

            with mock.patch.object(settings, "malware_scanner", "clamav"), mock.patch.object(
                malware.ClamdScanner, "scan", side_effect=malware.ScannerUnavailable("offline"),
            ):
                unavailable = self.upload_attachment(headers)
                self.assertEqual(unavailable.status_code, 503, unavailable.text)
                blocked = self.send(headers, "Try the attachment", attachment_ids=[attachment_id])
                self.assertEqual((blocked.status_code, blocked.json()["code"]), (409, "portal.attachment_scan_required"))

            reply = self.send(headers, "Summarize this", attachment_ids=[attachment_id])
            self.assertEqual(reply.status_code, 200, reply.text)

    def test_upload_rejects_bad_type_size_and_a_disabled_feature(self) -> None:
        headers = self.emp()
        for filename, data, expected in (
            ("virus.exe", b"not allowed", "portal.attachment_type_unsupported"),
            ("fake.pdf", b"not a pdf", "portal.attachment_content_invalid"),
            ("empty.txt", b"", "portal.attachment_empty"),
        ):
            response = self.upload_attachment(headers, filename, data)
            self.assertEqual((response.status_code, response.json()["code"]), (422, expected))
        too_large = self.upload_attachment(headers, "large.txt", b"a" * (10 * 1024 * 1024 + 1))
        self.assertEqual((too_large.status_code, too_large.json()["code"]), (413, "portal.attachment_too_large"))
        with self.clean_scanner():
            uploaded = self.upload_attachment(headers)
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        with mock.patch(
            "beework.portal_attachments.malware.scan", return_value=malware.ScanResult("infected"),
        ):
            infected = self.upload_attachment(headers, "infected.txt", b"malware")
        self.assertEqual((infected.status_code, infected.json()["code"]), (422, "portal.attachment_scan_rejected"))
        with mock.patch.object(settings, "allow_unscanned_portal_attachments", False), mock.patch(
            "beework.portal_attachments.malware.scan", return_value=malware.ScanResult("skipped"),
        ):
            unscanned = self.upload_attachment(headers, "unscanned.txt", b"not scanned")
        self.assertEqual((unscanned.status_code, unscanned.json()["code"]), (503, "portal.attachment_scan_unavailable"))
        with self.clean_scanner(), mock.patch(
            "beework.portal_attachments.file_store.save", side_effect=object_store.ObjectStoreError("unavailable"),
        ):
            unavailable = self.upload_attachment(headers, "storage.txt", b"storage failure")
        self.assertEqual((unavailable.status_code, unavailable.json()["code"]), (503, "portal.attachment_storage_unavailable"))
        self.settings(file_upload=False)
        disabled = self.upload_attachment(self.emp())
        self.assertEqual((disabled.status_code, disabled.json()["code"]), (403, "portal.feature_disabled"))
        disabled_chat = self.send(self.emp(), "Try the attachment", attachment_ids=[uploaded.json()["id"]])
        self.assertEqual((disabled_chat.status_code, disabled_chat.json()["code"]), (403, "portal.feature_disabled"))
        too_many = self.send(self.emp(), "Too many", attachment_ids=[str(uuid4()) for _ in range(6)])
        self.assertEqual(too_many.status_code, 422)

    def test_attachment_requires_csrf_and_is_private_across_employees_and_tenants(self) -> None:
        with self.clean_scanner():
            uploaded = self.upload_attachment(self.emp())
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        attachment_id = uploaded.json()["id"]
        employee_headers = self.emp()
        no_csrf = {key: value for key, value in employee_headers.items() if key != "X-CSRF-Token"}
        self.assertEqual(self.upload_attachment(no_csrf).status_code, 403)
        self.assertEqual(
            self.client.delete(f"/api/v1/portal/me/attachments/{attachment_id}", headers=no_csrf).status_code, 403,
        )
        for name, tenant_id in (("emp2", self.ids["tenant"]), ("empforeign", self.ids["other"])):
            headers = self.login(name, tenant_id)
            deleted = self.client.delete(f"/api/v1/portal/me/attachments/{attachment_id}", headers=headers)
            self.assertEqual(deleted.status_code, 404)
            chat = self.send(headers, "Try to read the attachment", attachment_ids=[attachment_id])
            self.assertEqual(chat.status_code, 404)

    def test_attachment_upload_obeys_the_tenant_storage_quota(self) -> None:
        headers = self.emp()
        with self.clean_scanner():
            uploaded = self.upload_attachment(headers)
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        with self.session_factory() as db:
            self.assertEqual(entitlements.quota_usage(db, self.ids["tenant"], "storage_gb"), 1)
        with self.session_factory.begin() as db:
            subscription = entitlements.get_subscription(db, self.ids["tenant"])
            subscription.quotas = {**subscription.quotas, "storage_gb": 0}
        with self.clean_scanner():
            blocked = self.upload_attachment(headers, "over-quota.md")
        self.assertEqual((blocked.status_code, blocked.json()["code"]), (409, "plan.quota_exceeded"))

    def test_unsubmitted_attachment_can_be_deleted_but_used_attachment_cannot_be_reused(self) -> None:
        headers = self.emp()
        with self.clean_scanner():
            uploaded = self.upload_attachment(headers)
        attachment_id = uploaded.json()["id"]
        with self.session_factory() as db:
            row = db.get(PortalAttachment, UUID(attachment_id))
            key = row.file_key
        removed = self.client.delete(f"/api/v1/portal/me/attachments/{attachment_id}", headers=headers)
        self.assertEqual(removed.status_code, 204)
        self.assertFalse(file_store.exists(key))
        with self.session_factory() as db:
            deleted = db.scalar(select(AuditEvent).where(AuditEvent.action == "portal_attachment.deleted"))
            self.assertIsNotNone(deleted)

        with self.clean_scanner():
            uploaded = self.upload_attachment(headers)
        attachment_id = uploaded.json()["id"]
        first = self.send(headers, "Use it", attachment_ids=[attachment_id])
        self.assertEqual(first.status_code, 200, first.text)
        deleted_used = self.client.delete(f"/api/v1/portal/me/attachments/{attachment_id}", headers=headers)
        self.assertEqual((deleted_used.status_code, deleted_used.json()["code"]), (409, "portal.attachment_already_used"))
        reused = self.send(headers, "Use it again", conversation_id=first.json()["conversation_id"], attachment_ids=[attachment_id])
        self.assertEqual((reused.status_code, reused.json()["code"]), (409, "portal.attachment_already_used"))

    def test_retention_removes_pending_and_conversation_attachments_from_storage(self) -> None:
        headers = self.emp()
        with self.clean_scanner():
            pending = self.upload_attachment(headers, "pending.txt", b"temporary")
        with self.clean_scanner():
            attached = self.upload_attachment(headers, "attached.txt", b"conversation content")
        self.assertEqual((pending.status_code, attached.status_code), (201, 201))
        with self.session_factory() as db:
            pending_row = db.get(PortalAttachment, UUID(pending.json()["id"]))
            attached_row = db.get(PortalAttachment, UUID(attached.json()["id"]))
            pending_key, attached_key = pending_row.file_key, attached_row.file_key
        reply = self.send(headers, "Ask about this", attachment_ids=[attached.json()["id"]])
        self.assertEqual(reply.status_code, 200, reply.text)

        with self.session_factory() as db:
            now = datetime.now(UTC) + timedelta(days=365)
            self.assertEqual(conversation_service.purge_expired_conversations(db, now), {self.ids["tenant"]: 1})
        self.assertFalse(file_store.exists(pending_key))
        self.assertFalse(file_store.exists(attached_key))

    def test_retention_audits_pending_attachment_cleanup_without_expired_conversations(self) -> None:
        headers = self.emp()
        with self.clean_scanner():
            uploaded = self.upload_attachment(headers, "pending.txt", b"temporary")
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        attachment_id = UUID(uploaded.json()["id"])
        with self.session_factory.begin() as db:
            attachment = db.get(PortalAttachment, attachment_id)
            attachment.created_at = datetime.now(UTC) - timedelta(days=365)
            key = attachment.file_key

        with self.session_factory() as db:
            self.assertEqual(conversation_service.purge_expired_conversations(db), {})

        self.assertFalse(file_store.exists(key))
        with self.session_factory() as db:
            self.assertIsNone(db.get(PortalAttachment, attachment_id))
            audit = db.scalar(select(AuditEvent).where(
                AuditEvent.tenant_id == self.ids["tenant"],
                AuditEvent.action == "portal_attachment.retention_purged",
            ))
            self.assertIsNotNone(audit)
            self.assertEqual(audit.details["attachments"], "1")

    def test_docx_extraction_caps_actual_xml_size_not_only_zip_metadata(self) -> None:
        from beework.portal_attachments import extract_text

        xml = b"<document>" + b"<empty/>" * 10 + b"</document>"
        with (
            mock.patch("beework.portal_attachments.MAX_FILE_BYTES", 32),
            mock.patch("beework.portal_attachments.zipfile.ZipFile") as zip_file,
        ):
            archive = zip_file.return_value.__enter__.return_value
            archive.getinfo.return_value.file_size = 1
            archive.read.return_value = xml
            archive.open.return_value = io.BytesIO(xml)
            with self.assertRaises(ApiError):
                extract_text(b"docx", "docx", 100)

    def test_another_tenant_cannot_reach_the_portal_here(self) -> None:
        foreign = {**self.login("foreign", self.ids["other"]), "X-Tenant-ID": str(self.ids["tenant"])}
        self.assertEqual(self.client.get("/api/v1/portal/me/conversations", headers=foreign).status_code, 403)
        self.assertEqual(self.send(foreign).status_code, 403)

    # -- managing conversations --------------------------------------------------------------------------

    def test_rename_pin_search_and_delete(self) -> None:
        headers = self.emp()
        first = self.send(headers, "alpha").json()["conversation_id"]
        second = self.send(headers, "beta").json()["conversation_id"]
        self.assertEqual([c["id"] for c in self.conversations(headers)["items"]], [second, first])  # most recent first
        pinned = self.patch(headers, first, pinned=True)
        self.assertEqual((pinned.status_code, pinned.json()["pinned"]), (200, True))
        self.assertEqual([c["id"] for c in self.conversations(headers)["items"]], [first, second])  # pinned first
        self.assertEqual(self.patch(headers, first, title="  周报  ").json()["title"], "周报")
        self.assertEqual([c["title"] for c in self.conversations(headers, q="周")["items"]], ["周报"])
        self.assertEqual(self.patch(headers, first, title="  ").status_code, 422)
        self.assertEqual(self.patch(headers, first, pinned=False).json()["pinned"], False)
        deleted = self.client.delete(f"/api/v1/portal/me/conversations/{first}", headers=headers)
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual([c["id"] for c in self.conversations(headers)["items"]], [second])
        self.assertEqual(self.client.get(f"/api/v1/portal/me/conversations/{first}/messages", headers=headers).status_code, 404)
        self.assertEqual(self.send(headers, "again", conversation_id=first).status_code, 404)
        with self.session_factory() as db:
            self.assertIsNotNone(db.get(Conversation, UUID(first)).deleted_at)  # soft delete: retention still decides the purge
            self.assertTrue(db.scalar(select(AuditEvent).where(AuditEvent.action == "portal_conversation.deleted")))

    # -- projects ------------------------------------------------------------------------------------------

    def project(self, headers, name="销售周报", **extra):
        return self.client.post("/api/v1/portal/me/projects", json={"name": name, "description": "d", **extra}, headers=headers)

    def test_projects_are_private_and_conversations_move_in_and_out(self) -> None:
        headers = self.emp()
        created = self.project(headers)
        self.assertEqual(created.status_code, 201, created.text)
        project = created.json()["id"]
        inside = self.send(headers, "in project", project_id=project).json()["conversation_id"]  # a new conversation inside the project
        outside = self.send(headers, "elsewhere").json()["conversation_id"]
        detail = self.client.get(f"/api/v1/portal/me/projects/{project}", headers=headers).json()
        self.assertEqual((detail["conversation_count"], [c["id"] for c in detail["conversations"]]), (1, [inside]))
        self.assertEqual(self.patch(headers, outside, project_id=project).json()["project_id"], project)  # move in
        self.assertEqual([c["id"] for c in self.conversations(headers, project_id=project)["items"]], [outside, inside])
        self.assertIsNone(self.patch(headers, inside, clear_project=True).json()["project_id"])  # move out
        renamed = self.client.patch(f"/api/v1/portal/me/projects/{project}", json={"name": "新名称", "description": ""}, headers=headers)
        self.assertEqual(renamed.json()["name"], "新名称")
        other = self.emp("emp2")
        self.assertEqual(self.client.get("/api/v1/portal/me/projects", headers=other).json(), [])
        for method, path in (("GET", f"/{project}"), ("PATCH", f"/{project}"), ("DELETE", f"/{project}")):
            response = self.client.request(method, f"/api/v1/portal/me/projects{path}", json={"name": "x"} if method == "PATCH" else None, headers=other)
            self.assertEqual(response.status_code, 404, method)
        self.assertEqual(self.send(other, "x", project_id=project).status_code, 404)
        own_conv = self.send(other, "mine").json()["conversation_id"]
        self.assertEqual(self.patch(other, own_conv, project_id=project).status_code, 404)

    def test_deleting_a_project_keeps_its_conversations(self) -> None:
        headers = self.emp()
        project = self.project(headers).json()["id"]
        conversation = self.send(headers, "keep me", project_id=project).json()["conversation_id"]
        self.assertEqual(self.client.delete(f"/api/v1/portal/me/projects/{project}", headers=headers).status_code, 204)
        kept = self.conversations(headers)["items"]
        self.assertEqual([(c["id"], c["project_id"]) for c in kept], [(conversation, None)])
        self.assertEqual(self.client.get(f"/api/v1/portal/me/projects/{project}", headers=headers).status_code, 404)
        actions = {e.action for e in self.session_factory().scalars(select(AuditEvent))}
        self.assertTrue({"portal_project.created", "portal_project.deleted"} <= actions)

    def test_project_validation(self) -> None:
        headers = self.emp()
        self.assertEqual(self.project(headers, "   ").status_code, 422)
        self.assertEqual(self.project(headers, "x" * 61).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/portal/me/projects", json={"name": "ok"}, headers={k: v for k, v in headers.items() if k != "X-CSRF-Token"}).status_code, 403)

    # -- administrator switches ----------------------------------------------------------------------------------

    def test_switched_off_features_answer_403(self) -> None:
        headers = self.emp()
        conversation = self.send(headers, "hello").json()["conversation_id"]
        project = self.project(headers).json()["id"]
        self.settings(nav_projects=False, nav_pinned=False, nav_search=False)
        headers = self.emp()
        self.assertEqual(self.client.get("/api/v1/portal/me/projects", headers=headers).status_code, 403)
        self.assertEqual(self.project(headers).status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/portal/me/projects/{project}", headers=headers).status_code, 403)
        self.assertEqual(self.patch(headers, conversation, pinned=True).status_code, 403)
        self.assertEqual(self.patch(headers, conversation, project_id=project).status_code, 403)
        self.assertEqual(self.send(headers, "x", project_id=project).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/portal/me/conversations", params={"q": "h"}, headers=headers).json()["code"], "portal.feature_disabled")
        self.assertEqual(self.patch(headers, conversation, title="still fine").status_code, 200)  # renaming is not switchable

    # -- app availability ------------------------------------------------------------------------------------------

    def test_a_delisted_app_refuses_new_messages_and_history_follows_the_setting(self) -> None:
        headers = self.emp()
        conversation = self.send(headers, "before").json()["conversation_id"]
        self.assertEqual(self.client.post(f"/api/v1/portal/apps/{self.app_id}/delist", json={"reason": "停用"}, headers=self.login("admin")).status_code, 200, "delist")
        headers = self.emp()
        gone = self.send(headers, "after", conversation_id=conversation)
        self.assertEqual((gone.status_code, gone.json()["code"]), (410, "portal.app_unavailable"))
        self.assertEqual(self.send(headers, "new").status_code, 410)
        item = self.conversations(headers)["items"][0]
        self.assertTrue(item["readonly"])  # delisted_history defaults to read-only
        self.assertEqual(self.client.get(f"/api/v1/portal/me/conversations/{conversation}/messages", headers=headers).status_code, 200)
        self.settings(delisted_history="hidden")
        headers = self.emp()
        self.assertEqual(self.conversations(headers)["items"], [])
        self.assertEqual(self.client.get(f"/api/v1/portal/me/conversations/{conversation}/messages", headers=headers).status_code, 404)

    def test_an_unavailable_source_is_a_410_too(self) -> None:
        with self.session_factory.begin() as db:
            db.get(Assistant, UUID(self.assistant_id)).status = "disabled"
        response = self.send(self.emp())
        self.assertEqual((response.status_code, response.json()["code"]), (410, "portal.app_unavailable"))

    def test_apps_out_of_scope_or_not_listed_look_missing(self) -> None:
        self.set_app(status="draft")
        self.assertEqual(self.send(self.emp()).status_code, 404)
        self.set_app(status="listed", audience="admins")
        self.assertEqual(self.send(self.emp()).status_code, 404)
        self.assertEqual(self.client.get("/api/v1/portal/me/apps", headers=self.emp()).json(), [])
        self.set_app(audience="all")
        self.assertEqual(self.send(self.emp(), app_id=str(UUID(int=5))).status_code, 404)

    def test_the_app_picker_lists_visible_apps_without_internals(self) -> None:
        apps = self.client.get("/api/v1/portal/me/apps", headers=self.emp()).json()
        self.assertEqual([(a["name"], a["category"]) for a in apps], [("员工助手", "员工服务")])
        self.assertTrue({"source_type", "source_id", "status"}.isdisjoint(apps[0]))

    # -- the app library (T-144) -------------------------------------------------------------------------------

    def add_app(self, name: str, category: str, description: str = "", featured: bool = False, **extra) -> str:
        admin = self.login("admin")
        assistant = self.make_assistant(admin, name, "p")
        self.client.post(f"/api/v1/assistants/{assistant}/publish", json={}, headers=admin)
        created = self.client.post(
            "/api/v1/portal/apps",
            json={"source_type": "agent", "source_id": assistant, "name": name, "description": description, "category": category,
                  "audience": extra.get("audience", "all"), "mode": "chat", "icon": "sparkles", "featured": featured,
                  "organization_ids": extra.get("organization_ids", [])},
            headers=admin,
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.client.post(f"/api/v1/portal/apps/{created.json()['id']}/list", json={}, headers=admin).status_code, 200)
        return created.json()["id"]

    def library(self, headers, **params):
        return self.client.get("/api/v1/portal/me/app-library", params=params, headers=headers)

    def test_the_library_searches_filters_and_puts_recommended_apps_first(self) -> None:
        self.add_app("合同审阅", "法务", "检查合同条款风险")
        self.add_app("差旅助手", "行政", "报销与出差", featured=True)
        headers = self.emp()
        everything = self.library(headers).json()
        self.assertEqual((everything["total"], everything["categories"]), (3, ["员工服务", "法务", "行政"]))
        self.assertEqual(everything["items"][0]["name"], "差旅助手")  # recommended first
        self.assertEqual([a["name"] for a in self.library(headers, q="条款").json()["items"]], ["合同审阅"])  # description
        self.assertEqual([a["name"] for a in self.library(headers, q="法务").json()["items"]], ["合同审阅"])  # category text
        self.assertEqual([a["name"] for a in self.library(headers, category="行政").json()["items"]], ["差旅助手"])
        self.assertEqual(self.library(headers, q="没有这个").json()["items"], [])
        self.assertEqual(self.library(headers, q="没有这个").json()["categories"], ["员工服务", "法务", "行政"])  # chips stay stable

    def test_the_library_shows_only_what_this_employee_may_use(self) -> None:
        with self.session_factory.begin() as db:
            sales = Organization(tenant_id=self.ids["tenant"], name="Sales", parent_id=db.scalar(select(Organization.id).where(Organization.tenant_id == self.ids["tenant"], Organization.parent_id.is_(None))))
            db.add(sales)
            db.flush()
            child = Organization(tenant_id=self.ids["tenant"], name="Sales East", parent_id=sales.id)
            db.add(child)
            db.flush()
            db.scalar(select(Membership).where(Membership.user_id == self.ids["emp1"])).organization_id = child.id
            sales_id = str(sales.id)
        self.add_app("销售专用", "销售", audience="orgs", organization_ids=[sales_id])  # an organization includes its children
        self.add_app("仅管理员", "管理", audience="admins")
        names = {a["name"] for a in self.library(self.emp("emp1")).json()["items"]}
        self.assertEqual(names, {"员工助手", "销售专用"})
        self.assertEqual({a["name"] for a in self.library(self.emp("emp2")).json()["items"]}, {"员工助手"})
        admin_names = {a["name"] for a in self.library(self.login("admin")).json()["items"]}
        self.assertEqual(admin_names, {"员工助手", "仅管理员"}.union({"销售专用"}))
        # delisting or a stopped source removes the app at once
        self.assertEqual(self.client.post(f"/api/v1/portal/apps/{self.app_id}/delist", json={"reason": "x"}, headers=self.login("admin")).status_code, 200)
        self.assertEqual({a["name"] for a in self.library(self.emp("emp1")).json()["items"]}, {"销售专用"})

    def test_an_app_detail_is_visible_only_when_the_app_is(self) -> None:
        admins_only = self.add_app("仅管理员", "管理", audience="admins")
        headers = self.emp()
        self.assertEqual(self.client.get(f"/api/v1/portal/me/apps/{self.app_id}", headers=headers).json()["name"], "员工助手")
        self.assertEqual(self.client.get(f"/api/v1/portal/me/apps/{admins_only}", headers=headers).status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/portal/me/apps/{UUID(int=3)}", headers=headers).status_code, 404)
        self.assertEqual(self.send(headers, app_id=admins_only).status_code, 404)  # a forged id cannot start a conversation

    def test_the_library_follows_the_switch_and_the_seat(self) -> None:
        self.settings(nav_app_library=False)
        headers = self.emp()
        self.assertEqual(self.library(headers).json()["code"], "portal.feature_disabled")
        self.assertEqual(len(self.client.get("/api/v1/portal/me/apps", headers=headers).json()), 1)  # the chat picker is not the library
        self.settings(nav_app_library=True)
        with self.session_factory.begin() as db:
            tenant = db.get(Tenant, self.ids["tenant"])
            entitlements.change_subscription(db, tenant, tenant.plan, portal_mode="named", portal_seats=5, portal_overage="hard")
        denied = self.library(self.emp())
        self.assertEqual((denied.status_code, denied.json()["code"]), (403, "portal.seat_required"))
        self.assertEqual(self.client.get(f"/api/v1/portal/me/apps/{self.app_id}", headers=self.emp()).status_code, 403)

    def test_an_empty_library_is_empty_not_an_error(self) -> None:
        self.client.post(f"/api/v1/portal/apps/{self.app_id}/delist", json={"reason": "x"}, headers=self.login("admin"))
        body = self.library(self.emp()).json()
        self.assertEqual((body["items"], body["categories"], body["total"]), ([], [], 0))

    def test_conversation_continuation_must_use_the_same_app(self) -> None:
        conversation = self.send(self.emp()).json()["conversation_id"]
        with self.session_factory.begin() as db:
            from beework.models.portal import PortalApp

            other = PortalApp(tenant_id=self.ids["tenant"], source_type="agent", source_id=UUID(self.assistant_id), name="Other", status="listed")
            db.add(other)
            db.flush()
            other_id = str(other.id)
        self.assertEqual(self.send(self.emp(), conversation_id=conversation, app_id=other_id).status_code, 404)

    # -- seats, validation ---------------------------------------------------------------------------------------------

    def test_every_endpoint_needs_a_portal_seat(self) -> None:
        with self.session_factory.begin() as db:
            tenant = db.get(Tenant, self.ids["tenant"])
            entitlements.change_subscription(db, tenant, tenant.plan, portal_mode="named", portal_seats=5, portal_overage="hard")
        headers = self.emp()
        calls = (
            ("GET", "/api/v1/portal/me/apps", None), ("GET", "/api/v1/portal/me/conversations", None),
            ("POST", "/api/v1/portal/me/chat", {"app_id": self.app_id, "message": "hi", "stream": False}),
            ("GET", f"/api/v1/portal/me/conversations/{UUID(int=1)}/messages", None),
            ("PATCH", f"/api/v1/portal/me/conversations/{UUID(int=1)}", {"pinned": True}),
            ("DELETE", f"/api/v1/portal/me/conversations/{UUID(int=1)}", None),
            ("GET", "/api/v1/portal/me/projects", None), ("POST", "/api/v1/portal/me/projects", {"name": "x"}),
        )
        for method, path, body in calls:
            response = self.client.request(method, path, json=body, headers=headers)
            self.assertEqual((response.status_code, response.json().get("code")), (403, "portal.seat_required"), path)

    def test_message_validation(self) -> None:
        headers = self.emp()
        self.assertEqual(self.send(headers, "   ").status_code, 422)
        self.assertEqual(self.send(headers, "").status_code, 422)
        no_csrf = {k: v for k, v in headers.items() if k != "X-CSRF-Token"}
        self.assertEqual(self.send(no_csrf).status_code, 403)
        self.client.cookies.clear()
        self.assertEqual(self.send(headers).status_code, 401)


for _name in [n for n in dir(test_open_api.OpenApiTests) if n.startswith("test_")]:
    setattr(PortalChatTests, _name, None)

if __name__ == "__main__":
    unittest.main()
