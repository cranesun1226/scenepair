from django.test import TestCase

from .models import LegalDocumentRevision


class PublicContactTests(TestCase):
    def test_historical_private_contact_is_redacted_without_mutating_audit_record(self):
        content = {
            "version": "synthetic-old",
            "hash": "historical-hash",
            "body": ["문의: support@example.com / 010-1234-5678."],
        }
        row = LegalDocumentRevision.objects.create(
            document="privacy",
            version=content["version"],
            content_hash=content["hash"],
            content=content,
        )
        response = self.client.get("/api/legal/documents/privacy/synthetic-old/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "010-1234-5678")
        self.assertContains(response, "support@example.com")
        row.refresh_from_db()
        self.assertEqual(row.content, content)
        self.assertEqual(row.content_hash, "historical-hash")

    def test_current_public_operator_uses_email_without_phone(self):
        response = self.client.get("/api/legal/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("phone", response.json()["operator"])
