"""T-197 employee capability-card endpoint, including FX-WP-CARD-1."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import beework.api  # noqa: F401  (initialize API before schema imports)
import test_portal_chat
from beework.api import portal_main
from beework.models.portal import PortalApp
from beework.schemas.portal_main import CloudCapabilityCard, LocalCapabilityCard

URL = "/api/v1/portal/me/capability-cards"


class PortalMainTests(test_portal_chat.PortalChatTests):
    def test_fx_wp_card_1(self):
        fixture = json.loads((Path(__file__).parent / "fixtures" / "FX-WP-CARD-1.json").read_text())
        models = {"cloud": CloudCapabilityCard, "local": LocalCapabilityCard}
        candidates = [(row["rank"], models[row["card"]["execution"]].model_validate(row["card"])) for row in fixture["candidates"]]
        headers = self.emp()
        with patch.object(portal_main, "scenario_candidates", return_value=candidates):
            reply = self.client.get(URL, headers=headers)
        self.assertEqual(reply.status_code, 200, reply.text)
        by_id = {row["card"]["id"]: row["card"] for row in fixture["candidates"]}
        self.assertEqual(reply.json()["items"], [by_id[identifier] for identifier in fixture["expected_order"]])

    def test_cards_only_include_apps_available_to_the_portal_employee(self):
        headers = self.emp()
        reply = self.client.get(URL, headers=headers)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual([card["app_id"] for card in reply.json()["items"]], [self.app_id])
        with self.session_factory.begin() as db:
            db.get(PortalApp, UUID(self.app_id)).audience = "admins"
        self.assertEqual(self.client.get(URL, headers=headers).json()["items"], [])
        foreign = self.login("empforeign", tenant=self.ids["other"])
        self.assertEqual(self.client.get(URL, headers=foreign).json()["items"], [])


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(PortalMainTests(name) for name in (
        "test_fx_wp_card_1", "test_cards_only_include_apps_available_to_the_portal_employee",
    ))
