"""Emailed password reset: the public form, the one-time link, and the administrator's "send a reset email" (never a password)."""

import re
import unittest
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from beework import mail as mail_service
from beework.db import get_db
from beework.main import app
from beework.models import AuditEvent, Base, Membership, Organization, Tenant, User
from beework.models.login_policy import PasswordResetToken
from beework.security import hash_password, verify_password
from beework.worker.queue import claim_jobs, execute_job
from isolation import disable_external_integrations
from test_mail import RecordingTransport

OLD = "the old password 123"
NEW = "a brand new password 456"


class PasswordResetTests(unittest.TestCase):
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
        self.transport = RecordingTransport()
        mail_service.set_transport(self.transport)
        self.addCleanup(mail_service.set_transport, None)
        self.ids: dict[str, object] = {}
        with self.session_factory.begin() as db:
            tenant = Tenant(name="Acme", slug="acme")
            other = Tenant(name="Other", slug="other")
            db.add_all([tenant, other])
            db.flush()
            self.ids["tenant"] = tenant.id
            for t in (tenant, other):
                org = Organization(tenant_id=t.id, name=t.name, parent_id=None)
                db.add(org)
                db.flush()
                self.ids[f"org-{t.slug}"] = org.id
            for name, role, t in (("admin", "tenant_admin", tenant), ("emp", "employee", tenant), ("outsider", "employee", other)):
                user = User(email=f"{name}@example.com", display_name=name, password_hash=hash_password(OLD))
                db.add(user)
                db.flush()
                self.ids[name] = user.id
                db.add(Membership(tenant_id=t.id, user_id=user.id, organization_id=self.ids[f"org-{t.slug}"], role=role, status="active"))

    def deliver(self) -> None:
        with self.session_factory.begin() as db:
            ids = [job.id for job in claim_jobs(db, "w1", limit=20)]
        for job_id in ids:
            with self.session_factory() as db:
                execute_job(db, job_id, now=datetime.now(UTC))

    def login(self, name: str, password: str = OLD):
        self.client.cookies.clear()
        return self.client.post("/api/v1/auth/login", json={"email": f"{name}@example.com", "password": password})

    def csrf(self) -> dict[str, str]:
        return {"X-CSRF-Token": self.client.cookies.get("beework_csrf")}

    def token_from_mail(self) -> str:
        body = self.transport.sent[-1]["body_text"]
        return re.search(r"reset-password\?token=([\w-]+)", body).group(1)

    # --- the public form ------------------------------------------------------------------------------

    def test_the_answer_is_the_same_for_a_known_and_an_unknown_address_and_only_a_known_one_gets_mail(self) -> None:
        known = self.client.post("/api/v1/auth/password/forgot", json={"email": "emp@example.com"})
        unknown = self.client.post("/api/v1/auth/password/forgot", json={"email": "nobody@example.com"})
        self.assertEqual((known.status_code, known.json()), (unknown.status_code, unknown.json()))
        self.deliver()
        self.assertEqual([m["to_addr"] for m in self.transport.sent], ["emp@example.com"])
        self.assertIn("reset-password?token=", self.transport.sent[0]["body_text"])

    def test_a_second_request_within_a_minute_sends_nothing_more_and_gives_the_same_answer(self) -> None:
        first = self.client.post("/api/v1/auth/password/forgot", json={"email": "emp@example.com"})
        again = self.client.post("/api/v1/auth/password/forgot", json={"email": "emp@example.com"})
        self.assertEqual((first.status_code, again.status_code), (202, 202))
        self.deliver()
        self.assertEqual(len(self.transport.sent), 1)

    def test_the_token_is_stored_only_as_a_hash(self) -> None:
        self.client.post("/api/v1/auth/password/forgot", json={"email": "emp@example.com"})
        self.deliver()
        token = self.token_from_mail()
        with self.session_factory() as db:
            row = db.scalar(select(PasswordResetToken))
            self.assertNotEqual(row.token_hash, token)
            self.assertNotIn(token, row.token_hash)

    # --- using the link -------------------------------------------------------------------------------

    def request_token(self, who: str = "emp") -> str:
        self.client.post("/api/v1/auth/password/forgot", json={"email": f"{who}@example.com"})
        self.deliver()
        return self.token_from_mail()

    def test_the_link_sets_a_new_password_once_and_ends_every_session(self) -> None:
        self.assertEqual(self.login("emp").status_code, 200)
        old_session = self.client.cookies.get("beework_access")
        token = self.request_token()
        done = self.client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": NEW})
        self.assertEqual(done.status_code, 204, done.text)
        self.assertEqual(self.login("emp", NEW).status_code, 200)
        self.assertEqual(self.login("emp", OLD).status_code, 401)
        self.client.cookies.clear()
        self.client.cookies.set("beework_access", old_session)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)  # the session from before the reset is gone
        again = self.client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": "yet another password 789"})
        self.assertEqual((again.status_code, again.json()["code"]), (422, "auth.reset_link_invalid"))  # a link works once

    def test_a_wrong_or_expired_token_is_refused_the_same_way(self) -> None:
        token = self.request_token()
        wrong = self.client.post("/api/v1/auth/password/reset", json={"token": "x" * 43, "new_password": NEW})
        self.assertEqual((wrong.status_code, wrong.json()["code"]), (422, "auth.reset_link_invalid"))
        with self.session_factory.begin() as db:
            db.scalar(select(PasswordResetToken)).expires_at = datetime.now(UTC) - timedelta(minutes=1)
        expired = self.client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": NEW})
        self.assertEqual((expired.status_code, expired.json()["code"]), (422, "auth.reset_link_invalid"))
        self.assertEqual(self.login("emp", OLD).status_code, 200)  # nothing changed

    def test_the_new_password_must_pass_the_policy_and_differ_from_the_old_one(self) -> None:
        token = self.request_token()
        weak = self.client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": "short"})
        self.assertEqual(weak.status_code, 422)
        same = self.client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": OLD})
        self.assertEqual((same.status_code, same.json()["code"]), (422, "auth.password_unchanged"))
        ok = self.client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": NEW})
        self.assertEqual(ok.status_code, 204)  # the failed attempts did not use the link up

    def test_a_new_request_replaces_the_older_link(self) -> None:
        first = self.request_token()
        with self.session_factory.begin() as db:
            db.scalar(select(PasswordResetToken)).created_at = datetime.now(UTC) - timedelta(minutes=5)  # past the one-a-minute limit
        second = self.request_token()
        self.assertNotEqual(first, second)
        refused = self.client.post("/api/v1/auth/password/reset", json={"token": first, "new_password": NEW})
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(self.client.post("/api/v1/auth/password/reset", json={"token": second, "new_password": NEW}).status_code, 204)

    def test_it_is_audited_without_the_token(self) -> None:
        token = self.request_token()
        self.client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": NEW})
        with self.session_factory() as db:
            events = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "auth.password_reset")))
            self.assertTrue(events)
            self.assertNotIn(token, str([e.details for e in events]))
            self.assertTrue(verify_password(NEW, db.get(User, self.ids["emp"]).password_hash))

    # --- the administrator's button -------------------------------------------------------------------

    def send_for(self, actor: str, user_id):
        self.assertEqual(self.login(actor).status_code, 200)
        return self.client.post(f"/api/v1/portal/seats/members/{user_id}/password-reset", headers=self.csrf())

    def test_an_administrator_can_mail_a_member_a_reset_link_but_never_sets_the_password(self) -> None:
        response = self.send_for("admin", self.ids["emp"])
        self.assertEqual((response.status_code, response.json()), (200, {"sent": True}))
        self.deliver()
        self.assertEqual([m["to_addr"] for m in self.transport.sent], ["emp@example.com"])  # to the member's own address, not the administrator's
        with self.session_factory() as db:
            action = db.scalar(select(AuditEvent).where(AuditEvent.action == "member.password_reset_sent"))
            self.assertEqual(action.target_user_id, self.ids["emp"])
            self.assertNotIn(self.token_from_mail(), str(action.details))
        self.assertEqual(self.login("emp", OLD).status_code, 200)  # the password is untouched until the member uses the link

    def test_it_is_limited_to_members_of_the_administrators_own_workspace_and_to_administrators(self) -> None:
        self.assertEqual(self.send_for("admin", self.ids["outsider"]).status_code, 404)
        self.assertEqual(self.send_for("emp", self.ids["admin"]).status_code, 403)
        self.deliver()
        self.assertEqual(self.transport.sent, [])

    def test_a_second_click_within_a_minute_says_so(self) -> None:
        self.assertEqual(self.send_for("admin", self.ids["emp"]).status_code, 200)
        again = self.client.post(f"/api/v1/portal/seats/members/{self.ids['emp']}/password-reset", headers=self.csrf())
        self.assertEqual((again.status_code, again.json()["code"]), (429, "auth.reset_too_soon"))


if __name__ == "__main__":
    unittest.main()
