import unittest
from functools import partial
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from zhideck.api import integrations
from zhideck.auth import get_current_user
from zhideck.config import settings
from zhideck.main import app
from zhideck.models import User


class PlatformIntegrationsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.user = User(is_platform_admin=True)
        self.enterContext(patch.dict(app.dependency_overrides, {get_current_user: lambda: self.user}))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_platform_admin_sees_each_engines_independent_health(self) -> None:
        error_message = "Dify unavailable"

        def gateway_health(request: httpx.Request) -> httpx.Response:
            self.assertEqual((request.method, request.url.path), ("GET", "/health/liveliness"))
            return httpx.Response(200, text="alive")

        def dify_health(request: httpx.Request) -> httpx.Response:
            self.assertEqual((request.method, request.url.path), ("GET", "/v1/datasets"))
            self.assertEqual(dict(request.url.params), {"page": "1", "limit": "1"})
            return httpx.Response(503, json={"message": error_message})

        def ragflow_health(request: httpx.Request) -> httpx.Response:
            self.assertEqual((request.method, request.url.path), ("GET", "/api/v1/datasets"))
            self.assertEqual(dict(request.url.params), {"page": "1", "page_size": "1"})
            return httpx.Response(200, json={"code": 0, "data": []})

        with (
            patch.multiple(
                settings,
                litellm_base_url="https://gateway.example",
                litellm_master_key="test-gateway-key",
                dify_base_url="https://dify.example/v1",
                dify_api_key="test-dify-key",
                ragflow_base_url="https://ragflow.example",
                ragflow_api_key="test-ragflow-key",
                langfuse_host="",
            ),
            patch.object(integrations, "LiteLLMClient", partial(integrations.LiteLLMClient, transport=httpx.MockTransport(gateway_health))),
            patch.object(integrations, "DifyClient", partial(integrations.DifyClient, transport=httpx.MockTransport(dify_health))),
            patch.object(integrations, "RAGFlowClient", partial(integrations.RAGFlowClient, transport=httpx.MockTransport(ragflow_health))),
        ):
            response = self.client.get("/api/v1/platform/integrations")

        self.assertEqual(response.status_code, 200, response.text)
        statuses = {status["key"]: status for status in response.json()}
        self.assertEqual(
            {key: (status["configured"], status["reachable"]) for key, status in statuses.items()},
            {"litellm": (True, True), "dify": (True, False), "ragflow": (True, True), "langfuse": (False, None)},
        )
        self.assertIn(error_message, statuses["dify"]["detail"])
        self.assertTrue(statuses["langfuse"]["detail"])

    def test_non_platform_admin_cannot_trigger_integration_probes(self) -> None:
        self.user.is_platform_admin = False
        with (
            patch.multiple(settings, litellm_base_url="https://gateway.example", litellm_master_key="test-gateway-key"),
            patch.object(integrations, "LiteLLMClient") as gateway,
        ):
            response = self.client.get("/api/v1/platform/integrations")

        self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(response.json()["code"], "auth.forbidden")
        gateway.assert_not_called()
