import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from pydantic import ValidationError

from beework.bootstrap_production import bootstrap_platform_admin
from beework.config import Settings


class ProductionSettingsTests(unittest.TestCase):
    def values(self) -> dict[str, object]:
        return {
            "environment": "production",
            "auth_secret": "a" * 32,
            "model_credentials_secret": "m" * 32,
            "auth_cookie_secure": True,
            "app_origin": "https://beework.example.com",
            "bootstrap_platform_admin_password": "strong-initial-password",
        }

    def test_production_settings_accept_secure_values(self) -> None:
        settings = Settings(**self.values())
        self.assertEqual(settings.environment, "production")

    def test_production_rejects_the_development_platform_password(self) -> None:
        values = self.values() | {"bootstrap_platform_admin_password": "BeeWork-Platform-2026!"}
        with self.assertRaises(ValidationError):
            Settings(**values)

    def test_production_rejects_a_short_platform_password(self) -> None:
        values = self.values() | {"bootstrap_platform_admin_password": "too-short"}
        with self.assertRaises(ValidationError):
            Settings(**values)

    def test_production_rejects_example_placeholders(self) -> None:
        secret_fields = (
            "auth_secret",
            "model_credentials_secret",
            "bootstrap_platform_admin_password",
            "litellm_master_key",
            "metrics_token",
        )
        for field in secret_fields:
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Settings(**(self.values() | {field: "CHANGE_ME_AT_LEAST_32_RANDOM_CHARACTERS"}))


class ProductionBootstrapTests(unittest.TestCase):
    @patch("beework.bootstrap_production.SessionLocal")
    def test_existing_non_platform_user_is_not_elevated(self, session_local: MagicMock) -> None:
        user = SimpleNamespace(is_platform_admin=False)
        db = session_local.begin.return_value.__enter__.return_value
        db.scalar.return_value = user

        with self.assertRaisesRegex(RuntimeError, "refusing to grant"):
            bootstrap_platform_admin()

        self.assertFalse(user.is_platform_admin)

    @patch("beework.bootstrap_production.SessionLocal")
    def test_existing_platform_admin_is_idempotent(self, session_local: MagicMock) -> None:
        user = SimpleNamespace(is_platform_admin=True)
        db = session_local.begin.return_value.__enter__.return_value
        db.scalar.return_value = user

        bootstrap_platform_admin()

        db.add.assert_not_called()


if __name__ == "__main__":
    unittest.main()
