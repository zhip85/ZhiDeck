"""T-203/BC-01-B: the effective policy, the revocation cascade and the offline grants — success, widening refused, 403, cross-tenant 404."""

import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock
from uuid import UUID, uuid4

from sqlalchemy import select

import test_devices
from beework import device_task_service, workbench_policy
from beework.models import Membership
from beework.models.cross_end import CrossEndConfirmation
from beework.models.device_tasks import DeviceTask, WorkbenchDevice
from beework.models.workbench_policy import OfflineGrant, PolicyChangeEvent
from beework.schemas.device_tasks import TaskAction, TaskSubmitRequest

ADMIN = test_devices.ADMIN
EMPLOYEE = test_devices.EMPLOYEE
PLATFORM = test_devices.PLATFORM
OTHER_ADMIN = test_devices.OTHER_ADMIN
PASSWORD = test_devices.PASSWORD

READ_DELETE = {
    "allowed_directories": ["/work"],
    "allowed_actions": ["file.read", "file.delete"],
    "max_confirm_level": "L2",
    "offline_allowed": False,
}
READ_ONLY = {
    "allowed_directories": ["/work"],
    "allowed_actions": ["file.read"],
    "max_confirm_level": "L1",
    "offline_allowed": False,
}


class WorkbenchPolicyTests(test_devices.DeviceTests):
    """The device helpers (license, issue, handshake, channel token) come from BC-01-A's suite; the policy itself is BC-01-B."""

    # -- helpers --------------------------------------------------------------------------

    def put_ceiling(self, scope: str, document: dict, email: str = PLATFORM, row_version: int | None = None):
        body: dict = {"document": document}
        if row_version is not None:
            body["row_version"] = row_version
        return self.call("PUT", f"/platform/workbench/policy-ceilings/{scope}", email, body)

    def put_enterprise(self, document: dict, email: str = ADMIN, row_version: int | None = None):
        body: dict = {"document": document}
        if row_version is not None:
            body["row_version"] = row_version
        return self.call("PUT", "/workbench/policy", email, body)

    def put_restriction(self, device_id: UUID, document: dict, email: str = EMPLOYEE, row_version: int | None = None):
        body: dict = {"document": document}
        if row_version is not None:
            body["row_version"] = row_version
        return self.call("PUT", f"/workbench/devices/{device_id}/restriction", email, body)

    def effective(self, device_id: UUID, email: str = EMPLOYEE, tenant: str | None = None):
        return self.call("GET", f"/workbench/devices/{device_id}/policy", email, tenant=tenant)

    def changes(self, email: str = ADMIN):
        return self.call("GET", "/workbench/policy/changes", email)

    def activate(self, for_email: str = EMPLOYEE, name: str = "Laptop"):
        """A licensed, issued and handshaken device: returns ``(device_id, certificate_pem, channel_token)``."""
        self.set_license(self.tenant, 3)
        issued = self.issue(for_email=for_email, by=ADMIN, name=name).json()
        device_id = UUID(issued["id"])
        shake = self.handshake(issued["certificate_pem"], email=for_email)
        self.assertEqual(shake.status_code, 200, shake.text)
        return device_id, issued["certificate_pem"], shake.json()["channel_token"]

    def grant_world(self):
        """Policy documents that let a device hold an offline grant, with the offline action scope product has not yet confirmed
        mocked to the smallest useful one (PLAN section 11)."""
        patcher = mock.patch.object(workbench_policy, "OFFLINE_ACTIONS", frozenset({"file.read"}))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.put_ceiling(self.tenant, {**READ_DELETE, "offline_allowed": True})
        self.put_enterprise({**READ_ONLY, "offline_allowed": True})

    def device_get(self, path: str, token: str):
        self.client.cookies.clear()
        return self.client.get(f"/api/v1{path}", headers=self.channel_headers(token))

    def device_post(self, path: str, token: str, body: dict | None = None):
        self.client.cookies.clear()
        return self.client.post(f"/api/v1{path}", json=body, headers=self.channel_headers(token))

    def ask_grant(self, token: str):
        return self.device_post("/device/offline-grants", token)

    def submit_task(self, device_id: UUID, kind: str = "file.delete", key: str = "policy-task-0001") -> UUID:
        """The device's owner submits the task — a task may only target one's own device (SV-01)."""
        with self.session_factory.begin() as db:
            membership = db.scalar(
                select(Membership).where(Membership.tenant_id == self.tenant, Membership.user_id == self.uid(EMPLOYEE))
            )
            task, _ = device_task_service.submit_task(db, membership, TaskSubmitRequest(
                device_id=device_id, action=TaskAction(kind=kind, params={"path": "/work/sample.txt"}), confirm_level="L1",
                idempotency_key=key,
            ))
            return task.id

    def version(self) -> int:
        with self.session_factory() as db:
            return workbench_policy.current_version(db, self.tenant)

    def grants(self) -> list[OfflineGrant]:
        with self.session_factory() as db:
            return list(db.scalars(select(OfflineGrant).where(OfflineGrant.tenant_id == self.tenant)))

    def fake_grant(self, device_id: UUID) -> UUID:
        """A grant row as the server would have signed it: only its bookkeeping is under test here."""
        grant = OfflineGrant(
            tenant_id=self.tenant, device_id=device_id, user_id=self.uid(EMPLOYEE), policy_version=self.version(),
            payload={}, signature="A" * 88, signature_hash="0" * 64, expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        with self.session_factory.begin() as db:
            db.add(grant)
        return grant.id

    # -- AC-BC01B-1: L1 sets the ceiling, L2 grants inside it, L3 only narrows ----------------------------------------

    def test_l1_sets_the_ceiling_l2_grants_inside_it_l3_only_narrows(self) -> None:
        device_id, _pem, _token = self.activate()

        ok = self.put_ceiling(self.tenant, READ_DELETE)
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual((ok.json()["mgmt_tier"], ok.json()["scope"], ok.json()["row_version"]), ("L1", self.ids["tenant"], 1))

        wider = self.put_enterprise({**READ_DELETE, "allowed_directories": ["/work", "/home"]})
        self.assertEqual((wider.status_code, wider.json()["code"]), (409, "policy.widens"))
        refused = self.audits("policy.write_refused")  # nothing of the refused write stayed behind, but the refusal is evidence
        self.assertEqual((len(refused), refused[0].details["fields"], refused[0].details["mgmt_tier"]), (1, "allowed_directories", "L2"))

        inside = self.put_enterprise(READ_ONLY)
        self.assertEqual(inside.status_code, 200, inside.text)
        data = self.effective(device_id).json()
        self.assertEqual((data["mgmt_tiers"], data["revoked"]), (["L1", "L2"], False))
        self.assertEqual(data["policy"]["allowed_actions"], ["file.read"])

        # L3: the owner may give things up, never take them back.
        gave_up = self.put_restriction(device_id, {"allowed_actions": []})
        self.assertEqual(gave_up.status_code, 200, gave_up.text)
        data = self.effective(device_id).json()
        self.assertEqual((data["mgmt_tiers"], data["policy"]["allowed_actions"]), (["L1", "L2", "L3"], []))
        takes_back = self.put_restriction(device_id, READ_ONLY, row_version=1)
        self.assertEqual((takes_back.status_code, takes_back.json()["code"]), (409, "policy.widens"))

        # the platform ceiling has no tier above it: it may go up and down freely, under optimistic locking
        stale = self.put_ceiling(self.tenant, READ_ONLY, row_version=99)
        self.assertEqual(stale.status_code, 409)
        lowered = self.put_ceiling(self.tenant, READ_ONLY, row_version=1)
        self.assertEqual(lowered.json()["row_version"], 2)
        self.assertEqual(len(self.audits("policy.ceiling_set")), 4)  # each write: one platform audit, one in the tenant's own

    def test_until_the_platform_sets_a_ceiling_everything_is_denied(self) -> None:
        device_id, _pem, _token = self.activate()
        self.assertEqual(self.put_enterprise(READ_ONLY).json()["code"], "policy.widens")
        data = self.effective(device_id).json()
        self.assertEqual((data["mgmt_tiers"], data["policy"]["allowed_actions"]), (["L1"], []))

        self.put_ceiling("global", READ_ONLY)  # the global ceiling covers a tenant that has none of its own
        data = self.effective(device_id).json()
        self.assertEqual(data["policy"]["allowed_actions"], [])
        self.assertEqual(self.put_enterprise(READ_ONLY).status_code, 200)
        self.assertEqual(self.effective(device_id).json()["policy"]["allowed_actions"], ["file.read"])
        other = self.call("GET", "/workbench/policy", OTHER_ADMIN, tenant=self.ids["other"])
        self.assertEqual((other.status_code, other.json()["row_version"]), (200, 0))

    def test_the_global_ceiling_narrows_every_tenant_at_once_and_is_audited_in_each(self) -> None:
        device_id, _pem, _token = self.activate()
        self.put_ceiling(self.tenant, READ_DELETE)
        self.put_enterprise(READ_DELETE)
        moved = self.put_ceiling("global", READ_ONLY)
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(self.effective(device_id).json()["policy"]["allowed_actions"], ["file.read"])
        self.assertEqual(len(self.audits("policy.ceiling_set")), 5)  # tenant policy (2) plus global policy (3)
        with self.session_factory() as db:
            events = list(db.scalars(
                select(PolicyChangeEvent).where(PolicyChangeEvent.tenant_id == self.tenant).order_by(PolicyChangeEvent.policy_version)
            ))
        self.assertEqual(
            [(event.mgmt_tier, event.document["allowed_actions"]) for event in events],
            [("L1", ["file.delete", "file.read"]), ("L2", ["file.delete", "file.read"]), ("L1", ["file.read"])],
        )

    # -- AC-BC01B-2: L2 takes an authorisation back, the version moves and the open tasks are re-checked --------------

    def test_l2_taking_back_closes_what_it_newly_forbids_and_moves_the_version(self) -> None:
        device_id, _pem, token = self.activate()
        self.put_ceiling(self.tenant, READ_DELETE)
        self.put_enterprise(READ_DELETE)
        before = self.effective(device_id).json()
        task_id = self.submit_task(device_id)
        grant_id = self.fake_grant(device_id)

        started = datetime.now(UTC)
        taken_back = self.put_enterprise(READ_ONLY, row_version=1)
        elapsed = (datetime.now(UTC) - started).total_seconds()
        self.assertEqual(taken_back.status_code, 200, taken_back.text)
        self.assertLessEqual(elapsed, 5.0, "P-01a: the stop-dispatching happens in the same transaction, not later")

        data = self.effective(device_id).json()
        self.assertEqual(data["policy"]["allowed_actions"], ["file.read"])
        self.assertGreater(data["policy_version"], before["policy_version"])
        with self.session_factory() as db:
            task = db.get(DeviceTask, task_id)
            self.assertEqual(task.status, "cancelled")  # still waiting: cancelled, with the reason it was refused
            self.assertIn("授权已收窄", task.reason)
            self.assertIsNotNone(db.get(OfflineGrant, grant_id).revoked_at)
        closed = self.audits("device_task.cancelled")
        self.assertEqual(closed[0].details["cause"], "policy_narrowed")
        self.assertEqual(closed[0].details["policy_version"], str(data["policy_version"]))
        self.assertEqual(self.device_get("/device/policy", token).status_code, 200)  # the device itself still reads its policy

    def test_a_task_that_was_already_outside_the_policy_is_not_closed_twice(self) -> None:
        device_id, _pem, token = self.activate()
        self.put_ceiling(self.tenant, READ_DELETE)
        self.put_enterprise(READ_DELETE)
        task_id = self.submit_task(device_id, kind="command.exec", key="outside-0001")  # never inside any policy here
        self.put_enterprise(READ_ONLY, row_version=1)
        with self.session_factory() as db:
            # still not delivered (submitted while online, queued while offline): the re-check at delivery judges it, not this write
            self.assertIn(db.get(DeviceTask, task_id).status, device_task_service.WAITING)
        self.assertEqual(self.audits("device_task.cancelled"), [])
        pull = self.device_get("/device/tasks/pending", token)
        self.assertEqual((pull.status_code, pull.json()["items"]), (200, []))
        with self.session_factory() as db:
            self.assertEqual(db.get(DeviceTask, task_id).status, "cancelled")
        self.assertEqual(len(self.audits("device_task.cancelled")), 1)

    # -- AC-BC01B-3: M1, M2, M3 and the change log --------------------------------------------------------------------

    def test_m1_an_employee_cannot_write_the_policies_of_the_tiers_above(self) -> None:
        device_id, _pem, _token = self.activate()
        self.assertEqual(self.put_enterprise(READ_ONLY, email=EMPLOYEE).status_code, 403)
        self.assertEqual(self.put_ceiling(self.tenant, READ_DELETE, email=EMPLOYEE).status_code, 403)
        self.assertEqual(self.put_ceiling(self.tenant, READ_DELETE, email=ADMIN).status_code, 403)
        self.assertEqual(self.put_restriction(device_id, {"allowed_actions": []}, email=ADMIN).status_code, 404)  # M2: another's device

    def test_m2_another_tenant_and_unknown_scopes_are_not_found(self) -> None:
        device_id, _pem, _token = self.activate()
        self.assertEqual(self.put_ceiling(self.ids["other"], READ_DELETE).status_code, 200)  # the platform may write any tenant
        stranger = self.effective(device_id, email=OTHER_ADMIN, tenant=self.ids["other"])
        self.assertEqual((stranger.status_code, stranger.json()["code"]), (404, "not_found"))
        self.assertEqual(self.effective(uuid4()).status_code, 404)
        self.assertEqual(self.put_ceiling(uuid4(), READ_DELETE).status_code, 404)
        self.assertEqual(self.put_ceiling("not-a-uuid", READ_DELETE).status_code, 404)
        self.assertEqual(self.put_ceiling("global", READ_DELETE, email=ADMIN).status_code, 403)

    def test_m3_a_revoked_device_is_refused_everywhere_and_the_change_log_is_readable(self) -> None:
        device_id, pem, token = self.activate()
        self.put_ceiling(self.tenant, READ_DELETE)
        self.put_enterprise(READ_DELETE)
        self.assertEqual(self.device_get("/device/policy", token).status_code, 200)
        self.call("POST", f"/devices/{device_id}/revoke", body={"reason": "lost"})
        for path in ("/device/policy", "/device/offline-grants"):
            refused = self.device_get(path, token)  # M3: the old channel token opens nothing any more
            self.assertEqual((refused.status_code, refused.json()["code"]), (401, "device.unauthorized"))
        self.assertEqual(self.handshake(pem, email=EMPLOYEE).status_code, 401)
        log = self.changes()
        self.assertEqual(log.status_code, 200)
        self.assertEqual([event["mgmt_tier"] for event in log.json()["items"]], ["L2", "L1"])  # newest first

    # -- AC-BC01B-3: the offline authorisation snapshots (the offline action scope awaits product confirmation) --------

    def test_offline_grants_cannot_be_switched_on_while_the_scope_is_unconfirmed(self) -> None:
        self.assertEqual(
            self.put_ceiling(self.tenant, {**READ_DELETE, "offline_allowed": True}).json()["code"],
            "policy.offline_scope_undefined",
        )

    def test_an_offline_grant_is_signed_bound_to_everything_and_verified(self) -> None:
        self.grant_world()
        device_id, _pem, token = self.activate()
        asked = self.ask_grant(token)
        self.assertEqual(asked.status_code, 201, asked.text)
        grant = asked.json()
        self.assertEqual(grant["policy_version"], self.version())
        self.assertEqual(grant["payload"]["policy"]["allowed_actions"], ["file.read"])  # the offline scope, capped by the policy
        self.assertEqual(
            (grant["payload"]["tenant_id"], grant["payload"]["device_id"]), (self.ids["tenant"], str(device_id)),
        )

        ok = self.device_post("/device/offline-grants/verify", token, {"payload": grant["payload"], "signature": grant["signature"]})
        self.assertEqual(ok.status_code, 200, ok.text)  # signature, binding, version and standing all pass

        tampered = self.device_post("/device/offline-grants/verify", token, {"payload": {**grant["payload"], "policy_version": 1}, "signature": grant["signature"]})
        self.assertEqual((tampered.status_code, tampered.json()["code"]), (403, "policy.offline_grant_refused"))
        forged = self.device_post("/device/offline-grants/verify", token, {"payload": grant["payload"], "signature": "B" * 88})
        self.assertEqual(forged.status_code, 403)
        _, _, other_token = self.activate(name="Second laptop")
        wrong_device = self.device_post("/device/offline-grants/verify", other_token, {
            "payload": grant["payload"], "signature": grant["signature"],
        })
        self.assertEqual(wrong_device.status_code, 403)
        reasons = [a.details["reason"] for a in self.audits("policy.offline_grant_refused")]
        self.assertEqual(reasons, ["signature_invalid", "signature_invalid", "binding_mismatch"])

    def test_a_policy_write_invalidates_the_snapshots_signed_under_the_old_version(self) -> None:
        self.grant_world()
        _device_id, _pem, token = self.activate()
        grant = self.ask_grant(token).json()

        listing = self.device_get("/device/offline-grants", token)
        self.assertEqual((listing.status_code, len(listing.json()["items"]), listing.json()["revoked_grant_ids"]), (200, 1, []))
        self.assertIn("BEGIN PUBLIC KEY", listing.json()["server_public_key"])

        self.put_enterprise({**READ_ONLY, "offline_allowed": True}, row_version=1)  # L2 moves the version
        # the withdrawal of the write reached the grant first, so the refusal names the withdrawal, not the version
        stale = self.device_post("/device/offline-grants/verify", token, {"payload": grant["payload"], "signature": grant["signature"]})
        self.assertEqual((stale.status_code, self.audits("policy.offline_grant_refused")[-1].details["reason"]), (403, "revoked"))
        listing = self.device_get("/device/offline-grants", token)
        self.assertEqual((len(listing.json()["items"]), listing.json()["revoked_grant_ids"]), (0, [grant["id"]]))

        retry = self.device_get("/device/offline-grants", token)
        self.assertEqual(retry.json(), listing.json())
        self.assertEqual(listing.json()["effective_policy"]["policy_version"], self.version())

        fresh = self.ask_grant(token)  # a new grant under the new version verifies again
        self.assertEqual((fresh.status_code, fresh.json()["policy_version"]), (201, self.version()))

    def test_an_expired_or_admin_withdrawn_snapshot_is_refused(self) -> None:
        self.grant_world()
        device_id, _pem, token = self.activate()
        grant = self.ask_grant(token).json()

        with mock.patch.object(workbench_policy, "OFFLINE_GRACE", timedelta(hours=-1)):
            expired = self.ask_grant(token).json()  # signed already past its own expiry
        refused = self.device_post("/device/offline-grants/verify", token, {"payload": expired["payload"], "signature": expired["signature"]})
        self.assertEqual((refused.status_code, self.audits("policy.offline_grant_refused")[-1].details["reason"]), (403, "expired"))

        withdrawn = self.call("POST", f"/workbench/devices/{device_id}/offline-grants/revoke", ADMIN, {"reason": "audit"})
        self.assertEqual((withdrawn.status_code, withdrawn.json()["revoked_grant_ids"]), (200, [grant["id"]]))
        refused = self.device_post("/device/offline-grants/verify", token, {"payload": grant["payload"], "signature": grant["signature"]})
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(self.audits("policy.offline_grant_revoked")[-1].details["reason"], "audit")
        self.assertEqual(self.device_get("/device/offline-grants", token).json()["items"], [])

    def test_revoking_the_device_withdraws_its_grants(self) -> None:
        self.grant_world()
        device_id, pem, token = self.activate()
        grant = self.ask_grant(token).json()
        self.call("POST", f"/devices/{device_id}/revoke", body={"reason": "lost"})
        with self.session_factory() as db:
            self.assertIsNotNone(db.get(OfflineGrant, UUID(grant["id"])).revoked_at)
        self.assertEqual(self.audits("policy.offline_grant_revoked")[-1].details["reason"], "device_revoked")
        self.assertEqual(self.handshake(pem, email=EMPLOYEE).status_code, 401)

    # -- AC-BC01B-3: the revocation cascade, authority withdrawn from above -------------------------------------------

    def cascade_world(self):
        self.grant_world()
        device_id, _pem, token = self.activate()
        grant_id = self.ask_grant(token).json()["id"]
        task_id = self.submit_task(device_id)
        confirmation = CrossEndConfirmation(
            id=uuid4(), tenant_id=self.tenant, user_id=self.uid(EMPLOYEE), device_id=device_id, task_id=task_id, attempt=1,
            action_kind="file.read", action_digest="0" * 64, summary="read", confirm_level="L1", status="pending",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        with self.session_factory.begin() as db:
            db.add(confirmation)
        return device_id, token, UUID(grant_id), task_id, confirmation.id

    def test_suspending_a_member_reaches_everything_below_it(self) -> None:
        device_id, token, grant_id, task_id, confirmation_id = self.cascade_world()
        version_before = self.version()

        suspended = self.call("PATCH", f"/members/{self.uid(EMPLOYEE)}/status", ADMIN, {"status": "suspended"})
        self.assertEqual(suspended.status_code, 200, suspended.text)

        refused = self.device_get("/device/policy", token)  # M3: the old channel token is refused at once
        self.assertEqual((refused.status_code, refused.json()["code"]), (401, "device.unauthorized"))
        with self.session_factory() as db:
            self.assertEqual(db.get(WorkbenchDevice, device_id).status, "revoked")
            self.assertEqual(db.get(DeviceTask, task_id).status, "cancelled")
            self.assertEqual(db.get(CrossEndConfirmation, confirmation_id).status, "revoked")
            self.assertIsNotNone(db.get(OfflineGrant, grant_id).revoked_at)
        revoked = self.audits("policy.revoked")
        self.assertEqual((revoked[0].details["reason"], revoked[0].details["devices"]), ("member_suspended", "1"))
        self.assertGreater(self.version(), version_before)  # AC-BC01B-2: the cascade itself moves the version
        with self.session_factory() as db:
            reasons = [e.reason for e in db.scalars(select(PolicyChangeEvent).where(PolicyChangeEvent.tenant_id == self.tenant)).all()]
        self.assertIn("member_suspended", reasons)

    def test_removing_a_member_is_the_same_cascade(self) -> None:
        device_id, token, grant_id, task_id, _confirmation = self.cascade_world()
        removed = self.call("DELETE", f"/members/{self.uid(EMPLOYEE)}", ADMIN)
        self.assertEqual(removed.status_code, 204, removed.text)
        self.assertEqual(self.device_get("/device/policy", token).status_code, 401)
        with self.session_factory() as db:
            self.assertEqual(db.get(WorkbenchDevice, device_id).status, "revoked")
            self.assertEqual(db.get(DeviceTask, task_id).status, "cancelled")
            self.assertIsNotNone(db.get(OfflineGrant, grant_id).revoked_at)
        self.assertEqual(self.audits("policy.revoked")[0].details["reason"], "member_removed")

    def test_a_role_change_keeps_the_device_but_cuts_every_token_and_grant(self) -> None:
        device_id, token, grant_id, _task_id, _confirmation = self.cascade_world()
        changed = self.call("PATCH", f"/members/{self.uid(EMPLOYEE)}/role", ADMIN, {"role": "builder"})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(self.device_get("/device/policy", token).status_code, 401)  # the old token is refused at once
        with self.session_factory() as db:
            channel = db.get(WorkbenchDevice, device_id)
            self.assertEqual((channel.status, channel.token_hash), ("active", None))  # the certificate is kept, the token is not
            self.assertIsNotNone(db.get(OfflineGrant, grant_id).revoked_at)
        self.assertEqual(self.audits("policy.revoked")[0].details["reason"], "role_changed")

    def test_the_cascade_leaves_other_members_devices_alone(self) -> None:
        admin_device, _pem, admin_token = self.activate(for_email=ADMIN, name="Admin laptop")
        employee_device, _pem, _employee_token = self.activate()
        self.call("PATCH", f"/members/{self.uid(EMPLOYEE)}/status", ADMIN, {"status": "suspended"})
        self.assertEqual(self.device_get("/device/policy", admin_token).status_code, 200)
        with self.session_factory() as db:
            self.assertEqual(db.get(WorkbenchDevice, admin_device).status, "active")
            self.assertEqual(db.get(WorkbenchDevice, employee_device).status, "revoked")


if __name__ == "__main__":
    unittest.main()
