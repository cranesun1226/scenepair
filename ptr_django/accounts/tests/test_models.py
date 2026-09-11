import hashlib

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts.models import AccountProfile, ConsentDocument, SocialIdentity


class AccountModelTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("adv_test")

    def test_user_has_only_one_kakao_identity(self):
        SocialIdentity.objects.create(
            user=self.user, provider_app_id="app", provider_subject="100"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            SocialIdentity.objects.create(
                user=self.user, provider_app_id="other-app", provider_subject="200"
            )

    def test_provider_identity_is_globally_unique(self):
        SocialIdentity.objects.create(
            user=self.user, provider_app_id="app", provider_subject="100"
        )
        other = get_user_model().objects.create_user("adv_other")
        with self.assertRaises(IntegrityError), transaction.atomic():
            SocialIdentity.objects.create(
                user=other, provider_app_id="app", provider_subject="100"
            )

    def test_profile_defaults_to_pending_signup(self):
        profile = AccountProfile.objects.create(user=self.user)
        self.assertEqual(profile.status, AccountProfile.Status.PENDING_SIGNUP)
        self.assertEqual(profile.auth_version, 1)

    def test_seeded_consent_document_is_immutable(self):
        document = ConsentDocument.objects.get(
            key="service_terms",
            version="2026-09-11.v2",
        )
        self.assertEqual(document.body_sha256, hashlib.sha256(document.body.encode()).hexdigest())
        document.body = "바뀐 내용"
        with self.assertRaises(ValidationError):
            document.save()
