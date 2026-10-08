"""Fast synthetic fixtures must never change the production password policy."""

from django.conf import global_settings
from django.contrib.auth.hashers import check_password, identify_hasher, make_password
from django.test import SimpleTestCase, override_settings

from config import settings as production_settings
from config.test_settings import PASSWORD_HASHERS, PRODUCTION_PASSWORD_HASHERS


class PasswordConfigurationTests(SimpleTestCase):
    @override_settings(PASSWORD_HASHERS=PASSWORD_HASHERS)
    def test_synthetic_passwords_keep_login_semantics_with_fast_hashing(self):
        encoded = make_password("synthetic-only-password")
        self.assertEqual(identify_hasher(encoded).algorithm, "md5")
        self.assertTrue(check_password("synthetic-only-password", encoded))
        self.assertFalse(check_password("wrong-password", encoded))

    @override_settings(PASSWORD_HASHERS=PRODUCTION_PASSWORD_HASHERS)
    def test_production_hash_and_password_checks_are_still_exercised(self):
        encoded = make_password("synthetic-only-password")
        self.assertEqual(identify_hasher(encoded).algorithm, "pbkdf2_sha256")
        self.assertTrue(check_password("synthetic-only-password", encoded))
        self.assertFalse(check_password("wrong-password", encoded))

    def test_production_configuration_does_not_enable_the_test_hasher(self):
        hashers = getattr(production_settings, "PASSWORD_HASHERS", global_settings.PASSWORD_HASHERS)
        self.assertNotIn("django.contrib.auth.hashers.MD5PasswordHasher", hashers)
        self.assertEqual(tuple(hashers), PRODUCTION_PASSWORD_HASHERS)
