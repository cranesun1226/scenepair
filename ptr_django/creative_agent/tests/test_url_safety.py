import socket

from django.test import SimpleTestCase

from creative_agent.services.url_safety import UnsafeUrlError, resolve_public, sanitized_url


def resolver_for(*addresses):
    def resolve(host, port, type):
        return [(socket.AF_INET6 if ":" in address else socket.AF_INET, type, 6, "", (address, port)) for address in addresses]

    return resolve


class UrlSafetyTests(SimpleTestCase):
    def test_private_and_mixed_dns_answers_are_blocked(self):
        for addresses in [("127.0.0.1",), ("::1",), ("93.184.216.34", "10.0.0.1")]:
            with self.subTest(addresses=addresses), self.assertRaises(UnsafeUrlError):
                resolve_public("https://example.com/product", resolver=resolver_for(*addresses))

    def test_public_dns_answer_is_returned(self):
        _parts, host, port, addresses = resolve_public(
            "https://example.com/product", resolver=resolver_for("93.184.216.34")
        )
        self.assertEqual((host, port, addresses), ("example.com", 443, ["93.184.216.34"]))

    def test_sensitive_query_and_fragment_are_removed(self):
        value = sanitized_url("https://example.com/p?sku=1&access_token=secret#token")
        self.assertEqual(value, "https://example.com/p?sku=1")
