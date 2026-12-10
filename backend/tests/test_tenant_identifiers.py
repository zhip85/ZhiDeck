"""T-100: public DNS labels cannot occupy platform endpoints."""

import unittest

from zhideck.tenant_identifiers import RESERVED_SUBDOMAINS, validate_subdomain


class TenantIdentifierTests(unittest.TestCase):
    def test_platform_routes_cannot_be_used_as_tenant_subdomains(self):
        for value in RESERVED_SUBDOMAINS:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_subdomain(value)

    def test_dns_labels_reject_invalid_or_overlong_identifiers(self):
        for value in ("ab", "-acme", "acme-", "Acme", "acme.com", "a_b", "a" * 64, "北风", " acme"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_subdomain(value)
        for value in ("acme", "north-wind", "123", "a" * 63):
            self.assertEqual(validate_subdomain(value), value)
