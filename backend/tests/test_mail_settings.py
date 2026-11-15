"""Platform mail server settings: stored in the database, password sealed, test send, and the worker uses them."""

import smtplib
import unittest
from datetime import UTC, datetime
from unittest import mock
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from beework import mail as mail_service
from beework.config import settings
from beework.db import get_db
from beework.main import app
from beework.models import AuditEvent, Base, Membership, Organization, Tenant, User
from beework.models.mail import MailDelivery, MailSetting
from beework.security import hash_password
from beework.worker.queue import claim_jobs, execute_job
from isolation import disable_external_integrations

PASSWORD = "correct horse battery"
SECRET = "smtp-pass-SENTINEL-98765"
GOOD = {"transport": "smtp", "host": "smtp.example.com", "port": 587, "username": "mailer", "password": SECRET,
        "use_tls": True, "use_ssl": False, "mail_from": "BeeWork <no-reply@example.com>"}


class MailSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(cls.engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)

        def override():
            with cls.session_factory() as db:
                yield db

        app.dependency_overrides[get_db] = override
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.pop(get_db, None)
        cls.engine.dispose()

    def setUp(self) -> None:
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        mail_service.set_transport(None)
        for name in ("mail_transport", "smtp_host", "smtp_port", "smtp_user", "smtp_password", "smtp_use_tls", "smtp_use_ssl", "mail_from"):
            self.addCleanup(setattr, settings, name, getattr(settings, name))
        settings.mail_transport, settings.smtp_host, settings.smtp_port = "smtp", "mailpit", 1025
        settings.smtp_user, settings.smtp_password, settings.smtp_use_tls, settings.smtp_use_ssl = "", "", False, False
        settings.mail_from = "BeeWork <no-reply@beework.local>"
        with self.session_factory.begin() as db:
            db.add(User(email="platform@example.com", display_name="Platform", password_hash=hash_password(PASSWORD), is_platform_admin=True))
            member = User(email="member@example.com", display_name="Member", password_hash=hash_password(PASSWORD))
            tenant = Tenant(name="Acme", slug="acme")
            db.add_all([member, tenant])
            db.flush()
            organization = Organization(tenant_id=tenant.id, name="Acme", parent_id=None)
            db.add(organization)
            db.flush()
            db.add(Membership(user_id=member.id, tenant_id=tenant.id, organization_id=organization.id, role="tenant_admin", status="active"))

    def login(self, email: str = "platform@example.com") -> dict[str, str]:
        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        return {"X-CSRF-Token": self.client.cookies.get("beework_csrf")}

    def save(self, headers, **overrides):
        return self.client.put("/api/v1/platform/mail/settings", json={**GOOD, **overrides}, headers=headers)

    # --- reading ------------------------------------------------------------------------------------------------

    def test_without_saved_settings_the_environment_is_shown_and_used(self) -> None:
        self.login()
        body = self.client.get("/api/v1/platform/mail/settings").json()
        self.assertEqual((body["source"], body["host"], body["port"], body["transport"]), ("environment", "mailpit", 1025, "smtp"))
        self.assertFalse(body["has_password"])
        with self.session_factory() as db:
            self.assertEqual(mail_service.effective_config(db).source, "environment")

    def test_only_platform_administrators_can_read_or_change_the_settings(self) -> None:
        headers = self.login("member@example.com")
        self.assertEqual(self.client.get("/api/v1/platform/mail/settings").status_code, 403)
        self.assertEqual(self.save(headers).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/platform/mail/test", json={}, headers=headers).status_code, 403)

    # --- saving -------------------------------------------------------------------------------------------------

    def test_saving_stores_the_password_sealed_and_never_returns_it(self) -> None:
        headers = self.login()
        response = self.save(headers)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual((body["source"], body["host"], body["has_password"], body["updated_by_name"]), ("database", "smtp.example.com", True, "Platform"))
        self.assertNotIn(SECRET, response.text)
        self.assertNotIn(SECRET, self.client.get("/api/v1/platform/mail/settings").text)
        with self.session_factory() as db:
            row = db.get(MailSetting, "platform")
            self.assertNotIn(SECRET, row.password_encrypted)
            self.assertTrue(row.password_encrypted.startswith("bw1."))
            self.assertEqual(mail_service.effective_config(db).password, SECRET)  # and it still decrypts for sending

    def test_leaving_the_password_empty_keeps_it_and_clearing_removes_it(self) -> None:
        headers = self.login()
        self.save(headers)
        kept = self.save(headers, password=None, host="smtp2.example.com")
        self.assertTrue(kept.json()["has_password"])
        with self.session_factory() as db:
            self.assertEqual(mail_service.effective_config(db).password, SECRET)
        cleared = self.save(headers, password=None, clear_password=True, username="", use_tls=False)
        self.assertFalse(cleared.json()["has_password"])

    def test_unsafe_or_incomplete_settings_are_refused_with_a_reason(self) -> None:
        headers = self.login()
        for overrides, fragment in [
            ({"host": ""}, "服务器地址"),
            ({"use_tls": False, "use_ssl": False}, "明文"),      # a login over plain text
            ({"use_tls": True, "use_ssl": True}, "只能选一种"),
            ({"mail_from": "not-an-address"}, "邮箱地址"),
        ]:
            response = self.save(headers, **overrides)
            self.assertEqual(response.status_code, 422, (overrides, response.text))
            self.assertIn(fragment, response.json()["detail"])
        self.assertEqual(self.save(headers, port=70000).status_code, 422)
        with self.session_factory() as db:
            self.assertIsNone(db.get(MailSetting, "platform"))  # nothing was stored

    def test_console_transport_needs_no_server(self) -> None:
        headers = self.login()
        response = self.save(headers, transport="console", host="", username="", password=None, use_tls=False)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["transport"], "console")

    def test_saving_is_audited_without_the_password(self) -> None:
        headers = self.login()
        self.save(headers)
        with self.session_factory() as db:
            event_row = db.scalar(select(AuditEvent).where(AuditEvent.action == "mail_settings.updated"))
            self.assertEqual(event_row.details["host"], "smtp.example.com")
            self.assertNotIn(SECRET, str(event_row.details))

    # --- test send ----------------------------------------------------------------------------------------------

    def test_a_test_mail_goes_to_the_administrator_by_default_and_uses_the_saved_settings(self) -> None:
        headers = self.login()
        self.save(headers)
        with mock.patch.object(mail_service.SmtpTransport, "send", autospec=True) as send:
            response = self.client.post("/api/v1/platform/mail/test", json={}, headers=headers)
        self.assertEqual(response.json(), {"ok": True, "error": None, "recipient_masked": mail_service.mask_email("platform@example.com")})
        transport, kwargs = send.call_args.args[0], send.call_args.kwargs
        self.assertEqual((transport.host, transport.username, transport.password), ("smtp.example.com", "mailer", SECRET))
        self.assertEqual(kwargs["to_addr"], "platform@example.com")
        self.assertEqual(kwargs["from_addr"], "BeeWork <no-reply@example.com>")

    def test_unsaved_values_can_be_tried_without_saving_and_keep_the_stored_password(self) -> None:
        headers = self.login()
        self.save(headers)
        with mock.patch.object(mail_service.SmtpTransport, "send", autospec=True) as send:
            response = self.client.post("/api/v1/platform/mail/test", json={"to": "me@example.org", "settings": {**GOOD, "host": "try.example.com", "password": None}}, headers=headers)
        self.assertTrue(response.json()["ok"])
        transport = send.call_args.args[0]
        self.assertEqual((transport.host, transport.password), ("try.example.com", SECRET))  # the stored password was reused
        with self.session_factory() as db:
            self.assertEqual(db.get(MailSetting, "platform").host, "smtp.example.com")  # and nothing was saved

    def test_a_failed_test_returns_a_safe_code_not_the_provider_message(self) -> None:
        headers = self.login()
        self.save(headers)
        cases = [(smtplib.SMTPAuthenticationError(535, b"bad creds for mailer@x"), "smtp_auth_failed"), (ConnectionRefusedError("10.0.0.5:587 refused"), "smtp_unreachable")]
        for exc, code in cases:
            with mock.patch.object(mail_service.SmtpTransport, "send", side_effect=exc):
                response = self.client.post("/api/v1/platform/mail/test", json={}, headers=headers)
            self.assertEqual((response.status_code, response.json()["ok"], response.json()["error"]), (200, False, code))
            self.assertNotIn("10.0.0.5", response.text)
            self.assertNotIn("mailer@x", response.text)

    def test_the_test_mail_is_audited_with_a_masked_recipient(self) -> None:
        headers = self.login()
        with mock.patch.object(mail_service.SmtpTransport, "send", autospec=True):
            self.client.post("/api/v1/platform/mail/test", json={"to": "someone@example.org"}, headers=headers)
        with self.session_factory() as db:
            event_row = db.scalar(select(AuditEvent).where(AuditEvent.action == "mail.test_sent"))
            self.assertNotIn("someone@example.org", str(event_row.details))

    def test_the_platform_audit_list_survives_details_that_are_not_text(self) -> None:
        """A record whose details hold a flag or a number (audit rows cannot be edited) must not make the list fail for everybody."""
        headers = self.login()
        with mock.patch.object(mail_service.SmtpTransport, "send", autospec=True):
            self.client.post("/api/v1/platform/mail/test", json={}, headers=headers)
        self.save(headers)
        with self.session_factory.begin() as db:
            db.add(AuditEvent(action="legacy.record", details={"ok": True, "port": 587, "nested": {"a": 1}}))
        listed = self.client.get("/api/v1/platform/audit/events?limit=50", headers=headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        legacy = next(e for e in listed.json()["events"] if e["description"] in ("legacy.record",))
        self.assertEqual((legacy["details"]["ok"], legacy["details"]["port"]), ("true", "587"))
        sent = next(e for e in listed.json()["events"] if e["description"] == "发送测试邮件")
        self.assertEqual(sent["details"]["ok"], "true")  # new records are written as text in the first place

    # --- the worker ---------------------------------------------------------------------------------------------

    def test_the_worker_sends_with_the_saved_settings_and_follows_later_changes(self) -> None:
        headers = self.login()
        self.save(headers)

        def deliver() -> object:
            with self.session_factory.begin() as db:
                mail_service.send_mail(db, tenant_id=None, to=f"u{uuid4().hex[:6]}@example.org", template="generic_notification",
                                       context={"title": "t", "message": "m", "link": ""})
            with self.session_factory.begin() as db:
                ids = [job.id for job in claim_jobs(db, "w1", limit=5)]
            with mock.patch.object(mail_service.SmtpTransport, "send", autospec=True) as send:
                for job_id in ids:
                    with self.session_factory() as db:
                        execute_job(db, job_id, now=datetime.now(UTC))
            return send

        first = deliver()
        self.assertEqual((first.call_args.args[0].host, first.call_args.kwargs["from_addr"]), ("smtp.example.com", "BeeWork <no-reply@example.com>"))
        self.save(headers, host="smtp-new.example.com", mail_from="Ops <ops@example.com>")
        second = deliver()  # no restart: the next mail reads the new settings
        self.assertEqual((second.call_args.args[0].host, second.call_args.kwargs["from_addr"]), ("smtp-new.example.com", "Ops <ops@example.com>"))
        with self.session_factory() as db:
            self.assertEqual([d.status for d in db.scalars(select(MailDelivery))], ["sent", "sent"])


if __name__ == "__main__":
    unittest.main()
