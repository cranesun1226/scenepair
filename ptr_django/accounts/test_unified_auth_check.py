from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from matching.models import BusinessAccount

from .models import EmailIdentity, KakaoIdentity


class UnifiedAuthCheckTests(TestCase):
    def command(self, *args):
        output = StringIO()
        call_command("unified_auth_check", *args, stdout=output)
        return output.getvalue().strip()

    @override_settings(UNIFIED_AUTH_ENABLED=False)
    def test_empty_database_can_keep_legacy_authentication(self):
        self.assertEqual(self.command("--state"), "empty")
        self.assertEqual(self.command(), "unified-auth-ready-v1")
        with self.assertRaises(CommandError):
            self.command("--compatible")

    @override_settings(UNIFIED_AUTH_ENABLED=False)
    def test_email_identity_blocks_disabling_authentication(self):
        user = get_user_model().objects.create_user(username="synthetic-email")
        EmailIdentity.objects.create(user=user, email="synthetic@example.com")
        self.assertEqual(self.command("--state"), "required")
        with self.assertRaises(CommandError):
            self.command()
        with override_settings(UNIFIED_AUTH_ENABLED=True):
            self.assertEqual(self.command(), "unified-auth-ready-v1")
            self.assertEqual(self.command("--compatible"), "unified-auth-v1")

    @override_settings(UNIFIED_AUTH_ENABLED=False)
    def test_business_kakao_identity_requires_compatible_authentication(self):
        user = get_user_model().objects.create_user(username="synthetic-business")
        BusinessAccount.objects.create(user=user)
        KakaoIdentity.objects.create(user=user, subject_hash="synthetic-subject")
        self.assertEqual(self.command("--state"), "required")
        with self.assertRaises(CommandError):
            self.command()
