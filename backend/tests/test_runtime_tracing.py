import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from zhideck.config import settings
from zhideck.runtime.tracing import trace_run


class RuntimeTracingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.multiple(
            settings,
            langfuse_host="https://langfuse.example.test",
            langfuse_public_key="test-public",
            langfuse_secret_key="test-secret",
        ))
        self.sdk = self.enterContext(patch("langfuse.Langfuse"))
        self.attributes = self.enterContext(patch("langfuse.propagate_attributes"))
        self.callback = self.enterContext(patch("langfuse.langchain.CallbackHandler"))
        self.client = self.sdk.return_value
        self.root_span = self.client.start_as_current_observation.return_value
        self.attribute_context = self.attributes.return_value
        self.trace_id = "a" * 32
        self.trace_url = f"https://langfuse.example.test/traces/{self.trace_id}"
        self.sdk.create_trace_id.return_value = self.trace_id
        self.client.get_trace_url.return_value = self.trace_url

    def test_trace_wires_run_identity_metadata_and_child_span(self) -> None:
        run_id = uuid4()
        metadata = {"tenant_id": str(uuid4()), "conversation_id": str(uuid4()), "source": "portal"}
        child_span = MagicMock()
        self.client.start_as_current_observation.side_effect = [self.root_span, child_span]

        with trace_run(run_id, metadata=metadata) as handle:
            self.assertEqual((handle.trace_id, handle.trace_url), (self.trace_id, self.trace_url))
            self.assertEqual(handle.callbacks, [self.callback.return_value])
            self.callback.assert_called_once_with(public_key="test-public")
            self.sdk.create_trace_id.assert_called_once_with(seed=str(run_id))
            self.attributes.assert_called_once_with(
                session_id=metadata["conversation_id"], metadata=metadata,
                tags=["source:portal"], trace_name="assistant.run",
            )
            self.client.start_as_current_observation.assert_called_once_with(
                as_type="span", name="assistant.run", trace_context={"trace_id": self.trace_id},
            )
            self.attribute_context.__enter__.assert_called_once_with()
            self.root_span.__enter__.assert_called_once_with()
            with handle.span("retrieve"):
                child_span.__enter__.assert_called_once_with()
            self.client.start_as_current_observation.assert_called_with(as_type="span", name="oc.retrieve")
            handle.flush()
            self.client.flush.assert_called_once_with()

        self.root_span.__exit__.assert_called_once_with(None, None, None)
        self.attribute_context.__exit__.assert_called_once_with(None, None, None)

    def test_redaction_restores_outer_context_after_nested_trace(self) -> None:
        text = {"messages": ["outer value", "inner value", "public"]}
        with trace_run(
            uuid4(), metadata={}, redact=True, redactor=lambda value: value.replace("outer", "[masked]"),
        ):
            options = self.sdk.call_args.kwargs
            self.assertEqual(options["additional_headers"], {"x-langfuse-ingestion-version": "4"})
            mask = options["mask"]
            with trace_run(
                uuid4(), metadata={}, redact=True, redactor=lambda value: value.replace("inner", "[masked]"),
            ):
                self.assertEqual(mask(text), {"messages": ["outer value", "[masked] value", "public"]})
            self.assertEqual(mask(text), {"messages": ["[masked] value", "inner value", "public"]})

        self.assertEqual(mask(text), text)

    def test_failed_initialization_returns_noop_even_if_cleanup_raises(self) -> None:
        self.callback.side_effect = RuntimeError("callback unavailable")
        self.root_span.__exit__.side_effect = RuntimeError("span close failed")
        self.attribute_context.__exit__.side_effect = RuntimeError("attribute cleanup failed")

        with self.assertLogs("zhideck.runtime.tracing", level="WARNING") as logs:
            with trace_run(uuid4(), metadata={}) as handle:
                self.assertEqual(handle.callbacks, [])
                self.assertIsNone(handle.trace_id)
                self.assertIsNone(handle.trace_url)
                with handle.span("retrieve") as observation:
                    self.assertIsNone(observation)
                handle.flush()

        self.client.start_as_current_observation.assert_called_once()
        self.client.flush.assert_not_called()
        self.root_span.__exit__.assert_called_once_with(None, None, None)
        self.attribute_context.__exit__.assert_called_once_with(None, None, None)
        self.assertEqual(len(logs.records), 3)

    def test_export_and_close_failures_preserve_the_run_exception(self) -> None:
        self.client.flush.side_effect = RuntimeError("export unavailable")
        self.root_span.__exit__.side_effect = RuntimeError("span close failed")
        self.attribute_context.__exit__.side_effect = RuntimeError("attribute cleanup failed")

        with self.assertLogs("zhideck.runtime.tracing", level="WARNING") as logs:
            with self.assertRaisesRegex(ValueError, "run failed"):
                with trace_run(uuid4(), metadata={}, redact=True, redactor=str.upper) as handle:
                    mask = self.sdk.call_args.kwargs["mask"]
                    self.assertEqual(mask("private"), "PRIVATE")
                    handle.flush()
                    raise ValueError("run failed")

        self.client.flush.assert_called_once_with()
        self.root_span.__exit__.assert_called_once_with(None, None, None)
        self.attribute_context.__exit__.assert_called_once_with(None, None, None)
        self.assertEqual(mask("private"), "private")
        self.assertEqual(len(logs.records), 3)
