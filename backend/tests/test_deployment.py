import unittest

from pydantic import ValidationError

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


if __name__ == "__main__":
    unittest.main()
