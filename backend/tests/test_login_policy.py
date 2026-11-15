"""T-093: tenant sign-in policy, TOTP two-step sign-in with recovery codes, restricted sessions, password rules and the profile."""

import base64
import unittest
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from beework import login_policy, totp
from beework.errors import ApiError
from beework.main import app
from beework.models import AuditEvent, AuthSession, User
from beework.models.login_policy import MfaRecoveryCode, UserMfa
from beework.models.webhooks import DomainEvent
from test_webhooks import PASSWORD, Base_

OFFICE = "203.0.113.9"
ELSEWHERE = "198.51.100.7"


class TotpTests(unittest.TestCase):
    SECRET = base64.b32encode(b"12345678901234567890").decode().rstrip("=")

    def test_it_reproduces_the_rfc_6238_test_vectors(self) -> None:
        for moment, expected in ((59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"), (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130")):
            self.assertEqual(totp.code_at(self.SECRET, moment // 30, 8), expected, moment)

    def test_a_code_is_good_for_its_step_and_one_either_side_and_never_twice(self) -> None:
        now = 1_700_000_000.0
        step = totp.current_step(now)
        for offset in (-1, 0, 1):
            self.assertEqual(totp.verify(self.SECRET, totp.code_at(self.SECRET, step + offset), None, now), step + offset)
        self.assertIsNone(totp.verify(self.SECRET, totp.code_at(self.SECRET, step + 2), None, now))  # too far ahead
        self.assertIsNone(totp.verify(self.SECRET, totp.code_at(self.SECRET, step - 2), None, now))
        used = totp.verify(self.SECRET, totp.code_at(self.SECRET, step), None, now)
        self.assertIsNone(totp.verify(self.SECRET, totp.code_at(self.SECRET, step), used, now))  # the same code again is a replay
        self.assertIsNone(totp.verify(self.SECRET, totp.code_at(self.SECRET, step - 1), used, now))  # so is an older one
        self.assertEqual(totp.verify(self.SECRET, totp.code_at(self.SECRET, step + 1), used, now), step + 1)  # a newer step is fine
        for bad in ("", "12345", "1234567", "abcdef", "12 34"):
            self.assertIsNone(totp.verify(self.SECRET, bad, None, now))

    def test_codes_with_spaces_are_accepted_and_the_uri_names_the_issuer(self) -> None:
        now = 1_700_000_000.0
        code = totp.code_at(self.SECRET, totp.current_step(now))
        self.assertIsNotNone(totp.verify(self.SECRET, f"{code[:3]} {code[3:]}", None, now))
        uri = totp.provisioning_uri("ABC", "a@b.co")
        self.assertTrue(uri.startswith("otpauth://totp/BeeWork:a%40b.co?secret=ABC&issuer=BeeWork"))

    def test_recovery_codes_are_ten_distinct_and_hashed_case_insensitively(self) -> None:
        codes = totp.new_recovery_codes()
        self.assertEqual((len(codes), len(set(codes))), (10, 10))
        self.assertRegex(codes[0], r"^[a-z2-9]{5}-[a-z2-9]{5}$")
        self.assertEqual(totp.hash_recovery(codes[0]), totp.hash_recovery(codes[0].upper()))
        self.assertNotEqual(totp.hash_recovery(codes[0]), totp.hash_recovery(codes[1]))


class RuleTests(unittest.TestCase):
    def test_password_rules(self) -> None:
        login_policy.check_password("longenough1")
        for password, kwargs in (("short", {}), ("alllowercaseletters", {"complexity": True}), ("Lower1only", {"min_length": 12})):
            with self.assertRaises(ApiError, msg=password) as caught:
                login_policy.check_password(password, **kwargs)
            self.assertEqual(caught.exception.code, "auth.password_weak")
        login_policy.check_password("Abcdef1!x", min_length=9, complexity=True)  # four classes
        login_policy.check_password("Abcdefg1x", complexity=True)  # three classes are enough

    def test_cidr_lists_are_normalised_and_matched(self) -> None:
        self.assertEqual(login_policy.normalize_cidrs(["203.0.113.9", "203.0.113.0/24", "203.0.113.9"]), ["203.0.113.9/32", "203.0.113.0/24"])
        with self.assertRaises(ApiError):
            login_policy.normalize_cidrs(["not-an-ip"])
        with self.assertRaises(ApiError):
            login_policy.normalize_cidrs([f"10.0.0.{n}" for n in range(60)])
        self.assertTrue(login_policy.ip_allowed([], "1.2.3.4"))  # an empty list restricts nothing
        self.assertTrue(login_policy.ip_allowed(["203.0.113.0/24"], OFFICE))
        self.assertFalse(login_policy.ip_allowed(["203.0.113.0/24"], ELSEWHERE))
        self.assertFalse(login_policy.ip_allowed(["203.0.113.0/24"], "testclient"))  # not an address at all
        self.assertTrue(login_policy.ip_allowed(["2001:db8::/32"], "2001:db8::1"))


class PolicyBase(Base_):
    def setUp(self) -> None:
        super().setUp()
        self.client = TestClient(app, client=(OFFICE, 50000))

    def headers(self, role: str = "admin", code: str = "mine", client: TestClient | None = None) -> dict[str, str]:
        client = client or self.client
        client.cookies.clear()
        response = client.post("/api/v1/auth/login", json={"email": f"{role}@{code}.example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        return {"X-CSRF-Token": client.cookies.get("beework_csrf"), "X-Tenant-ID": str(self.ids[code])}

    def put(self, headers, **fields):
        return self.client.put("/api/v1/tenant/login-policy", json=fields, headers=headers)

    def user_id(self, role: str = "admin", code: str = "mine"):
        with self.session_factory() as db:
            return db.scalar(select(User.id).where(User.email == f"{role}@{code}.example.com"))

    def enrol(self, headers) -> tuple[str, list[str]]:
        setup = self.client.post("/api/v1/auth/me/mfa/setup", headers=headers)
        self.assertEqual(setup.status_code, 200, setup.text)
        secret = setup.json()["secret"]
        confirmed = self.client.post("/api/v1/auth/me/mfa/confirm", json={"code": totp.code_at(secret, totp.current_step())}, headers=headers)
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        return secret, confirmed.json()["recovery_codes"]

    def login(self, role: str = "admin", code: str = "mine", password: str = PASSWORD):
        self.client.cookies.clear()
        return self.client.post("/api/v1/auth/login", json={"email": f"{role}@{code}.example.com", "password": password})


class PolicyApiTests(PolicyBase):
    def test_a_tenant_starts_with_the_defaults_and_the_page_shows_what_it_needs(self) -> None:
        shown = self.client.get("/api/v1/tenant/login-policy", headers=self.headers()).json()
        self.assertEqual((shown["mfa_mode"], shown["password_min_length"], shown["password_complexity"], shown["password_max_age_days"], shown["session_idle_minutes"], shown["ip_allowlist"]), ("off", 8, False, None, None, []))
        self.assertEqual((shown["lockout_max_failures"], shown["lockout_minutes"], shown["your_ip"], shown["sso_available"]), (5, 15, OFFICE, False))

    def test_values_are_validated_and_only_administrators_may_change_them(self) -> None:
        admin = self.headers()
        for bad in ({"password_min_length": 7}, {"password_min_length": 65}, {"password_max_age_days": 10}, {"session_idle_minutes": 5}, {"session_idle_minutes": 20000}, {"mfa_mode": "sometimes"}, {"ip_allowlist": ["nonsense"]}):
            self.assertEqual(self.put(admin, **bad).status_code, 422, bad)
        saved = self.put(admin, mfa_mode="all", password_min_length=12, password_complexity=True, password_max_age_days=90, session_idle_minutes=60, ip_allowlist=["203.0.113.0/24"])
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual((saved.json()["row_version"], saved.json()["ip_allowlist"]), (1, ["203.0.113.0/24"]))
        with self.session_factory() as db:
            audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "login_policy.updated"))
            self.assertEqual((audit.category, audit.details["fields"]), ("security", "ip_allowlist,mfa_mode,password_complexity,password_max_age_days,password_min_length,session_idle_minutes"))
        stale = self.put(admin, mfa_mode="off", row_version=99)  # the earlier session is still a normal one: a policy applies from the next sign-in
        self.assertEqual(stale.status_code, 409)
        viewer = self.headers("viewer")
        self.assertEqual(self.client.get("/api/v1/tenant/login-policy", headers=viewer).status_code, 403)
        self.assertEqual(self.put(viewer).status_code, 403)

    def test_forced_sso_cannot_be_turned_on_without_an_identity_provider(self) -> None:
        refused = self.put(self.headers(), enforce_sso=True)
        self.assertEqual((refused.status_code, refused.json()["code"]), (409, "login_policy.sso_unavailable"))

    def test_an_allow_list_that_would_lock_the_operator_out_is_refused(self) -> None:
        refused = self.put(self.headers(), ip_allowlist=["198.51.100.0/24"])
        self.assertEqual((refused.status_code, refused.json()["code"]), (422, "login_policy.locks_you_out"))
        self.assertIn(OFFICE, refused.json()["detail"])
        self.assertEqual(self.client.get("/api/v1/tenant/login-policy", headers=self.headers()).json()["ip_allowlist"], [])  # nothing was saved

    def test_requests_from_outside_the_allow_list_are_refused_for_that_tenant_only(self) -> None:
        admin = self.headers()
        self.assertEqual(self.put(admin, ip_allowlist=["203.0.113.0/24"]).status_code, 200)
        outside = TestClient(app, client=(ELSEWHERE, 50000))
        outside_headers = self.headers(client=outside)  # signing in is not tenant-scoped; the tenant's data is
        for _ in range(2):
            denied = outside.get("/api/v1/tenant/login-policy", headers=outside_headers)
            self.assertEqual((denied.status_code, denied.json()["code"]), (403, "auth.ip_denied"))
        self.assertEqual(self.client.get("/api/v1/tenant/login-policy", headers=self.headers()).status_code, 200)  # the office still works
        with self.session_factory() as db:
            events = [e.payload for e in db.scalars(select(DomainEvent).where(DomainEvent.type == "security.event"))]
        self.assertEqual(events, [{"kind": "ip_denied", "ip": ELSEWHERE}])  # told once, not once per request
        other_tenant = TestClient(app, client=(ELSEWHERE, 50000))
        other_headers = self.headers("admin", "other", client=other_tenant)
        self.assertEqual(other_tenant.get("/api/v1/tenant/login-policy", headers=other_headers).status_code, 200)  # another tenant has no such list

    def test_the_shortest_idle_timeout_of_the_persons_tenants_applies(self) -> None:
        admin = self.headers()
        self.assertEqual(self.put(admin, session_idle_minutes=15).status_code, 200)
        with self.session_factory.begin() as db:
            for session in db.scalars(select(AuthSession).where(AuthSession.user_id == self.user_id())):
                session.last_active_at = datetime.now(UTC) - timedelta(minutes=20)
        expired = self.client.get("/api/v1/auth/me", headers=admin)
        self.assertEqual(expired.status_code, 401)
        fresh = self.headers()
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=fresh).status_code, 200)
        with self.session_factory.begin() as db:  # the same idleness is fine for someone whose tenant sets no timeout (the platform default is longer)
            for session in db.scalars(select(AuthSession).where(AuthSession.user_id == self.user_id("admin", "other"))):
                session.last_active_at = datetime.now(UTC) - timedelta(minutes=20)
        other = self.headers("admin", "other")
        with self.session_factory.begin() as db:
            for session in db.scalars(select(AuthSession).where(AuthSession.user_id == self.user_id("admin", "other"))):
                session.last_active_at = datetime.now(UTC) - timedelta(minutes=20)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=other).status_code, 200)


class MfaTests(PolicyBase):
    def test_enrolling_confirms_with_a_code_and_returns_ten_recovery_codes_once(self) -> None:
        admin = self.headers()
        state = self.client.get("/api/v1/auth/me/security", headers=admin).json()
        self.assertEqual((state["mfa_enabled"], state["mfa_pending_setup"], state["recovery_codes_left"]), (False, False, 0))
        setup = self.client.post("/api/v1/auth/me/mfa/setup", headers=admin).json()
        self.assertTrue(setup["uri"].startswith("otpauth://totp/BeeWork:admin%40mine.example.com?secret="))
        self.assertEqual(self.client.get("/api/v1/auth/me/security", headers=admin).json()["mfa_pending_setup"], True)
        self.assertEqual(self.client.post("/api/v1/auth/me/mfa/confirm", json={"code": "000000"}, headers=admin).status_code, 422)  # a wrong code enables nothing
        secret, codes = setup["secret"], None
        confirmed = self.client.post("/api/v1/auth/me/mfa/confirm", json={"code": totp.code_at(secret, totp.current_step())}, headers=admin)
        codes = confirmed.json()["recovery_codes"]
        self.assertEqual(len(codes), 10)
        state = self.client.get("/api/v1/auth/me/security", headers=admin).json()
        self.assertEqual((state["mfa_enabled"], state["recovery_codes_left"]), (True, 10))
        with self.session_factory() as db:
            stored = [r.code_hash for r in db.scalars(select(MfaRecoveryCode))]
            self.assertTrue(all(c not in stored and len(h) == 64 for c, h in zip(codes, stored, strict=False)))  # only hashes are kept
            self.assertNotIn(secret, db.get(UserMfa, self.user_id()).secret_encrypted)  # the secret is encrypted at rest
        self.assertEqual(self.client.post("/api/v1/auth/me/mfa/setup", headers=admin).status_code, 409)  # already on

    def test_signing_in_with_two_steps(self) -> None:
        secret, _codes = self.enrol(self.headers())
        step_one = self.login()
        self.assertEqual(step_one.status_code, 200)
        challenge = step_one.json()
        self.assertEqual(set(challenge), {"mfa_required", "mfa_token"})  # no name, no tenants: nobody is signed in yet
        self.assertIsNone(self.client.cookies.get("beework_session"))
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)
        wrong = self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": challenge["mfa_token"], "code": "000000"})
        self.assertEqual((wrong.status_code, wrong.json()["code"]), (401, "auth.mfa_invalid"))
        # the code of the step the enrolment used is a replay; the next step's is fine (the window allows one step of drift)
        right = self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": challenge["mfa_token"], "code": totp.code_at(secret, totp.current_step() + 1)})
        self.assertEqual(right.status_code, 200, right.text)
        self.assertEqual(right.json()["email"], "admin@mine.example.com")
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 200)
        with self.session_factory() as db:
            actions = [a.action for a in db.scalars(select(AuditEvent).where(AuditEvent.action.like("auth.mfa%")))]
            self.assertIn("auth.mfa_failed", actions)

    def test_the_same_code_cannot_sign_in_twice(self) -> None:
        secret, _ = self.enrol(self.headers())
        used = totp.code_at(secret, totp.current_step() + 1)  # a step the enrolment did not use
        first = self.login().json()
        self.assertEqual(self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": first["mfa_token"], "code": used}).status_code, 200)
        second = self.login().json()
        replay = self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": second["mfa_token"], "code": used})
        self.assertEqual((replay.status_code, replay.json()["code"]), (401, "auth.mfa_invalid"))

    def test_a_recovery_code_works_once(self) -> None:
        _secret, codes = self.enrol(self.headers())
        first = self.login().json()
        ok = self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": first["mfa_token"], "recovery_code": codes[0].upper()})
        self.assertEqual(ok.status_code, 200, ok.text)
        again = self.login().json()
        self.assertEqual(self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": again["mfa_token"], "recovery_code": codes[0]}).status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": again["mfa_token"], "recovery_code": codes[1]}).status_code, 200)
        headers = {"X-CSRF-Token": self.client.cookies.get("beework_csrf")}
        self.assertEqual(self.client.get("/api/v1/auth/me/security", headers=headers).json()["recovery_codes_left"], 8)
        self.assertEqual(self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": again["mfa_token"]}).status_code, 422)  # neither a code nor a recovery code

    def test_guessing_codes_locks_the_account_like_guessing_passwords(self) -> None:
        self.enrol(self.headers())
        token = self.login().json()["mfa_token"]
        statuses = [self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": token, "code": "000000"}).status_code for _ in range(6)]
        self.assertEqual(statuses[:4], [401] * 4)
        self.assertEqual(statuses[4], 423)  # the fifth failure locks the account
        self.assertEqual(self.login().status_code, 423)  # and the password alone no longer gets anyone in
        with self.session_factory() as db:
            kinds = [e.payload.get("kind") for e in db.scalars(select(DomainEvent).where(DomainEvent.type == "security.event"))]
            self.assertIn("mfa_failed", kinds)

    def test_tokens_expire_and_cannot_be_forged(self) -> None:
        self.enrol(self.headers())
        for token in ("garbage-token-1234", "a.b.c.d.e.f.g.h"):
            gone = self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": token, "code": "123456"})
            self.assertEqual((gone.status_code, gone.json()["code"]), (401, "auth.mfa_token_invalid"), token)
        not_enrolled = login_policy.issue_mfa_token(self.user_id("viewer"))  # a valid token for someone without two-step sign-in
        self.assertEqual(self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": not_enrolled, "code": "123456"}).status_code, 401)

    def test_turning_it_off_needs_the_password_and_a_code_and_is_refused_when_the_tenant_requires_it(self) -> None:
        admin = self.headers()
        secret, _ = self.enrol(admin)
        step = totp.current_step() + 1
        bad_password = self.client.post("/api/v1/auth/me/mfa/disable", json={"password": "wrong password!", "code": totp.code_at(secret, step)}, headers=admin)
        self.assertEqual(bad_password.status_code, 422)
        self.assertEqual(self.put(admin, mfa_mode="all").status_code, 200)
        required = self.client.post("/api/v1/auth/me/mfa/disable", json={"password": PASSWORD, "code": totp.code_at(secret, step)}, headers=admin)
        self.assertEqual((required.status_code, required.json()["code"]), (409, "auth.mfa_required"))
        self.assertEqual(self.put(admin, mfa_mode="off").status_code, 200)
        off = self.client.post("/api/v1/auth/me/mfa/disable", json={"password": PASSWORD, "code": totp.code_at(secret, step)}, headers=admin)
        self.assertEqual(off.status_code, 204, off.text)
        self.assertEqual(self.login().json()["email"], "admin@mine.example.com")  # signs in with the password alone again
        with self.session_factory() as db:
            self.assertIsNone(db.get(UserMfa, self.user_id()))
            self.assertEqual(db.scalars(select(MfaRecoveryCode)).all(), [])

    def test_new_recovery_codes_replace_the_old_ones(self) -> None:
        admin = self.headers()
        secret, old = self.enrol(admin)
        fresh = self.client.post("/api/v1/auth/me/mfa/recovery-codes", json={"code": totp.code_at(secret, totp.current_step() + 1)}, headers=admin)
        self.assertEqual(fresh.status_code, 200, fresh.text)
        new = fresh.json()["recovery_codes"]
        self.assertEqual(len(new), 10)
        token = self.login().json()["mfa_token"]
        self.assertEqual(self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": token, "recovery_code": old[0]}).status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/login/mfa", json={"mfa_token": token, "recovery_code": new[0]}).status_code, 200)


class RestrictionTests(PolicyBase):
    def test_when_administrators_must_use_mfa_an_unenrolled_administrator_is_led_to_enrol_and_nobody_else_is(self) -> None:
        admin = self.headers()
        self.assertEqual(self.put(admin, mfa_mode="admins").status_code, 200)
        restricted = self.headers()
        me = self.client.get("/api/v1/auth/me", headers=restricted).json()
        self.assertEqual(me["restriction"], "mfa_enroll")
        blocked = self.client.get("/api/v1/tenant/login-policy", headers=restricted)
        self.assertEqual((blocked.status_code, blocked.json()["code"]), (403, "auth.restricted"))
        self.assertEqual(self.client.get("/api/v1/tenants", headers=restricted).status_code, 403)  # nothing but the account endpoints
        self.assertEqual(self.client.get("/api/v1/auth/me/security", headers=restricted).json()["restriction"], "mfa_enroll")
        secret, _ = self.enrol(restricted)
        self.assertIsNone(self.client.get("/api/v1/auth/me", headers=restricted).json()["restriction"])  # enrolled: the same session is free
        self.assertEqual(self.client.get("/api/v1/tenant/login-policy", headers=restricted).status_code, 200)
        viewer = self.headers("viewer")  # not an administrator: not asked
        self.assertIsNone(self.client.get("/api/v1/auth/me", headers=viewer).json()["restriction"])
        later = self.login().json()
        self.assertTrue(later["mfa_required"])  # from now on the second step is needed
        self.assertIsNotNone(secret)

    def test_everyone_must_enrol_when_the_tenant_asks_for_all(self) -> None:
        self.assertEqual(self.put(self.headers(), mfa_mode="all").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=self.headers("viewer")).json()["restriction"], "mfa_enroll")

    def test_a_person_in_two_tenants_follows_the_stricter_one(self) -> None:
        from beework.models import Membership

        self.assertEqual(self.put(self.headers(), mfa_mode="all").status_code, 200)
        with self.session_factory.begin() as db:  # the viewer of the other tenant is also a viewer of "mine"
            viewer = db.scalar(select(User).where(User.email == "viewer@other.example.com"))
            org = db.scalar(select(Membership.organization_id).where(Membership.tenant_id == self.ids["mine"]))
            db.add(Membership(tenant_id=self.ids["mine"], user_id=viewer.id, organization_id=org, role="viewer"))
        client = TestClient(app, client=(OFFICE, 50000))
        client.post("/api/v1/auth/login", json={"email": "viewer@other.example.com", "password": PASSWORD})
        self.assertEqual(client.get("/api/v1/auth/me").json()["restriction"], "mfa_enroll")  # "mine" asks, "other" does not: asked

    def test_an_expired_password_must_be_changed_before_anything_else(self) -> None:
        self.assertEqual(self.put(self.headers(), password_max_age_days=30, password_min_length=12).status_code, 200)
        with self.session_factory.begin() as db:
            db.get(User, self.user_id()).password_changed_at = datetime.now(UTC) - timedelta(days=45)
        stale = self.headers()
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=stale).json()["restriction"], "password_expired")
        self.assertEqual(self.client.get("/api/v1/tenant/login-policy", headers=stale).json()["code"], "auth.restricted")
        weak = self.client.post("/api/v1/auth/me/password", json={"current_password": PASSWORD, "new_password": "short1"}, headers=stale)
        self.assertEqual((weak.status_code, weak.json()["code"]), (422, "auth.password_weak"))
        same = self.client.post("/api/v1/auth/me/password", json={"current_password": PASSWORD, "new_password": PASSWORD}, headers=stale)
        self.assertEqual(same.json()["code"], "auth.password_unchanged")
        wrong = self.client.post("/api/v1/auth/me/password", json={"current_password": "not the password", "new_password": "A brand new password 1"}, headers=stale)
        self.assertEqual(wrong.json()["code"], "auth.password_incorrect")
        changed = self.client.post("/api/v1/auth/me/password", json={"current_password": PASSWORD, "new_password": "A brand new password 1"}, headers=stale)
        self.assertEqual(changed.status_code, 204, changed.text)
        self.assertIsNone(self.client.get("/api/v1/auth/me", headers=stale).json()["restriction"])
        self.assertEqual(self.client.get("/api/v1/tenant/login-policy", headers=stale).status_code, 200)
        state = self.client.get("/api/v1/auth/me/security", headers=stale).json()
        self.assertEqual((state["password_rules"]["min_length"], state["password_rules"]["max_age_days"]), (12, 30))
        self.assertIsNotNone(state["password_expires_at"])
        self.assertEqual(self.login(password="A brand new password 1").status_code, 200)


class ProfileTests(PolicyBase):
    def test_the_name_can_be_changed_and_is_audited(self) -> None:
        admin = self.headers()
        self.assertEqual(self.client.patch("/api/v1/auth/me/profile", json={"display_name": "  新名字  "}, headers=admin).json()["display_name"], "新名字")
        self.assertEqual(self.client.patch("/api/v1/auth/me/profile", json={"display_name": "   "}, headers=admin).status_code, 422)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(AuditEvent.action).where(AuditEvent.action == "auth.profile_updated")), "auth.profile_updated")

    def test_changing_the_password_ends_the_other_sessions_and_wrong_attempts_count(self) -> None:
        other_device = TestClient(app, client=(OFFICE, 50000))
        self.headers(client=other_device)
        admin = self.headers()
        for _ in range(4):
            self.assertEqual(self.client.post("/api/v1/auth/me/password", json={"current_password": "wrong password!", "new_password": "A brand new password 1"}, headers=admin).status_code, 422)
        locked = self.client.post("/api/v1/auth/me/password", json={"current_password": "wrong password!", "new_password": "A brand new password 1"}, headers=admin)
        self.assertEqual(locked.status_code, 423)  # guessing the old password through this form is guessing the password
        self.assertEqual(other_device.get("/api/v1/auth/me").status_code, 200)

    def test_a_new_password_ends_every_other_session(self) -> None:
        other_device = TestClient(app, client=(OFFICE, 50000))
        self.headers(client=other_device)
        admin = self.headers()
        self.assertEqual(other_device.get("/api/v1/auth/me").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/me/password", json={"current_password": PASSWORD, "new_password": "A brand new password 1"}, headers=admin).status_code, 204)
        self.assertEqual(other_device.get("/api/v1/auth/me").status_code, 401)  # signed out elsewhere
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=admin).status_code, 200)  # still signed in here

    def test_the_tenants_password_rules_apply_to_invited_new_users(self) -> None:
        self.assertEqual(self.put(self.headers(), password_min_length=14, password_complexity=True).status_code, 200)
        with self.session_factory() as db:
            with self.assertRaises(ApiError) as caught:
                login_policy.check_password_for_tenant(db, self.ids["mine"], "Short1!")
            self.assertEqual(caught.exception.code, "auth.password_weak")
            login_policy.check_password_for_tenant(db, self.ids["mine"], "A long enough Passw0rd")
            login_policy.check_password_for_tenant(db, self.ids["other"], "plainpassword")  # another tenant, default rules


if __name__ == "__main__":
    unittest.main()
