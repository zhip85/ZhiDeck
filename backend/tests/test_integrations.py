import json
import unittest
from uuid import uuid4

import httpx

from zhideck.integrations.litellm import NO_MODELS_ALIAS, GatewayError, LiteLLMClient, model_alias
from zhideck.integrations.ragflow import KnowledgeEngineError, RAGFlowClient


class RecordingTransport(httpx.MockTransport):
    def __init__(self, responses: dict[tuple[str, str], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return responses.get(
                (request.method, request.url.path), httpx.Response(404, json={"detail": "not found"})
            )

        super().__init__(handler)


class LiteLLMClientTests(unittest.TestCase):
    def test_upsert_registers_catalog_entry_under_stable_alias(self) -> None:
        model_id = uuid4()
        transport = RecordingTransport({("POST", "/model/new"): httpx.Response(200, json={})})
        with LiteLLMClient("http://gateway", "sk-master", transport=transport) as client:
            client.upsert_model(
                model_id=model_id,
                provider="azure_openai",
                provider_model_id="gpt-4o-prod",
                endpoint_url="https://example.openai.azure.com",
                api_key="secret-key",
                api_version="2024-10-21",
                rpm_limit=60,
                model_type="chat",
            )
        delete_request, create_request = transport.requests
        self.assertEqual(delete_request.url.path, "/model/delete")
        body = json.loads(create_request.content)
        self.assertEqual(body["model_name"], model_alias(model_id))
        self.assertEqual(body["model_info"]["id"], str(model_id))
        self.assertEqual(body["litellm_params"]["model"], "azure/gpt-4o-prod")
        self.assertEqual(body["litellm_params"]["api_version"], "2024-10-21")
        self.assertEqual(body["litellm_params"]["rpm"], 60)
        self.assertEqual(create_request.headers["Authorization"], "Bearer sk-master")

    def test_team_without_models_gets_unmatchable_allowlist(self) -> None:
        transport = RecordingTransport(
            {("POST", "/team/new"): httpx.Response(200, json={"team_id": "team-1"})}
        )
        with LiteLLMClient("http://gateway", "sk-master", transport=transport) as client:
            team_id = client.ensure_team(team_id=None, alias="beework:t:production", models=[])
        self.assertEqual(team_id, "team-1")
        # An empty list would mean "all models" in LiteLLM.
        self.assertEqual(json.loads(transport.requests[0].content)["models"], [NO_MODELS_ALIAS])

    def test_gateway_errors_are_reported_without_leaking_keys(self) -> None:
        transport = RecordingTransport(
            {
                ("POST", "/chat/completions"): httpx.Response(
                    401, json={"error": {"message": "Invalid proxy server token passed"}}
                )
            }
        )
        with LiteLLMClient("http://gateway", "sk-master", transport=transport) as client:
            with self.assertRaises(GatewayError) as raised:
                client.chat_completion(
                    api_key="sk-tenant", model="bw-x", messages=[{"role": "user", "content": "hi"}]
                )
        self.assertIn("401", str(raised.exception))
        self.assertNotIn("sk-tenant", str(raised.exception))
        self.assertEqual(transport.requests[0].headers["Authorization"], "Bearer sk-tenant")


    def test_missing_credentials_prevent_client_creation(self) -> None:
        for url, key in [("", "test-key"), ("https://gateway.example", "")]:
            with self.subTest(url=url), self.assertRaises(GatewayError) as raised:
                LiteLLMClient(url, key)
            self.assertIsNone(raised.exception.status_code)

    def test_connection_failure_excludes_transport_details(self) -> None:
        def disconnect(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("internal gateway hostname", request=request)

        with (
            LiteLLMClient("https://gateway.example", "test-key", transport=httpx.MockTransport(disconnect)) as client,
            self.assertRaises(GatewayError) as raised,
        ):
            client.health()

        self.assertIsNone(raised.exception.status_code)
        self.assertIn("ConnectError", str(raised.exception))
        self.assertNotIn("internal gateway hostname", str(raised.exception))

    def test_fallback_creation_and_removal_use_general_router_rules(self) -> None:
        transport = RecordingTransport({
            ("POST", "/fallback"): httpx.Response(204),
            ("DELETE", "/fallback/bw-primary"): httpx.Response(404, text="rule absent"),
        })
        with LiteLLMClient("https://gateway.example", "test-key", transport=transport) as client:
            client.set_fallback("bw-primary", ["bw-first", "bw-second"])
            client.clear_fallback("bw-primary")

        create, delete = transport.requests
        self.assertEqual(json.loads(create.content), {
            "model": "bw-primary", "fallback_models": ["bw-first", "bw-second"], "fallback_type": "general",
        })
        self.assertEqual(dict(delete.url.params), {"fallback_type": "general"})

    def test_fallback_removal_propagates_gateway_failures(self) -> None:
        transport = RecordingTransport({
            ("DELETE", "/fallback/bw-primary"): httpx.Response(503, text="upstream unavailable"),
        })
        with (
            LiteLLMClient("https://gateway.example", "test-key", transport=transport) as client,
            self.assertRaises(GatewayError) as raised,
        ):
            client.clear_fallback("bw-primary")

        self.assertEqual(raised.exception.status_code, 503)

    def test_existing_team_updates_its_allowlist_in_place(self) -> None:
        transport = RecordingTransport({("POST", "/team/update"): httpx.Response(204)})
        with LiteLLMClient("https://gateway.example", "test-key", transport=transport) as client:
            self.assertEqual(client.ensure_team(team_id="team-1", alias="tenant:production", models=["bw-model"]), "team-1")

        request, = transport.requests
        self.assertEqual(json.loads(request.content), {"team_id": "team-1", "models": ["bw-model"]})

    def test_team_lookup_recognizes_missing_teams_and_propagates_outages(self) -> None:
        for status, exists in [(200, True), (400, False), (404, False), (503, None)]:
            with self.subTest(status=status):
                transport = RecordingTransport({
                    ("GET", "/team/info"): httpx.Response(status, json={"team_id": "team-1"}),
                })
                with LiteLLMClient("https://gateway.example", "test-key", transport=transport) as client:
                    if exists is None:
                        with self.assertRaises(GatewayError) as raised:
                            client.team_exists("team-1")
                        self.assertEqual(raised.exception.status_code, status)
                    else:
                        self.assertIs(client.team_exists("team-1"), exists)
                request, = transport.requests
                self.assertEqual(dict(request.url.params), {"team_id": "team-1"})

    def test_key_lookup_distinguishes_blocked_missing_and_gateway_failure(self) -> None:
        cases = [
            (200, {"data": [{"id": "bw-model"}]}, True),
            (403, {"error": {"message": "Key is blocked"}}, True),
            (401, {"error": "Unknown key"}, False),
            (403, {"detail": "Key denied"}, False),
            (404, {"detail": "Key not found"}, False),
            (503, {"error": "Unavailable"}, None),
        ]
        for status, body, exists in cases:
            with self.subTest(status=status, body=body):
                transport = RecordingTransport({("GET", "/v1/models"): httpx.Response(status, json=body)})
                with LiteLLMClient("https://gateway.example", "test-key", transport=transport) as client:
                    if exists is None:
                        with self.assertRaises(GatewayError) as raised:
                            client.key_works("test-virtual-key")
                        self.assertEqual(raised.exception.status_code, status)
                    else:
                        self.assertIs(client.key_works("test-virtual-key"), exists)
                request, = transport.requests
                self.assertEqual(request.headers["Authorization"], "Bearer test-virtual-key")

    def test_virtual_key_lifecycle_uses_the_same_team_and_key(self) -> None:
        transport = RecordingTransport({
            ("POST", "/key/generate"): httpx.Response(200, json={"key": "test-virtual-key"}),
            ("POST", "/key/block"): httpx.Response(204),
            ("POST", "/key/unblock"): httpx.Response(204),
        })
        with LiteLLMClient("https://gateway.example", "test-key", transport=transport) as client:
            key = client.generate_key(team_id="team-1", alias="tenant:production")
            client.block_key(key)
            client.unblock_key(key)

        self.assertEqual(key, "test-virtual-key")
        self.assertEqual(
            [(request.url.path, json.loads(request.content)) for request in transport.requests],
            [
                ("/key/generate", {"team_id": "team-1", "key_alias": "tenant:production", "metadata": {"source": "beework"}}),
                ("/key/block", {"key": "test-virtual-key"}),
                ("/key/unblock", {"key": "test-virtual-key"}),
            ],
        )


class RAGFlowClientTests(unittest.TestCase):
    def test_application_error_code_is_raised_even_with_http_200(self) -> None:
        transport = RecordingTransport(
            {("POST", "/api/v1/datasets"): httpx.Response(200, json={"code": 102, "message": "Duplicated name"})}
        )
        with RAGFlowClient("http://ragflow", "rag-key", transport=transport) as client:
            with self.assertRaises(KnowledgeEngineError):
                client.create_dataset(name="kb")

    def test_retrieval_maps_chunks_with_source_location(self) -> None:
        transport = RecordingTransport(
            {
                ("POST", "/api/v1/retrieval"): httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "chunks": [
                                {
                                    "id": "c1",
                                    "document_id": "d1",
                                    "document_keyword": "manual.pdf",
                                    "content": "退货需在 7 天内申请",
                                    "similarity": 0.82,
                                }
                            ]
                        },
                    },
                )
            }
        )
        with RAGFlowClient("http://ragflow", "rag-key", transport=transport) as client:
            chunks = client.retrieve(question="怎么退货", dataset_ids=["ds1"])
        self.assertEqual(chunks[0]["document_name"], "manual.pdf")
        self.assertEqual(chunks[0]["chunk_id"], "c1")
        body = json.loads(transport.requests[0].content)
        self.assertEqual(body["dataset_ids"], ["ds1"])
        self.assertEqual(transport.requests[0].headers["Authorization"], "Bearer rag-key")


if __name__ == "__main__":
    unittest.main()
