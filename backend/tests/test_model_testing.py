import json
import unittest
from unittest.mock import patch

import httpx

from test_integrations import RecordingTransport
from zhideck.api.platform_models import run_model_test
from zhideck.integrations.litellm import LiteLLMClient
from zhideck.schemas import ModelTestRequest, ModelTestResponse

MODEL = "bw-test-model"
VIRTUAL_KEY = "test-virtual-key"


class ModelTestingTests(unittest.TestCase):
    def run_check(
        self, transport: RecordingTransport, *, access_only: bool = False,
    ) -> ModelTestResponse:
        with patch(
            "zhideck.model_testing.LiteLLMClient",
            return_value=LiteLLMClient("http://gateway", "test-master-key", transport=transport),
        ):
            return run_model_test(
                api_key=VIRTUAL_KEY,
                model=MODEL,
                payload=ModelTestRequest(message="Hello", access_only=access_only),
            )

    def test_access_check_queries_allowlist_without_calling_provider(self) -> None:
        transport = RecordingTransport({
            ("GET", "/v1/models"): httpx.Response(200, json={"data": [{"id": MODEL}]}),
        })

        result = self.run_check(transport, access_only=True)

        self.assertTrue(result.ok)
        self.assertTrue(result.access_only)
        self.assertEqual(result.model, MODEL)
        self.assertIsNone(result.prompt_tokens)
        self.assertIsNone(result.completion_tokens)
        self.assertIsNone(result.error)
        request, = transport.requests
        self.assertEqual((request.method, request.url.path), ("GET", "/v1/models"))
        self.assertEqual(request.headers["Authorization"], f"Bearer {VIRTUAL_KEY}")

    def test_access_check_rejects_model_missing_from_allowlist(self) -> None:
        transport = RecordingTransport({
            ("GET", "/v1/models"): httpx.Response(200, json={"data": [{"id": "bw-other"}]}),
        })

        result = self.run_check(transport, access_only=True)

        self.assertFalse(result.ok)
        self.assertTrue(result.access_only)
        self.assertEqual(result.error, "网关凭证无权使用该模型")
        self.assertEqual(len(transport.requests), 1)

    def test_completion_uses_virtual_key_and_returns_content_and_usage(self) -> None:
        transport = RecordingTransport({
            ("POST", "/chat/completions"): httpx.Response(200, json={
                "choices": [{"message": {"content": "Hi"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2},
            }),
        })

        result = self.run_check(transport)

        self.assertTrue(result.ok)
        self.assertFalse(result.access_only)
        self.assertEqual((result.content, result.prompt_tokens, result.completion_tokens), ("Hi", 4, 2))
        self.assertGreaterEqual(result.latency_ms, 0)
        request, = transport.requests
        self.assertEqual((request.method, request.url.path), ("POST", "/chat/completions"))
        self.assertEqual(request.headers["Authorization"], f"Bearer {VIRTUAL_KEY}")
        body = json.loads(request.content)
        self.assertEqual(body["model"], MODEL)
        self.assertEqual(body["messages"], [{"role": "user", "content": "Hello"}])
        self.assertEqual(body["max_tokens"], 64)
        self.assertEqual(body["metadata"]["source"], "beework-model-test")

    def test_gateway_failure_returns_failed_result(self) -> None:
        transport = RecordingTransport({
            ("GET", "/v1/models"): httpx.Response(401, json={"error": {"message": "Invalid credential"}}),
        })

        result = self.run_check(transport, access_only=True)

        self.assertFalse(result.ok)
        self.assertTrue(result.access_only)
        self.assertEqual(result.model, MODEL)
        self.assertIn("401", result.error)
        self.assertIsNone(result.content)
        self.assertEqual(len(transport.requests), 1)
