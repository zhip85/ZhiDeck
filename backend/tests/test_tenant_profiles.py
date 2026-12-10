"""T-100: persisted identity, ownership transfer, protected primary membership and verified invitations."""
import hashlib
import importlib.util
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

import test_tenant_provisioning
from zhideck.model_secrets import decrypt_secret
from zhideck.models import (
    AuditEvent,
    Base,
    MemberInvitation,
    Membership,
    Organization,
    Tenant,
    User,
)
from zhideck.models.jobs import Job
from zhideck.models.tenant_profile import TenantProfile
from zhideck.security import hash_password
from zhideck.tenant_provisioning import provision_tenant


class TenantProfileTests(unittest.TestCase):
    setUpClass = classmethod(test_tenant_provisioning.ProvisioningTests.setUpClass.__func__)
    tearDownClass = classmethod(test_tenant_provisioning.ProvisioningTests.tearDownClass.__func__)
    setUp = test_tenant_provisioning.ProvisioningTests.setUp
    login = test_tenant_provisioning.ProvisioningTests.login
    csrf_headers = test_tenant_provisioning.ProvisioningTests.csrf_headers
    request = test_tenant_provisioning.ProvisioningTests.request

    def test_primary_billing_sync_keeps_pending_transfer_separate(self):
        profile = self.ready(billing_same_primary=True)
        invited = self.client.post(self.base + "/primary-admin/invitation", json={"row_version": profile["row_version"], "name": "Future owner", "email": "future-owner@example.com"}, headers=self.csrf_headers())
        self.assertEqual(invited.status_code, 200, invited.text)
        synced = self.client.put(self.base + "/billing-contact", json={"row_version": invited.json()["row_version"], "same_primary": True}, headers=self.csrf_headers())
        self.assertEqual(synced.status_code, 200, synced.text)
        row = self.client.get(self.base + "/contacts").json()[0]
        with self.session_factory() as db:
            from zhideck.models.tenant_contacts import TenantContact

            contact = db.get(TenantContact, UUID(row["id"]))
            self.assertEqual(str(contact.user_id), profile["primary_user_id"])
            self.assertIsNone(contact.invitation_id)
            invitation = db.get(MemberInvitation, UUID(invited.json()["primary_invitation_id"]))
            token_hash = invitation.token_hash
            jobs_before = len(list(db.scalars(select(Job).where(Job.kind == "mail.send"))))
        resent = self.client.post(self.base + "/contacts/" + row["id"] + "/resend", json={"row_version": row["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(resent.status_code, 409, resent.text)
        with self.session_factory() as db:
            self.assertEqual(db.get(MemberInvitation, UUID(invited.json()["primary_invitation_id"])).token_hash, token_hash)
            self.assertEqual(len(list(db.scalars(select(Job).where(Job.kind == "mail.send")))), jobs_before)
        token = self.invitation_token(invited.json()["primary_invitation_id"])
        accepted = self.client.post("/api/v1/members/invitations/accept", json={"token": token, "display_name": "Future owner", "password": "future owner safe password"})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.login(email="platform@example.com", password="platform admin safe password")
        contacts = self.client.get(self.base + "/contacts").json()
        self.assertEqual([(contact["email"], contact["status"]) for contact in contacts], [("future-owner@example.com", "active")])

    def test_mismatched_contact_invitation_cannot_rotate_or_send_token(self):
        profile = self.ready(billing_same_primary=True)
        invited = self.client.post(self.base + "/primary-admin/invitation", json={"row_version": profile["row_version"], "name": "Future owner", "email": "mismatch-owner@example.com"}, headers=self.csrf_headers())
        self.assertEqual(invited.status_code, 200, invited.text)
        row = self.client.get(self.base + "/contacts").json()[0]
        with self.session_factory.begin() as db:
            from zhideck.models.tenant_contacts import TenantContact

            # Simulate a mixed binding persisted by the previous implementation.
            contact = db.get(TenantContact, UUID(row["id"]))
            contact.invitation_id = UUID(invited.json()["primary_invitation_id"])
            invitation = db.get(MemberInvitation, contact.invitation_id)
            before = (invitation.token_hash, invitation.expires_at, contact.row_version)
            jobs_before = len(list(db.scalars(select(Job).where(Job.kind == "mail.send"))))
        resent = self.client.post(self.base + "/contacts/" + row["id"] + "/resend", json={"row_version": row["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(resent.status_code, 409, resent.text)
        self.assertEqual(resent.json()["code"], "contact.invitation_mismatch")
        with self.session_factory() as db:
            invitation = db.get(MemberInvitation, UUID(invited.json()["primary_invitation_id"]))
            contact = db.get(TenantContact, UUID(row["id"]))
            self.assertEqual((invitation.token_hash, invitation.expires_at, contact.row_version), before)
            self.assertEqual(len(list(db.scalars(select(Job).where(Job.kind == "mail.send")))), jobs_before)

    def test_identifier_availability_rejects_reserved_and_existing_and_is_platform_only(self):
        self.ready()
        path = "/api/v1/platform/tenant-identifiers"
        result = self.client.get(path, params={"slug": "admin", "code": "CUSTOMER-001"}).json()
        self.assertFalse(result["slug_available"])
        self.assertFalse(result["code_available"])
        available = self.client.get(path, params={"slug": "available-customer", "code": "AVAILABLE-001"}).json()
        self.assertTrue(available["slug_available"])
        self.assertTrue(available["code_available"])
        self.login()
        self.assertEqual(self.client.get(path).status_code, 403)

    def test_combined_edit_is_atomic_and_checks_profile_version_and_permissions(self):
        profile = self.ready()
        body = {"name": "Edited customer", "profile": {"row_version": profile["row_version"], "country": "China"}}
        self.assertEqual(self.client.patch(self.base, json=body).status_code, 403)
        saved = self.client.patch(self.base, json=body, headers=self.csrf_headers())
        self.assertEqual(saved.status_code, 200, saved.text)
        stale = self.client.patch(self.base, json={**body, "name": "Must roll back"}, headers=self.csrf_headers())
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(self.client.get(self.base).json()["name"], "Edited customer")
        self.assertEqual(self.client.get(self.base + "/profile").json()["country"], "China")
        self.assertEqual(self.client.patch(f"/api/v1/platform/tenants/{uuid4()}", json=body, headers=self.csrf_headers()).status_code, 404)
        self.login()
        self.assertEqual(self.client.patch(self.base, json=body, headers=self.csrf_headers()).status_code, 403)

    def test_trial_start_and_primary_phone_are_persisted(self):
        profile = self.ready(provisioning="trial", trial_start="2026-12-01", trial_days=30, admin_phone="+65 12345678")
        self.assertEqual(profile["admin_phone"], "+65 12345678")
        self.assertEqual(self.client.get(self.base).json()["trial_ends_at"][:10], "2026-12-31")
        expiry = (datetime.now(UTC) + timedelta(days=60)).replace(hour=23, minute=59, second=59, microsecond=0)
        expected = (expiry + timedelta(days=14)).date().isoformat()
        changed = self.client.post(self.base + "/subscription", json={"plan_code": "standard", "renews_at": expiry.isoformat()}, headers=self.csrf_headers())
        self.assertEqual(changed.status_code, 200, changed.text)
        extended = self.client.post(self.base + "/lifecycle", json={"action": "extend_trial", "reason": "Contract trial extension"}, headers=self.csrf_headers())
        self.assertEqual(extended.status_code, 200, extended.text)
        self.assertEqual(self.client.get(self.base + "/subscription").json()["renews_at"][:10], expected)
        with self.session_factory() as db:
            from zhideck.models.plans import TenantSubscription

            subscription = db.scalar(select(TenantSubscription).where(TenantSubscription.tenant_id == self.target_id, TenantSubscription.is_current.is_(True)))
            self.assertEqual(subscription.renews_at.date().isoformat(), expected)
            self.assertIsNone(db.get(TenantProfile, self.target_id).contract_end)

    def test_billing_sync_is_atomic_versioned_and_preserves_primary_invitation(self):
        profile = self.ready(send_admin_invitation=True, admin_password=None, billing_same_primary=True)
        body = {"row_version": profile["row_version"], "same_primary": True}
        path = self.base + "/billing-contact"
        self.assertEqual(self.client.put(path, json=body).status_code, 403)
        result = self.client.put(path, json=body, headers=self.csrf_headers())
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.put(path, json=body, headers=self.csrf_headers()).status_code, 409)
        row = self.client.get(self.base + "/contacts").json()[0]
        resent = self.client.post(self.base + "/contacts/" + row["id"] + "/resend", json={"row_version": row["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(resent.status_code, 200, resent.text)
        row = self.client.get(self.base + "/contacts").json()[0]
        removed = self.client.request("DELETE", self.base + "/contacts/" + row["id"], json={"row_version": row["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(removed.status_code, 200, removed.text)
        with self.session_factory() as db:
            self.assertEqual(db.get(MemberInvitation, UUID(profile["primary_invitation_id"])).status, "pending")
        self.assertEqual(self.client.put(f"/api/v1/platform/tenants/{uuid4()}/billing-contact", json=body, headers=self.csrf_headers()).status_code, 404)
        self.login()
        self.assertEqual(self.client.put(path, json=body, headers=self.csrf_headers()).status_code, 403)

    def test_primary_billing_duty_follows_transfer_and_pending_invitation_replacement(self):
        self.ready(send_admin_invitation=True, admin_password=None, billing_same_primary=True, admin_phone="+65 12345678")
        duplicate = self.client.post(self.base + "/contacts", json={"name": "Finance", "email": "replacement-owner@example.com", "duty": "billing"}, headers=self.csrf_headers())
        self.assertEqual(duplicate.status_code, 201, duplicate.text)
        profile = self.client.get(self.base + "/profile").json()
        replaced = self.client.post(self.base + "/primary-admin/invitation", json={"row_version": profile["row_version"], "name": "Replacement", "email": "replacement-owner@example.com"}, headers=self.csrf_headers())
        self.assertEqual(replaced.status_code, 200, replaced.text)
        self.assertEqual(replaced.json()["admin_phone"], "")
        contacts = self.client.get(self.base + "/contacts").json()
        self.assertEqual([(row["email"], row["status"]) for row in contacts], [("replacement-owner@example.com", "pending")])
        token = self.invitation_token(replaced.json()["primary_invitation_id"])
        accepted = self.client.post("/api/v1/members/invitations/accept", json={"token": token, "display_name": "Replacement", "password": "replacement owner password"})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.login(email="platform@example.com", password="platform admin safe password")
        profile = self.client.get(self.base + "/profile").json()
        second = self.add_admin()
        transferred = self.client.post(self.base + "/primary-admin/transfer", json={"row_version": profile["row_version"], "user_id": second}, headers=self.csrf_headers())
        self.assertEqual(transferred.status_code, 200, transferred.text)
        contacts = self.client.get(self.base + "/contacts").json()
        self.assertEqual([(row["email"], row["status"]) for row in contacts], [("second-owner@example.com", "active")])

    def test_isolation_request_is_recorded_without_changing_actual_isolation(self):
        rejected = self.request(requested_isolation="dedicated", plan="standard")
        self.assertEqual(rejected.status_code, 422, rejected.text)
        profile = self.ready(requested_isolation="dedicated", plan="enterprise")
        self.assertEqual(profile["isolation"], "shared")
        with self.session_factory() as db:
            event = db.scalar(select(AuditEvent).where(AuditEvent.tenant_id == self.target_id, AuditEvent.action == "tenant.migration_requested"))
            self.assertEqual(event.details["requested_isolation"], "dedicated")

    def test_formal_contract_months_clamp_leap_day(self):
        profile = self.ready(contract_start="2024-02-29", contract_months=12)
        self.assertEqual(profile["contract_end"], "2025-02-28")

    def test_provisioning_creates_distinct_billing_contact_once(self):
        self.ready(billing_same_primary=False, billing_name="Finance", billing_email="provision-finance@example.com")
        rows = self.client.get(self.base + "/contacts")
        self.assertEqual(rows.status_code, 200, rows.text)
        self.assertEqual([(row["email"], row["duty"], row["status"]) for row in rows.json()], [("provision-finance@example.com", "billing", "pending")])
        with self.session_factory() as db:
            invitation = db.scalar(select(MemberInvitation).where(MemberInvitation.tenant_id == self.target_id, MemberInvitation.email == "provision-finance@example.com"))
            self.assertEqual(invitation.role, "billing_admin")

    def test_provisioning_links_primary_billing_contact_without_extra_seat(self):
        profile = self.ready(billing_same_primary=True, seat_limit=1)
        rows = self.client.get(self.base + "/contacts").json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "active")
        self.assertEqual(rows[0]["email"], "new-owner@example.com")
        self.assertIsNotNone(profile["primary_user_id"])

    def test_overview_expiry_risk_and_operation_history_are_scoped(self):
        from datetime import date

        from zhideck.models.portal_seats import PortalSeatAssignment

        self.ready()
        with self.session_factory.begin() as db:
            db.add(PortalSeatAssignment(tenant_id=self.target_id, user_id=UUID(self.owner_id), status="assigned", source="manual"))
        for days, risk in ((31, "low"), (30, "medium"), (7, "high"), (-1, "high")):
            with self.session_factory.begin() as db:
                db.get(TenantProfile, self.target_id).contract_end = date.today() + timedelta(days=days)
            response = self.client.get(self.base + "/overview")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["health"]["renewal_risk"], risk)
            self.assertEqual(response.json()["health"]["portal_assigned"], 1)
            self.assertIsNone(response.json()["health"]["error_rate_7d"])
        history = self.client.get(self.base + "/operation-history?limit=1")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertLessEqual(len(history.json()["items"]), 1)
        self.assertEqual(self.client.get(f"/api/v1/platform/tenants/{uuid4()}/overview").status_code, 404)
        self.login()
        self.assertEqual(self.client.get(self.base + "/overview").status_code, 403)
        self.assertEqual(self.client.get(self.base + "/operation-history").status_code, 403)

    def test_contact_resend_remove_permissions_versions_and_scope(self):
        self.ready()
        base = self.base + "/contacts"
        created = self.client.post(base, json={"name": "Security", "email": "security-new@example.com", "duty": "security"}, headers=self.csrf_headers())
        self.assertEqual(created.status_code, 201, created.text)
        contact_id = created.json()["id"]
        url = base + "/" + contact_id
        self.assertEqual(self.client.post(url + "/resend", json={"row_version": 1}).status_code, 403)
        self.assertEqual(self.client.post(url + "/resend", json={"row_version": 1}, headers=self.csrf_headers()).status_code, 200)
        self.assertEqual(self.client.request("DELETE", url, json={"row_version": 1}, headers=self.csrf_headers()).status_code, 409)
        foreign = f"/api/v1/platform/tenants/{self.tenant_id}/contacts/{contact_id}"
        self.assertEqual(self.client.post(foreign + "/resend", json={"row_version": 2}, headers=self.csrf_headers()).status_code, 404)
        self.assertEqual(self.client.request("DELETE", foreign, json={"row_version": 2}, headers=self.csrf_headers()).status_code, 404)
        self.assertEqual(self.client.request("DELETE", url, json={"row_version": 2}).status_code, 403)
        self.assertEqual(self.client.request("DELETE", url, json={"row_version": 2}, headers=self.csrf_headers()).status_code, 200)
        self.assertEqual(self.client.get(base).json(), [])
        self.login()
        self.assertEqual(self.client.post(base, json={"name": "No", "email": "no@example.com", "duty": "billing"}, headers=self.csrf_headers()).status_code, 403)
        self.assertEqual(self.client.post(url + "/resend", json={"row_version": 2}, headers=self.csrf_headers()).status_code, 403)
        self.assertEqual(self.client.request("DELETE", url, json={"row_version": 2}, headers=self.csrf_headers()).status_code, 403)

    def test_contact_invitation_creates_billing_membership(self):
        self.ready()
        url = self.base + "/contacts"
        payload = {"name": "Finance", "email": "finance@example.com", "duty": "billing"}
        self.assertEqual(self.client.post(url, json=payload).status_code, 403)
        created = self.client.post(url, json=payload, headers=self.csrf_headers())
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.client.post(url, json=payload, headers=self.csrf_headers()).status_code, 409)
        listed = self.client.get(url)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()[0]["status"], "pending")
        with self.session_factory() as db:
            invitation = db.scalar(select(MemberInvitation).where(MemberInvitation.tenant_id == self.target_id, MemberInvitation.email == "finance@example.com"))
            invitation_id = str(invitation.id)
        token = self.invitation_token(invitation_id)
        accepted = self.client.post("/api/v1/members/invitations/accept", json={"token": token, "display_name": "Finance", "password": "finance contact password"})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        with self.session_factory() as db:
            member = db.scalar(select(Membership).join(User, User.id == Membership.user_id).where(Membership.tenant_id == self.target_id, User.email == "finance@example.com"))
            self.assertEqual(member.role, "billing_admin")
            finance_id = member.user_id
        self.assertEqual(self.client.get(url).status_code, 403)
        with self.session_factory.begin() as db:
            root = db.scalar(select(Organization).where(Organization.tenant_id == UUID(str(self.tenant_id)), Organization.parent_id.is_(None)))
            db.add(Membership(tenant_id=root.tenant_id, user_id=finance_id, organization_id=root.id, role="viewer"))
        self.login(email="platform@example.com", password="platform admin safe password")
        row = self.client.get(url).json()[0]
        removed = self.client.request("DELETE", url + "/" + row["id"], json={"row_version": row["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(removed.status_code, 200, removed.text)
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(Membership.id).where(Membership.tenant_id == self.target_id, Membership.user_id == finance_id)))
            self.assertIsNotNone(db.scalar(select(Membership.id).where(Membership.tenant_id == UUID(str(self.tenant_id)), Membership.user_id == finance_id)))
            self.assertIsNotNone(db.get(User, finance_id))

    def test_security_contact_is_resolved_as_approver(self):
        from zhideck.approvals import resolve_approvers

        self.ready()
        second = self.add_admin()
        result = self.client.post(self.base + "/contacts", json={"name": "Security", "email": "second-owner@example.com", "duty": "security"}, headers=self.csrf_headers())
        self.assertEqual(result.status_code, 201, result.text)
        with self.session_factory() as db:
            self.assertEqual(resolve_approvers(db, self.target_id, "security_officer", requester_id=UUID(self.owner_id)), [UUID(second)])

    def test_billing_role_only_reads_usage(self):
        self.ready()
        with self.session_factory.begin() as db:
            member = db.scalar(select(Membership).where(Membership.tenant_id == self.target_id, Membership.user_id == UUID(self.owner_id)))
            member.role = "billing_admin"
        self.login(email="new-owner@example.com", password="a-long-safe-password")
        headers = self.csrf_headers() | {"X-Tenant-ID": str(self.target_id)}
        usage = self.client.get("/api/v1/tenant/billing/usage", headers=headers)
        self.assertEqual(usage.status_code, 200, usage.text)
        # The billing-only page renders the same overview as the settings tab, so the payload must carry all of it.
        body = usage.json()
        for field in ("plan_name", "points_used", "seats_used", "projected_points", "history", "by_assistant", "budget", "environment_count"):
            self.assertIn(field, body)
        from zhideck.api.usage import HISTORY_MONTHS

        self.assertEqual(len(body["history"]), HISTORY_MONTHS)  # the 6-month trend the page renders
        self.assertEqual(self.client.get("/api/v1/members", headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/tenant/usage", headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/assistants", headers=headers).status_code, 403)

    def test_customer_success_candidates_require_platform_access(self):
        self.login(email="platform@example.com", password="platform admin safe password")
        response = self.client.get("/api/v1/platform/customer-success-candidates?limit=1")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["items"]), 1)
        self.assertGreaterEqual(response.json()["total"], 1)
        self.login()
        self.assertEqual(self.client.get("/api/v1/platform/customer-success-candidates").status_code, 403)

    def test_contract_dates_persist_and_reject_reversed_range(self):
        rejected = self.request(contract_start="2026-12-01", contract_end="2026-11-30")
        self.assertEqual(rejected.status_code, 422, rejected.text)
        profile = self.ready(contract_start="2026-12-01", contract_end="2027-12-01")
        self.assertEqual((profile["contract_start"], profile["contract_end"]), ("2026-12-01", "2027-12-01"))

    def test_platform_directory_paginates_and_counts_tenants(self):
        self.ready()
        detail = self.client.get(self.base)
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["id"], str(self.target_id))
        self.assertEqual(self.client.get(f"/api/v1/platform/tenants/{uuid4()}").status_code, 404)
        first = self.client.get("/api/v1/platform/tenant-directory?limit=1&offset=0&sort=expiry")
        second = self.client.get("/api/v1/platform/tenant-directory?limit=1&offset=1&sort=expiry")
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertGreaterEqual(first.json()["total"], 2)
        self.assertNotEqual(first.json()["items"][0]["id"], second.json()["items"][0]["id"])
        counts = self.client.get("/api/v1/platform/tenant-directory/status-counts")
        self.assertEqual(counts.status_code, 200, counts.text)
        self.assertEqual(sum(counts.json().values()), first.json()["total"])
        self.login()
        self.assertEqual(self.client.get(self.base).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/platform/tenant-directory").status_code, 403)
        self.assertEqual(self.client.get("/api/v1/platform/tenant-directory/status-counts").status_code, 403)

    def test_migration_request_is_idempotent_scoped_and_audited(self):
        self.ready()
        url = self.base + "/migration-request"
        self.assertFalse(self.client.get(url).json()["requested"])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.post(url, headers=self.csrf_headers()).status_code, 200)
        self.assertEqual(self.client.post(url, headers=self.csrf_headers()).status_code, 200)
        self.assertTrue(self.client.get(url).json()["requested"])
        self.assertEqual(self.client.post(f"/api/v1/platform/tenants/{uuid4()}/migration-request", headers=self.csrf_headers()).status_code, 404)
        with self.session_factory() as db:
            events = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.migration_requested")))
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0].details["status"], "pending")
        self.login()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, headers=self.csrf_headers()).status_code, 403)

    def test_development_bootstrap_initializes_stable_primary_identity(self):
        from unittest.mock import patch

        from zhideck.bootstrap import bootstrap_development_tenant
        from zhideck.config import settings

        with patch("zhideck.bootstrap.SessionLocal", self.session_factory), patch.object(settings, "environment", "development"), patch.object(settings, "bootstrap_tenant_slug", "bootstrap-profile"):
            bootstrap_development_tenant()
            bootstrap_development_tenant()
        with self.session_factory() as db:
            tenant = db.scalar(select(Tenant).where(Tenant.slug == "bootstrap-profile"))
            profile = db.get(TenantProfile, tenant.id)
            self.assertEqual(profile.code, "BOOTSTRAP-PROFILE")
            owner = db.get(User, profile.primary_user_id)
            self.assertEqual(owner.email, settings.bootstrap_admin_email.lower())

    def ready(self, **changes):
        started = self.request(code="CUSTOMER-001", country="Singapore", company_size="100-500", **changes)
        self.assertEqual(started.status_code, 202, started.text)
        body = started.json()
        self.target_id = UUID(body["tenant_id"])
        with self.session_factory() as db:
            provision_tenant(db, {"provision_id": body["id"]})
        self.base = f"/api/v1/platform/tenants/{self.target_id}"
        profile = self.client.get(self.base + "/profile").json()
        self.owner_id = profile["primary_user_id"]
        return profile

    def add_admin(self):
        with self.session_factory.begin() as db:
            other = User(email="second-owner@example.com", display_name="Second", password_hash=hash_password("second owner password"))
            db.add(other)
            db.flush()
            root = db.scalar(select(Organization).where(Organization.tenant_id == self.target_id, Organization.parent_id.is_(None)))
            db.add(Membership(tenant_id=self.target_id, user_id=other.id, organization_id=root.id, role="tenant_admin"))
            return str(other.id)

    def invitation_token(self, invitation_id):
        with self.session_factory() as db:
            invitation = db.get(MemberInvitation, UUID(invitation_id))
            for job in db.scalars(select(Job).where(Job.kind == "mail.send", Job.tenant_id == self.target_id)):
                mail = json.loads(decrypt_secret(db, job.payload["sealed"]))
                token = parse_qs(urlparse(mail["context"]["invitation_url"]).query)["token"][0]
                if hashlib.sha256(token.encode()).hexdigest() == invitation.token_hash:
                    return token
        self.fail("Invitation mail was not queued")

    def assert_primary_invitation_blocked_after_lifecycle(self, actions):
        from unittest.mock import patch

        from zhideck.config import settings

        profile = self.ready()
        invited = self.client.post(self.base + "/primary-admin/invitation", json={"email": "lifecycle-primary@example.com", "name": "Primary", "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(invited.status_code, 200, invited.text)
        invitation_id = invited.json()["primary_invitation_id"]
        token = self.invitation_token(invitation_id)
        with patch.object(settings, "tenant_lifecycle_review", False):
            for action in actions:
                changed = self.client.post(self.base + "/lifecycle", json={"action": action, "reason": "Lifecycle invitation regression"}, headers=self.csrf_headers())
                self.assertEqual(changed.status_code, 200, changed.text)
        rejected = self.client.post("/api/v1/members/invitations/accept", json={"token": token, "display_name": "Primary", "password": "lifecycle owner password"})
        self.assertEqual(rejected.status_code, 409, rejected.text)
        self.assertEqual(rejected.json()["code"], "tenant.not_editable")
        with self.session_factory() as db:
            current = db.get(TenantProfile, self.target_id)
            self.assertEqual(str(current.primary_user_id), self.owner_id)
            self.assertEqual(str(current.primary_invitation_id), invitation_id)
            self.assertEqual(current.row_version, invited.json()["row_version"])
            self.assertEqual(db.get(MemberInvitation, UUID(invitation_id)).status, "pending")
            self.assertIsNone(db.scalar(select(User.id).where(User.email == "lifecycle-primary@example.com")))
            self.assertEqual(len(list(db.scalars(select(Membership).where(Membership.tenant_id == self.target_id)))), 1)
            self.assertIsNone(db.scalar(select(AuditEvent.id).where(AuditEvent.action == "tenant.primary_transferred", AuditEvent.tenant_id == self.target_id)))

    def test_primary_invitation_cannot_be_accepted_during_pending_deletion(self):
        self.assert_primary_invitation_blocked_after_lifecycle(["suspend", "schedule_deletion"])

    def test_primary_invitation_cannot_be_accepted_after_permanent_deletion(self):
        self.assert_primary_invitation_blocked_after_lifecycle(["suspend", "schedule_deletion", "delete_permanently"])

    def test_member_resend_cannot_expose_primary_invitation_token(self):
        profile = self.ready()
        self.add_admin()
        invited = self.client.post(self.base + "/primary-admin/invitation", json={"email": "protected-primary@example.com", "name": "Primary", "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(invited.status_code, 200, invited.text)
        invitation_id = invited.json()["primary_invitation_id"]
        token = self.invitation_token(invitation_id)
        self.login(email="second-owner@example.com", password="second owner password")
        result = self.client.post(f"/api/v1/members/invitations/{invitation_id}/resend", headers=self.csrf_headers() | {"X-Tenant-ID": str(self.target_id)})
        self.assertEqual(result.status_code, 409, result.text)
        self.assertEqual(result.json()["code"], "tenant.primary_protected")
        self.assertNotIn("invitation_url", result.json())
        with self.session_factory() as db:
            invitation = db.get(MemberInvitation, UUID(invitation_id))
            self.assertEqual(invitation.token_hash, hashlib.sha256(token.encode()).hexdigest())
            self.assertEqual(db.get(TenantProfile, self.target_id).primary_user_id, UUID(self.owner_id))
            self.assertEqual(len(list(db.scalars(select(Job).where(Job.kind == "mail.send", Job.tenant_id == self.target_id)))), 1)

    def test_primary_invitation_revokes_same_email_member_invitation(self):
        profile = self.ready(seat_limit=2)
        with self.session_factory.begin() as db:
            root_id = str(db.scalar(select(Organization.id).where(Organization.tenant_id == self.target_id, Organization.parent_id.is_(None))))
            foreign_root = db.scalar(select(Organization.id).where(Organization.tenant_id == UUID(self.tenant_id), Organization.parent_id.is_(None)))
            foreign = MemberInvitation(tenant_id=UUID(self.tenant_id), organization_id=foreign_root, email="duplicate-primary@example.com", role="viewer", token_hash=hashlib.sha256(b"foreign-invitation").hexdigest(), status="pending", expires_at=datetime.now(UTC) + timedelta(days=1))
            db.add(foreign)
            db.flush()
            foreign_id = foreign.id
        self.login(email="new-owner@example.com", password="a-long-safe-password")
        ordinary = self.client.post("/api/v1/members/invitations", json={"emails": ["duplicate-primary@example.com"], "role": "viewer", "organization_id": root_id}, headers=self.csrf_headers() | {"X-Tenant-ID": str(self.target_id)})
        self.assertEqual(ordinary.status_code, 201, ordinary.text)
        old_id = ordinary.json()["invitations"][0]["id"]
        old_token = parse_qs(urlparse(ordinary.json()["invitations"][0]["invitation_url"]).query)["token"][0]
        self.login(email="platform@example.com", password="platform admin safe password")
        invited = self.client.post(self.base + "/primary-admin/invitation", json={"email": "Duplicate-Primary@Example.com", "name": "Primary", "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(invited.status_code, 200, invited.text)
        token = self.invitation_token(invited.json()["primary_invitation_id"])
        credentials = {"display_name": "Primary", "password": "duplicate owner password"}
        refused = self.client.post("/api/v1/members/invitations/accept", json={**credentials, "token": old_token})
        self.assertEqual(refused.status_code, 410, refused.text)
        accepted = self.client.post("/api/v1/members/invitations/accept", json={**credentials, "token": token})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        with self.session_factory() as db:
            self.assertEqual(db.get(MemberInvitation, UUID(old_id)).status, "revoked")
            self.assertEqual(db.get(MemberInvitation, foreign_id).status, "pending")
            current = db.get(TenantProfile, self.target_id)
            self.assertEqual(db.get(User, current.primary_user_id).email, "duplicate-primary@example.com")
            self.assertIsNone(current.primary_invitation_id)
            audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "tenant.primary_invited", AuditEvent.tenant_id == self.target_id))
            self.assertIn(old_id, audit.details["superseded_invitation_ids"])

    def test_profile_partial_update_preserves_other_fields_and_has_stale_check_and_audit(self):
        profile = self.ready()
        self.assertEqual((profile["code"], profile["opening"], profile["primary_user_id"]), ("CUSTOMER-001", "formal", self.owner_id))
        saved = self.client.patch(self.base + "/profile", json={"country": "China", "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual((saved.json()["country"], saved.json()["company_size"]), ("China", "100-500"))
        self.assertEqual(self.client.patch(self.base + "/profile", json={"country": "US", "row_version": 1}, headers=self.csrf_headers()).status_code, 409)
        with self.session_factory() as db:
            self.assertEqual(len(list(db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.profile_updated")))), 2)

    def test_locked_identity_and_region_cannot_be_changed_through_either_endpoint(self):
        self.ready()
        for slug in ("admin", "a" * 64):
            denied = self.client.patch(self.base, json={"slug": slug}, headers=self.csrf_headers())
            self.assertEqual(denied.status_code, 422, denied.text)
        for fields in ({"code": "OTHER"}, {"region": "cn_beijing"}, {"provisioning": "trial"}, {"isolation": "dedicated"}):
            result = self.client.patch(self.base, json=fields, headers=self.csrf_headers())
            self.assertEqual(result.status_code, 409, result.text)
        denied = self.client.patch(self.base + "/profile", json={"code": "OTHER", "row_version": 1}, headers=self.csrf_headers())
        self.assertEqual(denied.status_code, 422)
        email = self.client.patch(self.base, json={"admin_email": "different@example.com"}, headers=self.csrf_headers())
        self.assertEqual(email.status_code, 409)

    def test_missing_primary_does_not_fall_back_to_mutating_another_admin(self):
        self.ready()
        second = self.add_admin()
        with self.session_factory.begin() as db:
            db.get(TenantProfile, self.target_id).primary_user_id = None
        edited = self.client.patch(self.base, json={"admin_email": "unverified@example.com"}, headers=self.csrf_headers())
        self.assertEqual(edited.status_code, 409, edited.text)
        with self.session_factory() as db:
            self.assertEqual(db.get(User, UUID(second)).email, "second-owner@example.com")
            self.assertEqual(db.get(User, UUID(self.owner_id)).email, "new-owner@example.com")

    def test_primary_is_protected_even_with_two_admins_and_can_only_be_transferred(self):
        profile = self.ready()
        second = self.add_admin()
        self.login(email="second-owner@example.com", password="second owner password")
        headers = self.csrf_headers() | {"X-Tenant-ID": str(self.target_id)}
        for response in (
            self.client.delete(f"/api/v1/members/{self.owner_id}", headers=headers),
            self.client.patch(f"/api/v1/members/{self.owner_id}/status", json={"status": "suspended"}, headers=headers),
            self.client.patch(f"/api/v1/members/{self.owner_id}/role", json={"role": "viewer"}, headers=headers),
        ):
            self.assertEqual(response.status_code, 409, response.text)
        self.login(email="platform@example.com", password="platform admin safe password")
        bad = self.client.post(self.base + "/primary-admin/transfer", json={"user_id": self.admin_id, "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(bad.status_code, 404)  # valid administrator of a different tenant
        transferred = self.client.post(self.base + "/primary-admin/transfer", json={"user_id": second, "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(transferred.status_code, 200, transferred.text)
        self.assertEqual(transferred.json()["primary_user_id"], second)
        self.login(email="second-owner@example.com", password="second owner password")
        self.assertEqual(self.client.delete(f"/api/v1/members/{self.owner_id}", headers=self.csrf_headers() | {"X-Tenant-ID": str(self.target_id)}).status_code, 204)

    def test_new_email_takes_ownership_only_after_invitation_is_accepted(self):
        profile = self.ready()
        invited = self.client.post(self.base + "/primary-admin/invitation", json={"email": "verified-owner@example.com", "name": "Verified", "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(invited.status_code, 200, invited.text)
        self.assertEqual(invited.json()["primary_user_id"], self.owner_id)
        with self.session_factory() as db:
            job = db.scalar(select(Job).where(Job.kind == "mail.send", Job.tenant_id == self.target_id))
            sealed = json.loads(decrypt_secret(db, job.payload["sealed"]))
            token = parse_qs(urlparse(sealed["context"]["invitation_url"]).query)["token"][0]
        accepted = self.client.post("/api/v1/members/invitations/accept", json={"token": token, "display_name": "Verified", "password": "verified owner password"})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        with self.session_factory() as db:
            profile = db.get(TenantProfile, self.target_id)
            self.assertNotEqual(str(profile.primary_user_id), self.owner_id)
            self.assertIsNone(profile.primary_invitation_id)
            self.assertIsNotNone(db.scalar(select(Membership.id).where(Membership.tenant_id == self.target_id, Membership.user_id == UUID(self.owner_id))))

    def test_platform_permissions_csrf_missing_ids_and_code_uniqueness(self):
        self.ready()
        self.assertEqual(self.client.patch(self.base + "/profile", json={"country": "China", "row_version": 1}).status_code, 403)
        duplicate = self.request(slug="another-tenant", admin_email="another@example.com", code="customer-001")
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        self.assertEqual(self.client.get(f"/api/v1/platform/tenants/{uuid4()}/profile").status_code, 404)
        self.login()
        self.assertEqual(self.client.get(self.base + "/profile").status_code, 403)
        self.assertEqual(self.client.post(self.base + "/primary-admin/transfer", json={"user_id": self.admin_id, "row_version": 1}, headers=self.csrf_headers()).status_code, 403)

    def test_each_write_requires_platform_csrf_and_a_real_tenant(self):
        self.ready()
        writes = (
            ("PATCH", "/profile", {"country": "China", "row_version": 1}),
            ("POST", "/primary-admin/transfer", {"user_id": self.owner_id, "row_version": 1}),
            ("POST", "/primary-admin/invitation", {"email": "new-primary@example.com", "name": "New", "row_version": 1}),
        )
        for method, suffix, payload in writes:
            self.assertEqual(self.client.request(method, self.base + suffix, json=payload).status_code, 403)
        self.login()
        for method, suffix, payload in writes:
            self.assertEqual(self.client.request(method, self.base + suffix, json=payload, headers=self.csrf_headers()).status_code, 403)
        self.login(email="platform@example.com", password="platform admin safe password")
        missing = f"/api/v1/platform/tenants/{uuid4()}"
        for method, suffix, payload in writes:
            self.assertEqual(self.client.request(method, missing + suffix, json=payload, headers=self.csrf_headers()).status_code, 404)

    def test_transfer_invalidates_pending_invitation_and_rejects_stale_writes(self):
        profile = self.ready()
        second = self.add_admin()
        invited = self.client.post(self.base + "/primary-admin/invitation", json={"email": "superseded@example.com", "name": "Pending", "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(invited.status_code, 200, invited.text)
        with self.session_factory() as db:
            job = db.scalar(select(Job).where(Job.kind == "mail.send", Job.tenant_id == self.target_id))
            sealed = json.loads(decrypt_secret(db, job.payload["sealed"]))
            token = parse_qs(urlparse(sealed["context"]["invitation_url"]).query)["token"][0]
        stale = self.client.post(self.base + "/primary-admin/transfer", json={"user_id": second, "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(stale.status_code, 409, stale.text)
        result = self.client.post(self.base + "/primary-admin/transfer", json={"user_id": second, "row_version": invited.json()["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(result.status_code, 200, result.text)
        accepted = self.client.post("/api/v1/members/invitations/accept", json={"token": token, "display_name": "Pending", "password": "pending owner password"})
        self.assertNotEqual(accepted.status_code, 200, accepted.text)
        with self.session_factory() as db:
            self.assertEqual(db.get(MemberInvitation, UUID(invited.json()["primary_invitation_id"])).status, "revoked")
            self.assertEqual(str(db.get(TenantProfile, self.target_id).primary_user_id), second)

    def test_acceptance_reloads_invitation_revoked_after_it_was_read(self):
        from fastapi import HTTPException, Request, Response

        from zhideck.api.members import accept_member_invitation
        from zhideck.schemas import AcceptMemberInvitationRequest

        profile = self.ready()
        second = self.add_admin()
        invited = self.client.post(self.base + "/primary-admin/invitation", json={"email": "stale-reader@example.com", "name": "Pending", "row_version": profile["row_version"]}, headers=self.csrf_headers())
        self.assertEqual(invited.status_code, 200, invited.text)
        with self.session_factory() as reader:
            invitation = reader.get(MemberInvitation, UUID(invited.json()["primary_invitation_id"]))
            job = reader.scalar(select(Job).where(Job.kind == "mail.send", Job.tenant_id == self.target_id))
            sealed = json.loads(decrypt_secret(reader, job.payload["sealed"]))
            token = parse_qs(urlparse(sealed["context"]["invitation_url"]).query)["token"][0]
            result = self.client.post(self.base + "/primary-admin/transfer", json={"user_id": second, "row_version": invited.json()["row_version"]}, headers=self.csrf_headers())
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(invitation.status, "pending")  # stale object loaded before the tenant lock
            with self.assertRaises(HTTPException) as rejected:
                accept_member_invitation(AcceptMemberInvitationRequest(token=token, display_name="Pending", password="stale reader password"), Request({"type": "http", "headers": []}), Response(), db=reader)
            self.assertEqual(rejected.exception.status_code, 410)


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "requires disposable PostgreSQL database")
class TenantProfileConcurrencyTests(unittest.TestCase):
    def test_migration_preserves_owner_and_does_not_promote_unrelated_admin_invitation(self):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        engine = create_engine(os.environ["TEST_DATABASE_URL"])
        self.addCleanup(engine.dispose)
        spec = importlib.util.spec_from_file_location("t100_profiles_migration", Path(__file__).parents[1] / "migrations/versions/0086_tenant_profiles.py")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with engine.connect() as connection:
            transaction = connection.begin()
            schema = f"t100_migration_{uuid4().hex}"
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            Base.metadata.create_all(connection, tables=[table for table in Base.metadata.sorted_tables if table.name != "tenant_profiles"])
            factory = sessionmaker(bind=connection, expire_on_commit=False)
            with factory() as db:
                tenant = Tenant(name="Legacy", slug="legacy-owner")
                owner = User(email="legacy@example.com", display_name="Legacy", password_hash="unused", is_active=False)
                db.add_all([tenant, owner])
                db.flush()
                root = Organization(tenant_id=tenant.id, name="Root")
                db.add(root)
                db.flush()
                db.add(Membership(tenant_id=tenant.id, user_id=owner.id, organization_id=root.id, role="tenant_admin"))
                db.add(MemberInvitation(tenant_id=tenant.id, email="ordinary-admin@example.com", invitee_name="Ordinary", role="tenant_admin", organization_id=root.id, token_hash="legacy-token", status="pending", invited_by=owner.id, expires_at=datetime.now(UTC) + timedelta(days=1)))
                db.flush()
                with Operations.context(MigrationContext.configure(connection)):
                    migration.upgrade()
                # Read the historical schema itself: later model fields do not exist at revision 0086.
                profile = db.execute(text("SELECT code, primary_user_id, primary_invitation_id FROM tenant_profiles WHERE tenant_id = :id"), {"id": tenant.id}).one()
                self.assertEqual((profile.code, profile.primary_user_id, profile.primary_invitation_id), ("LEGACY-OWNER", owner.id, None))
                with Operations.context(MigrationContext.configure(connection)):
                    migration.downgrade()
            transaction.rollback()

    def test_concurrent_transfers_accept_exactly_one_version(self):
        from zhideck.api.tenant_profiles import transfer_primary
        from zhideck.errors import ApiError
        from zhideck.schemas.tenant_profile import PrimaryTransfer

        engine = create_engine(os.environ["TEST_DATABASE_URL"])
        self.addCleanup(engine.dispose)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        key = uuid4().hex
        with factory.begin() as db:
            tenant = Tenant(name="Transfer race", slug=f"transfer-{key}")
            actor = User(email=f"platform-{key}@example.com", display_name="Platform", password_hash="unused", is_platform_admin=True)
            owner = User(email=f"owner-{key}@example.com", display_name="Owner", password_hash="unused")
            target = User(email=f"target-{key}@example.com", display_name="Target", password_hash="unused")
            db.add_all([tenant, actor, owner, target])
            db.flush()
            root = Organization(tenant_id=tenant.id, name="Root")
            db.add(root)
            db.flush()
            for member in (owner, target):
                db.add(Membership(tenant_id=tenant.id, user_id=member.id, organization_id=root.id, role="tenant_admin"))
            db.add(TenantProfile(tenant_id=tenant.id, code=f"RACE-{key}", primary_user_id=owner.id))
            tenant_id, actor_id, target_id = tenant.id, actor.id, target.id
        barrier = Barrier(2)

        def transfer():
            with factory() as db:
                actor = db.get(User, actor_id)
                barrier.wait(timeout=10)
                try:
                    transfer_primary(tenant_id, PrimaryTransfer(user_id=target_id, row_version=1), user=actor, db=db)
                    return 200
                except ApiError as exc:
                    db.rollback()
                    return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: transfer(), range(2))), [200, 409])
        with factory() as db:
            profile = db.get(TenantProfile, tenant_id)
            self.assertEqual((profile.primary_user_id, profile.row_version), (target_id, 2))
            self.assertEqual(len(list(db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant_id, AuditEvent.action == "tenant.primary_transferred")))), 1)
