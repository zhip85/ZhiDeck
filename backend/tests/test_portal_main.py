"""T-197 employee capability-card endpoint, including FX-WP-CARD-1."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

import test_portal_chat
import zhideck.api  # noqa: F401  (initialize API before schema imports)
from zhideck.api import portal_main
from zhideck.config import settings
from zhideck.integrations import devauto
from zhideck.models import AuditEvent, Membership
from zhideck.models.app_management import AppMount
from zhideck.models.app_registry import RegisteredApp
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation
from zhideck.models.portal import PortalApp
from zhideck.models.runtime import Run
from zhideck.schemas.devauto import DevAutoSnapshot
from zhideck.schemas.portal_main import CloudCapabilityCard, LocalCapabilityCard

URL = "/api/v1/portal/me/capability-cards"


class PortalMainTests(test_portal_chat.PortalChatTests):
    def test_fx_wp_card_1(self):
        fixture = json.loads((Path(__file__).parent / "fixtures" / "FX-WP-CARD-1.json").read_text())
        models = {"cloud": CloudCapabilityCard, "local": LocalCapabilityCard}
        candidates = [(row["rank"], models[row["card"]["execution"]].model_validate(row["card"])) for row in fixture["candidates"]]
        headers = self.emp()
        with patch.object(portal_main, "scenario_candidates", return_value=candidates):
            reply = self.client.get(URL, headers=headers)
        self.assertEqual(reply.status_code, 200, reply.text)
        by_id = {row["card"]["id"]: row["card"] for row in fixture["candidates"]}
        self.assertEqual(reply.json()["items"], [by_id[identifier] for identifier in fixture["expected_order"]])

    def test_cards_only_include_apps_available_to_the_portal_employee(self):
        headers = self.emp()
        reply = self.client.get(URL, headers=headers)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual([card["app_id"] for card in reply.json()["items"]], [self.app_id])
        with self.session_factory.begin() as db:
            db.get(PortalApp, UUID(self.app_id)).audience = "admins"
        self.assertEqual(self.client.get(URL, headers=headers).json()["items"], [])
        foreign = self.login("empforeign", tenant=self.ids["other"])
        self.assertEqual(self.client.get(URL, headers=foreign).json()["items"], [])


    def test_devauto_portal_entries_and_overview_use_the_same_tenant_boundary(self):
        tenant = self.ids["tenant"]
        with self.session_factory.begin() as db:
            app = RegisteredApp(app_key="devauto", name="DevAuto")
            db.add(app)
            db.flush()
            mount = AppMount(app_id=app.id, tenant_id=tenant, enabled=True)
            db.add_all([mount, AppMount(app_id=app.id, tenant_id=self.ids["other"], enabled=True)])
            db.flush()
            mount_id = mount.id

        path = "/api/v1/portal/me/devauto"
        library = "/api/v1/portal/me/app-library"
        snapshot = DevAutoSnapshot.model_validate({
            "tenant_id": tenant, "observed_at": "2026-12-16T08:00:00Z",
            "queues": [{"lane": lane, "queued": 0, "running": 0, "done": 0} for lane in ("primary", "secondary")],
            "tasks": [], "confirmations": None, "confirmation_pending": None, "stale_running": 0,
        })
        with (
            patch.object(settings, "devauto_tenant_id", tenant),
            patch.object(settings, "devauto_snapshot_url", "http://devauto.invalid/snapshot"),
            patch.object(devauto, "read_overview", return_value=snapshot) as upstream,
        ):
            employee = self.emp()
            self.assertIn("devauto", [item["id"] for item in self.client.get(URL, headers=employee).json()["items"]])
            enabled_library = self.client.get(library, headers=employee)
            self.assertEqual(enabled_library.status_code, 200)
            self.assertIn("devauto", [item["mode"] for item in enabled_library.json()["items"]])
            selected = self.client.get(library, params={"q": "队列", "category": "DevAuto"}, headers=employee)
            self.assertEqual([item["mode"] for item in selected.json()["items"]], ["devauto"])
            self.assertEqual(self.client.get(library, params={"q": "unmatched"}, headers=employee).json()["items"], [])
            other = self.login("empforeign", tenant=self.ids["other"])
            self.assertEqual(self.client.get(library, headers=other).json()["items"], [])
            self.assertEqual(self.client.get(path, headers=other).status_code, 404)
            employee = self.emp()
            self.assertEqual(self.client.get(path, headers={**employee, "X-Tenant-ID": str(self.ids["other"])}).status_code, 404)
            upstream.assert_not_called()
            reply = self.client.get(path, headers=employee)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(reply.headers["cache-control"], "private, no-store")
            self.assertNotIn("tenant_id", reply.json())
            upstream.assert_called_once_with(tenant)

            upstream.side_effect = devauto.DevAutoUnavailable
            self.assertEqual(self.client.get(path, headers=employee).status_code, 503)
            with self.session_factory.begin() as db:
                db.get(AppMount, mount_id).enabled = False
            self.assertEqual(self.client.get(path, headers=employee).status_code, 404)
            self.assertNotIn("devauto", [item["id"] for item in self.client.get(URL, headers=employee).json()["items"]])
            disabled_library = self.client.get(library, headers=employee)
            self.assertEqual(disabled_library.status_code, 200)
            self.assertNotIn("devauto", [item["mode"] for item in disabled_library.json()["items"]])
            with self.session_factory.begin() as db:
                db.get(AppMount, mount_id).enabled = True
                member = db.scalar(select(Membership).where(Membership.user_id == self.ids["emp1"]))
                member.role = "viewer"
            self.assertEqual(self.client.get(path, headers=employee).status_code, 403)

    def stream_turn(self, headers, **body):
        return self.client.post("/api/v1/portal/me/chat", json={"stream": True, **body}, headers=headers)

    def stream_frames(self, reply):
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertTrue(reply.headers["content-type"].startswith("text/event-stream"))
        return [
            (frame.splitlines()[0].removeprefix("event: "), json.loads(frame.split("data: ", 1)[1]))
            for frame in reply.text.split("\n\n") if frame.startswith("event: ")
        ]

    def test_legacy_project_session_resumes_with_same_id_version_and_attachment(self):
        self.assertEqual(self.set_default_agent(self.assistant_id), 200)
        headers = self.emp()
        project = self.project(headers, name="WP-01 Existing project").json()
        legacy = self.ask_without_an_app(headers, "WP-01 Existing history", project_id=project["id"]).json()
        recent = self.ask_without_an_app(headers, "WP-01 Recent history").json()
        sid = legacy["conversation_id"]
        self.assertEqual(self.patch(headers, sid, pinned=True).status_code, 200)
        with self.clean_scanner():
            uploaded = self.upload_attachment(headers)
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        attachment = uploaded.json()
        turn = {"message": "Continue legacy", "conversation_id": sid, "attachment_ids": [attachment["id"]], "client_message_id": "wp01-legacy-0001"}

        first = self.stream_frames(self.stream_turn(headers, **turn))
        replay = self.stream_frames(self.stream_turn(headers, **turn))
        self.assertEqual(first[0], replay[0])
        self.assertEqual(first[0][1]["conversation_id"], sid)
        self.assertEqual(first[-1][0], "done")
        self.assertEqual(first[-1], replay[-1])
        changed = self.stream_turn(headers, **{**turn, "attachment_ids": []})
        self.assertEqual((changed.status_code, changed.json()["code"]), (409, "cross_end.idempotency_conflict"))

        old_run_id, new_run_id = UUID(legacy["run_id"]), UUID(first[0][1]["run_id"])
        with self.session_factory() as db:
            old_run, new_run = db.get(Run, old_run_id), db.get(Run, new_run_id)
            conversation = db.get(Conversation, UUID(sid))
            self.assertEqual(conversation.portal_agent_snapshot["kind"], "legacy_assistant")
            self.assertEqual((new_run.assistant_id, new_run.version_id), (UUID(self.assistant_id), old_run.version_id))
            self.assertEqual(new_run.id, new_run_id)
            self.assertEqual(db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "cross_end.message_sent")), 1)
        portal = self.client.get(f"/api/v1/portal/me/conversations/{sid}/messages", headers=headers).json()
        cross_end = self.client.get(f"/api/v1/cross-end/sessions/{sid}/messages", headers=headers).json()
        self.assertEqual(cross_end["session_id"], sid)
        self.assertEqual([m["id"] for m in portal["messages"]], [m["id"] for m in cross_end["messages"]])
        self.assertEqual(len(portal["messages"]), 4)
        self.assertEqual(portal["messages"][2]["attachments"][0]["id"], attachment["id"])
        self.assertEqual(portal["conversation"]["project_id"], project["id"])
        self.assertTrue(portal["conversation"]["pinned"])
        listed = self.conversations(headers)
        self.assertEqual({item["id"] for item in listed["items"]}, {sid, recent["conversation_id"]})
        self.assertEqual([item["id"] for item in self.conversations(headers, q="Existing history")["items"]], [sid])
        details = self.client.get(f"/api/v1/portal/me/projects/{project['id']}", headers=headers).json()
        self.assertEqual(details["id"], project["id"])

    def test_legacy_failures_keep_history_and_do_not_switch_agent(self):
        self.assertEqual(self.set_default_agent(self.assistant_id), 200)
        headers = self.emp()
        original = self.ask_without_an_app(headers, "Legacy history").json()
        sid = original["conversation_id"]
        history_url = f"/api/v1/portal/me/conversations/{sid}/messages"
        with self.session_factory() as db:
            snapshot = db.get(Conversation, UUID(sid)).portal_agent_snapshot
        for replacement, reason in ((None, "legacy_origin_unknown"), ({"kind": "legacy_assistant"}, "legacy_version_unknown")):
            with self.session_factory.begin() as db:
                db.get(Conversation, UUID(sid)).portal_agent_snapshot = replacement
            failure = self.stream_turn(headers, conversation_id=sid, client_message_id="wp01-missing-map", message="Continue")
            self.assertEqual((failure.status_code, failure.json()["code"]), (409, f"portal.{reason}"))
            history = self.client.get(history_url, headers=headers).json()
            self.assertEqual((len(history["messages"]), history["conversation"]["readonly_reason"]), (2, reason))

        with self.session_factory.begin() as db:
            db.get(Conversation, UUID(sid)).portal_agent_snapshot = snapshot
        failure_turn = {"conversation_id": sid, "client_message_id": "wp01-failed-call", "message": "Provider failure"}
        with patch("zhideck.runtime.executor.gateway_llm", return_value=test_portal_chat.test_open_api.ScriptedChat(error=RuntimeError("provider offline"))):
            failed = self.stream_frames(self.stream_turn(headers, **failure_turn))
            replay = self.stream_frames(self.stream_turn(headers, **failure_turn))
        self.assertEqual(failed[0], replay[0])
        self.assertEqual((failed[-1][0], replay[-1][0]), ("error", "error"))
        history = self.client.get(history_url, headers=headers).json()
        self.assertEqual([m["content"] for m in history["messages"] if m["role"] == "user"], ["Legacy history", "Provider failure"])

        with self.session_factory.begin() as db:
            db.get(Assistant, UUID(self.assistant_id)).status = "disabled"
        unavailable = self.stream_turn(headers, conversation_id=sid, client_message_id="wp01-disabled", message="Continue")
        self.assertEqual((unavailable.status_code, unavailable.json()["code"]), (409, "assistant_disabled"))
        self.assertEqual(self.client.get(history_url, headers=headers).json()["messages"], history["messages"])
        config = self.client.get("/api/v1/portal/me/config", headers=headers).json()
        self.assertEqual((config["default_agent_mode"], config["default_agent_ready"]), ("legacy_assistant", False))

    def test_keyed_portal_stream_enforces_validation_csrf_and_session_scope(self):
        headers = self.emp()
        sid = self.send(headers, "Private session").json()["conversation_id"]
        turn = {"message": "Continue", "conversation_id": sid, "client_message_id": "wp01-private-0001"}
        self.assertEqual(self.stream_turn(headers, **{**turn, "client_message_id": "short"}).status_code, 422)
        self.assertEqual(self.stream_turn({"X-Tenant-ID": headers["X-Tenant-ID"]}, **turn).status_code, 403)
        self.assertEqual(self.stream_turn(self.emp("emp2"), **turn).status_code, 404)
        self.assertEqual(self.stream_turn(self.login("empforeign", self.ids["other"]), **turn).status_code, 404)
        self.assertEqual(self.stream_turn(self.emp(), **{**turn, "conversation_id": str(uuid4())}).status_code, 404)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(PortalMainTests(name) for name in (
        "test_fx_wp_card_1",
        "test_cards_only_include_apps_available_to_the_portal_employee",
        "test_devauto_portal_entries_and_overview_use_the_same_tenant_boundary",
        "test_legacy_project_session_resumes_with_same_id_version_and_attachment",
        "test_legacy_failures_keep_history_and_do_not_switch_agent",
        "test_keyed_portal_stream_enforces_validation_csrf_and_session_scope",
    ))
