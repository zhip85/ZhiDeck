"""T-170: plan entitlements are enforced where the feature exists — refused when the plan lacks it, allowed after an upgrade, and a downgrade keeps
what already exists but stops new use."""

import unittest

from sqlalchemy.orm.attributes import flag_modified

import test_agent_teams
from beework.entitlements import get_subscription

LOCKED = (403, "plan.feature_locked")


class PlanGateTests(test_agent_teams.TeamConfigTests):
    def plan(self, **entitlements) -> None:
        """Change the tenant's subscription snapshot, as an upgrade or a downgrade would."""
        with self.session_factory.begin() as db:
            subscription = get_subscription(db, self.ids["tenant"])
            subscription.entitlements = {**subscription.entitlements, **entitlements}
            flag_modified(subscription, "entitlements")

    def refused(self, response) -> tuple[int, str]:
        return response.status_code, response.json().get("code")

    # -- evaluations --------------------------------------------------------------------------

    def case_body(self, name: str = "Greeting") -> dict:
        return {"name": name, "input": "hello", "expected": "echo", "type": "regression"}

    def test_evaluations_are_refused_without_the_plan_and_allowed_after_an_upgrade(self) -> None:
        url = f"/api/v1/assistants/{self.assistant_id}/test-cases"
        existing = self.client.post(url, json=self.case_body(), headers=self.admin)
        self.assertEqual(existing.status_code, 201, existing.text)
        case_id = existing.json()["id"]
        self.plan(evaluations=False)  # downgrade
        self.assertEqual(self.refused(self.client.post(url, json=self.case_body("New"), headers=self.admin)), LOCKED)
        self.assertEqual(self.refused(self.client.put(f"{url}/{case_id}", json=self.case_body("Edited"), headers=self.admin)), LOCKED)
        self.assertEqual(self.refused(self.client.post(f"{url}/{case_id}/copy", headers=self.admin)), LOCKED)
        self.assertEqual(self.refused(self.client.post(f"/api/v1/assistants/{self.assistant_id}/test-runs", json={}, headers=self.admin)), LOCKED)
        # what exists is kept, readable and removable
        self.assertEqual([c["id"] for c in self.client.get(url, headers=self.admin).json()["items"]], [case_id])
        self.assertEqual(self.client.delete(f"{url}/{case_id}", headers=self.admin).status_code, 204)
        self.plan(evaluations=True)  # upgrade
        self.assertEqual(self.client.post(url, json=self.case_body("Again"), headers=self.admin).status_code, 201)

    # -- multi-agent ----------------------------------------------------------------------------

    def test_turning_multi_agent_on_needs_the_plan_but_one_already_on_keeps_working_and_cannot_publish(self) -> None:
        main = self.agent("Main", publish=False)
        self.plan(multi_agent=False)
        self.assertEqual(self.refused(self.save(main, enabled=True)), LOCKED)
        self.assertFalse(self.config_of(main)["config"]["multi_agent"]["enabled"])  # nothing was saved
        self.assertEqual(self.save(main, enabled=False).status_code, 200)  # leaving it off is not new use
        self.plan(multi_agent="delegate_handoff_parallel")
        self.assertEqual(self.save(main, enabled=True).status_code, 200)
        self.plan(multi_agent=False)  # downgrade: the draft stays on, other edits still save, publishing is blocked
        self.assertEqual(self.save(main, enabled=True).status_code, 200)
        self.assertIn("plan.multi_agent_locked", self.blockers(main))
        self.plan(multi_agent="delegate_handoff_parallel")
        self.assertNotIn("plan.multi_agent_locked", self.blockers(main))

    def test_creating_an_assistant_with_multi_agent_on_needs_the_plan_too(self) -> None:
        body = {"name": "Team", "description": "d", "config": {"prompt": "p", "greeting": "hi", "multi_agent": {"enabled": True}}}
        self.plan(multi_agent=False)
        self.assertEqual(self.refused(self.client.post("/api/v1/assistants", json=body, headers=self.admin)), LOCKED)
        self.plan(multi_agent="delegate_handoff_parallel")
        self.assertEqual(self.client.post("/api/v1/assistants", json=body, headers=self.admin).status_code, 201)

    # -- sso --------------------------------------------------------------------------------------

    def test_forced_sso_is_refused_by_the_plan_before_anything_else(self) -> None:
        url = "/api/v1/tenant/login-policy"
        body = {"enforce_sso": True, "mfa_mode": "off", "password_min_length": 12, "password_complexity": "basic", "password_max_age_days": 0, "ip_allowlist": []}
        current = self.client.get(url, headers=self.admin).json()
        body = {**{k: current[k] for k in body if k in current and k != "enforce_sso"}, "enforce_sso": True}
        self.plan(sso=False)
        self.assertEqual(self.refused(self.client.put(url, json=body, headers=self.admin)), LOCKED)
        self.plan(sso="sso")
        self.assertEqual(self.refused(self.client.put(url, json=body, headers=self.admin)), (409, "login_policy.sso_unavailable"))

    def test_every_plan_entitlement_has_a_recorded_enforcement_decision(self) -> None:
        from beework.entitlements import ENTITLEMENT_ENFORCEMENT, PLAN_DEFAULTS

        keys = {key for plan in PLAN_DEFAULTS.values() for key in plan["entitlements"]}
        self.assertEqual(keys - set(ENTITLEMENT_ENFORCEMENT), set())
        self.assertEqual(set(ENTITLEMENT_ENFORCEMENT) - keys, set())


# Reuse the harness only: the inherited tests already run in test_agent_teams and must not run a second time here.
for _name in dir(test_agent_teams.TeamConfigTests):
    if _name.startswith("test_") and _name not in PlanGateTests.__dict__:
        setattr(PlanGateTests, _name, None)

if __name__ == "__main__":
    unittest.main()
