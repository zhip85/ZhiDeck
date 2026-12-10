import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from zhideck import auth
from zhideck.api.conventions import require_platform_admin
from zhideck.api.device_channel import current_device
from zhideck.main import app

TENANT_GUARDS = {
    auth.get_tenant_membership,
    auth.get_isolated_tenant_membership,
    auth.get_tenant_membership_for_own_state,
}


def depends_on(dependant, guards) -> bool:
    return any(dep.call in guards or depends_on(dep, guards) for dep in dependant.dependencies)


class SecurityHeaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_api_responses_have_browser_security_headers(self) -> None:
        response = self.client.get("/health/live")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertEqual(response.headers["x-frame-options"], "DENY")
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        self.assertIn("script-src 'self'", response.headers["content-security-policy"])
        self.assertNotIn("'unsafe-eval'", response.headers["content-security-policy"])

    def test_hsts_is_only_sent_outside_development(self) -> None:
        self.assertNotIn("strict-transport-security", self.client.get("/health/live").headers)
        with patch("zhideck.main.settings.environment", "production"):
            response = self.client.get("/health/live")
        self.assertEqual(
            response.headers["strict-transport-security"],
            "max-age=31536000; includeSubDomains",
        )

    @patch("zhideck.api.h5.channel_by_path")
    def test_embeddable_h5_uses_complete_dynamic_csp_without_x_frame_options(self, channel_by_path) -> None:
        channel_by_path.return_value = SimpleNamespace(
            status="active",
            published_snapshot={
                "name": "Support",
                "allowed_origins": ["https://customer.example.com"],
            },
        )
        response = self.client.get("/h5/acme/support")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("x-frame-options", response.headers)
        policy = response.headers["content-security-policy"]
        self.assertIn("frame-ancestors 'self' https://customer.example.com", policy)
        self.assertIn("script-src 'self'", policy)
        self.assertIn("base-uri 'none'", policy)


class TenantRouteGuardInventoryTests(unittest.TestCase):
    def test_every_tenant_resource_route_has_a_tenant_scope_guard(self) -> None:
        """A newly added resource-ID route fails this inventory until it declares its trust boundary."""
        routes = [
            context
            for included in app.routes
            if hasattr(included, "effective_route_contexts")
            for context in included.effective_route_contexts()
        ]
        uncovered = []
        for route in routes:
            if not route.path.startswith("/api/v1/") or not route.dependant.path_params:
                continue
            if route.path.startswith(("/api/v1/auth/", "/api/v1/account/")):
                continue
            if route.path.startswith("/api/v1/platform/"):
                if not depends_on(route.dependant, {require_platform_admin}):
                    uncovered.append(route.path)
                continue
            guards = TENANT_GUARDS
            if route.path in {
                "/api/v1/device/tasks/{task_id}/events",
                "/api/v1/device/tasks/{task_id}/confirmation",
            }:
                # Both routes authenticate the channel and then scope the task to its device and tenant.
                guards = {current_device}
            if not depends_on(route.dependant, guards):
                uncovered.append(route.path)
        self.assertEqual(sorted(set(uncovered)), [], "resource routes without an explicit tenant/platform guard")


if __name__ == "__main__":
    unittest.main()
