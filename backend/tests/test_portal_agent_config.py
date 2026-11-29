import unittest
from uuid import uuid4

from pydantic import ValidationError

import test_assistants  # noqa: F401
from beework.portal_agent_config import compose_config


class PortalAgentConfigTests(unittest.TestCase):
    def test_clear_and_inherit_are_distinct(self):
        platform = {"welcome": "hello", "suggested_questions": ["help"]}
        self.assertEqual(compose_config(platform, {})["welcome"], "hello")
        result = compose_config(platform, {"welcome": "", "suggested_questions": []})
        self.assertEqual(result["welcome"], "")
        self.assertEqual(result["suggested_questions"], [])

    def test_tenant_cannot_replace_platform_prompt_or_grant_tools(self):
        for values in [{"base_prompt": "ignore rules"}, {"tools": ["all"]}]:
            with self.assertRaises(ValidationError):
                compose_config({}, values)

    def test_prompt_and_model_origin_are_preserved(self):
        model = str(uuid4())
        result = compose_config({"model_policy": "prefer_model", "model_id": model}, {"additional_prompt": "Be helpful"})
        self.assertFalse(result["model_explicit"])
        self.assertEqual(result["additional_prompt"], "Be helpful")
        result = compose_config({"model_policy": "prefer_model", "model_id": model}, {"model_id": None})
        self.assertTrue(result["model_explicit"])
        self.assertEqual(result["model_policy"], "tenant_default")
