"""Commit-time logo boundaries; no real brands, assets or production writes."""
import io
import json
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import Client, TransactionTestCase
from django.utils import timezone
from PIL import Image

from .logo_integrity import owner_upload, validate_stored_logo
from .logos import normalize_logo
from .models import BusinessAccount, BusinessLogo, CompanyDirectoryEntry, CompanyDirectoryLogo


def image_upload(content_type="image/png", transparent=False):
    output = io.BytesIO()
    Image.new("RGBA", (32, 16), (0, 0, 0, 0) if transparent else (20, 90, 170, 255)).save(output, "PNG")
    return SimpleUploadedFile("synthetic.png", output.getvalue(), content_type=content_type)


@skipUnless(connection.vendor == "postgresql", "Deferred constraints require PostgreSQL")
class RequiredLogoTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="logo-boundary")
        self.business = BusinessAccount.objects.create(user=self.user)
        self.entry = CompanyDirectoryEntry.objects.create(name="Synthetic fixture", website="https://fixture.example.test")
        self.content = normalize_logo(image_upload())

    def test_placeholder_and_research_draft_valid(self):
        self.assertTrue(self.business.logo_required)
        self.assertTrue(self.entry.logo_required)

    def test_completed_application_rejects_bulk_bypass(self):
        for update in [{"status": "WAITLIST"}, {"consented_at": timezone.now()}, {"started_at": timezone.now()}]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                BusinessAccount.objects.filter(pk=self.business.pk).update(**update)

    def test_publication_rejects_bulk_bypass(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(status="PUBLISHED")

    def test_no_new_or_downgraded_legacy_exemption(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessAccount.objects.filter(pk=self.business.pk).update(logo_required=False)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyDirectoryEntry.objects.create(name="illegal exemption", logo_required=False)

    def test_parent_before_logo_atomic_completion(self):
        with transaction.atomic():
            BusinessAccount.objects.filter(pk=self.business.pk).update(status="WAITLIST")
            BusinessLogo.objects.create(business=self.business, content=self.content)
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(status="PUBLISHED")
            CompanyDirectoryLogo.objects.create(entry=self.entry, content=self.content)
        self.assertEqual(BusinessLogo.objects.get().content_sha256, validate_stored_logo(self.content))

    def complete(self):
        with transaction.atomic():
            BusinessLogo.objects.create(business=self.business, content=self.content)
            CompanyDirectoryLogo.objects.create(entry=self.entry, content=self.content)
            BusinessAccount.objects.filter(pk=self.business.pk).update(status="WAITLIST")
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(status="PUBLISHED")

    def test_last_delete_rejected_for_business_and_directory(self):
        self.complete()
        for model in [BusinessLogo, CompanyDirectoryLogo]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.all().delete()
            self.assertEqual(model.objects.count(), 1)

    def test_atomic_replacement_and_failed_upload_preserve_original(self):
        self.complete()
        original = BusinessLogo.objects.get().content_sha256
        with self.assertRaises(ValidationError), transaction.atomic():
            logo = BusinessLogo.objects.get()
            logo.content = b"corrupt"
            logo.save()
        self.assertEqual(BusinessLogo.objects.get().content_sha256, original)
        with transaction.atomic():
            BusinessLogo.objects.all().delete()
            BusinessLogo.objects.create(business=self.business, content=self.content)

    def test_direct_content_update_cannot_reuse_validation_digest(self):
        self.complete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessLogo.objects.update(content=b"RIFFxxxxWEBPbroken")

    def test_mime_corrupt_empty_oversize_and_transparent_rejected(self):
        for upload in [image_upload("image/jpeg"), image_upload("text/plain"), image_upload(transparent=True),
                       SimpleUploadedFile("empty.png", b"", "image/png"),
                       SimpleUploadedFile("bad.png", b"broken", "image/png"),
                       SimpleUploadedFile("large.png", b"x" * (2097152 + 1), "image/png")]:
            with self.assertRaises(ValidationError):
                normalize_logo(upload)

    def test_owner_permission_not_inferred(self):
        from django.test import RequestFactory
        request = RequestFactory().post("/", {"file": image_upload()})
        with self.assertRaises(ValidationError):
            owner_upload(request, {"logo_authority_confirmed": False})
        self.assertTrue(owner_upload(request, {"logo_authority_confirmed": True}))

    def test_withdrawal_final_incomplete_hidden_state_permitted(self):
        self.complete()
        with transaction.atomic():
            BusinessLogo.objects.all().delete()
            CompanyDirectoryLogo.objects.all().delete()
            BusinessAccount.objects.filter(pk=self.business.pk).update(status="UNVERIFIED", consented_at=None)
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(status="HIDDEN")
        self.assertFalse(BusinessLogo.objects.exists())

    def test_delete_endpoint_friendly_rejection(self):
        self.complete()
        from compliance.test_factories import member
        member(self.user)
        client = Client(HTTP_HOST="localhost:3200")
        client.force_login(self.user)
        client.cookies["porturun_business_session"] = client.cookies[settings.SESSION_COOKIE_NAME].value
        response = client.post("/api/business/profile/logo/delete/", json.dumps({}), content_type="application/json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(BusinessLogo.objects.count(), 1)
