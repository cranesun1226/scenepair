"""Commit-time logo boundaries; no real brands, assets or production writes."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, close_old_connections, connection, transaction
from django.test import Client, TransactionTestCase
from django.utils import timezone
from PIL import Image

from .logo_integrity import owner_upload, validate_stored_logo
from .logos import normalize_logo
from .models import BusinessAccount, BusinessLogo, CompanyDirectoryEntry, CompanyDirectoryLogo


def image_upload(content_type="image/png", transparent=False):
    output = io.BytesIO()
    Image.new("RGBA", (32, 16), (0, 0, 0, 0) if transparent else (20, 90, 170, 255)).save(
        output, "PNG"
    )
    return SimpleUploadedFile("synthetic.png", output.getvalue(), content_type=content_type)


@skipUnless(connection.vendor == "postgresql", "Deferred constraints require PostgreSQL")
class RequiredLogoTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="logo-boundary")
        self.business = BusinessAccount.objects.create(user=self.user)
        self.entry = CompanyDirectoryEntry.objects.create(
            name="Synthetic fixture", website="https://fixture.example.test"
        )
        self.content = normalize_logo(image_upload())

    def test_placeholder_and_research_draft_valid(self):
        self.assertTrue(self.business.logo_required)
        self.assertTrue(self.entry.logo_required)

    def test_completed_application_rejects_bulk_bypass(self):
        for update in [
            {"status": "WAITLIST"},
            {"consented_at": timezone.now()},
            {"started_at": timezone.now()},
        ]:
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
        self.assertEqual(
            BusinessLogo.objects.get().content_sha256, validate_stored_logo(self.content)
        )

    def complete(self):
        with transaction.atomic():
            BusinessLogo.objects.create(business=self.business, content=self.content)
            CompanyDirectoryLogo.objects.create(entry=self.entry, content=self.content)
            BusinessAccount.objects.filter(pk=self.business.pk).update(status="WAITLIST")
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(
                status="PUBLISHED", linked_business=self.business
            )

    def test_last_delete_rejected_for_business_and_directory(self):
        self.complete()
        for model in [BusinessLogo, CompanyDirectoryLogo]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.all().delete()
            self.assertEqual(model.objects.count(), 1)

    def test_hidden_research_can_remove_logo_but_republication_requires_it(self):
        self.complete()
        with transaction.atomic():
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(status="DRAFT")
            CompanyDirectoryLogo.objects.all().delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(status="PUBLISHED")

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

    def test_mixed_raw_delete_and_model_replace_abort_preserves_logo(self):
        # Raw writes lock the tuple first; the model locks the parent first.
        # PostgreSQL may abort a deadlock victim. Both failures must preserve integrity.
        self.complete()
        row_locked, parent_locked = Event(), Event()
        logo = BusinessLogo.objects.get()

        def raw_delete():
            close_old_connections()
            try:
                try:
                    with transaction.atomic(), connection.cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout='8s'")
                        cursor.execute(
                            "SELECT id FROM matching_businesslogo WHERE id=%s FOR UPDATE", [logo.pk]
                        )
                        row_locked.set()
                        if not parent_locked.wait(5):
                            raise AssertionError("parent lock timeout")
                        cursor.execute("DELETE FROM matching_businesslogo WHERE id=%s", [logo.pk])
                    return "committed"
                except DatabaseError as error:
                    return error.__cause__.sqlstate
            finally:
                close_old_connections()

        def replace():
            close_old_connections()
            try:
                try:
                    with transaction.atomic(), connection.cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout='8s'")
                        BusinessAccount.objects.select_for_update().get(pk=self.business.pk)
                        parent_locked.set()
                        current = BusinessLogo.objects.get(pk=logo.pk)
                        current.save()
                    return "committed"
                except DatabaseError as error:
                    return error.__cause__.sqlstate
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            deleting = pool.submit(raw_delete)
            self.assertTrue(row_locked.wait(5))
            replacing = pool.submit(replace)
            results = [deleting.result(timeout=15), replacing.result(timeout=15)]
        self.assertIn("40P01", results)
        self.assertTrue(set(results).issubset({"committed", "40P01", "23514"}), results)
        self.assertEqual(
            validate_stored_logo(BusinessLogo.objects.get().content), logo.content_sha256
        )

    def test_mime_corrupt_empty_oversize_and_transparent_rejected(self):
        for upload in [
            image_upload("image/jpeg"),
            image_upload("text/plain"),
            image_upload(transparent=True),
            SimpleUploadedFile("empty.png", b"", "image/png"),
            SimpleUploadedFile("bad.png", b"broken", "image/png"),
            SimpleUploadedFile("large.png", b"x" * (2097152 + 1), "image/png"),
        ]:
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
            BusinessAccount.objects.filter(pk=self.business.pk).update(
                status="UNVERIFIED", consented_at=None
            )
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(status="HIDDEN")
            get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertFalse(BusinessLogo.objects.exists())

    def test_delete_endpoint_friendly_rejection(self):
        self.complete()
        from compliance.test_factories import member

        member(self.user)
        client = Client(HTTP_HOST="localhost:3200")
        client.force_login(self.user)
        client.cookies["porturun_business_session"] = client.cookies[
            settings.SESSION_COOKIE_NAME
        ].value
        response = client.post(
            "/api/business/profile/logo/delete/", json.dumps({}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(BusinessLogo.objects.count(), 1)

    def test_correct_digest_cannot_mint_decoder_seal(self):
        import hashlib

        self.complete()
        content = b"RIFFxxxxWEBPnot-an-image"
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessLogo.objects.update(
                content=content, content_sha256=hashlib.sha256(content).hexdigest()
            )

    def test_seal_bound_to_parent_and_version(self):
        import uuid

        self.complete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessLogo.objects.update(version=uuid.uuid4())
        stranger = get_user_model().objects.create_user(username="logo-stranger")
        other = BusinessAccount.objects.create(user=stranger)
        logo = BusinessLogo.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessLogo.objects.bulk_create(
                [
                    BusinessLogo(
                        business=other,
                        content=logo.content,
                        content_sha256=logo.content_sha256,
                        validation_seal=logo.validation_seal,
                        version=logo.version,
                    )
                ]
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessLogo.objects.filter(pk=logo.pk).update(business=other)

    def test_active_completion_reset_does_not_allow_last_delete(self):
        self.complete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessAccount.objects.filter(pk=self.business.pk).update(
                status="UNVERIFIED",
                consented_at=None,
                directory_registered_at=None,
                started_at=None,
                waitlist_requested_at=None,
                logo_registration_completed=False,
            )
            BusinessLogo.objects.all().delete()

    def test_actual_started_withdrawal_and_reactivation_boundary(self):
        from accounts.services import withdraw_user

        self.complete()
        BusinessAccount.objects.filter(pk=self.business.pk).update(started_at=timezone.now())
        withdraw_user(self.user.pk)
        self.assertFalse(BusinessLogo.objects.exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            get_user_model().objects.filter(pk=self.user.pk).update(is_active=True)

    def test_preapproval_owner_preview_and_unrelated_denial(self):
        from compliance.test_factories import member

        BusinessLogo.objects.create(business=self.business, content=self.content)
        member(self.user)
        client = Client(HTTP_HOST="localhost:3200")
        client.force_login(self.user)
        client.cookies["porturun_business_session"] = client.cookies[
            settings.SESSION_COOKIE_NAME
        ].value
        logo = BusinessLogo.objects.get()
        response = client.get(f"/api/business/logos/{logo.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.content, self.content)
        stranger = get_user_model().objects.create_user(username="preview-stranger")
        BusinessAccount.objects.create(user=stranger)
        member(stranger)
        other = Client(HTTP_HOST="localhost:3200")
        other.force_login(stranger)
        other.cookies["porturun_business_session"] = other.cookies[
            settings.SESSION_COOKIE_NAME
        ].value
        self.assertEqual(other.get(f"/api/business/logos/{logo.pk}/").status_code, 404)
