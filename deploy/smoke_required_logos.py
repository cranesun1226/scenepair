"""Isolated commit-time mandatory-logo smoke; no real brands or permission claim."""
import io
import os

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction

from matching.logo_integrity import validate_stored_logo
from matching.models import BusinessAccount, BusinessLogo, CompanyDirectoryEntry, CompanyDirectoryLogo
from matching.test_factories import synthetic_logo_content

assert os.environ["SMOKE_PROJECT"].startswith("porturun-smoke-")
output = io.StringIO()
call_command("advertiser_logo_check", schema_compatible=True, stdout=output)
assert output.getvalue().strip() == "advertiser-logo-schema-v1"
user = get_user_model().objects.create_user(username="smoke-logo-boundary")
business = BusinessAccount.objects.create(user=user)
entry = CompanyDirectoryEntry.objects.create(name="격리 로고 관문 기업", website="https://logo-boundary.example.test")


def rejects(action):
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return
    raise AssertionError("Logo DB boundary accepted an invalid final state")


rejects(lambda: BusinessAccount.objects.filter(pk=business.pk).update(status="WAITLIST"))
rejects(lambda: CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="PUBLISHED"))
content = synthetic_logo_content()
with transaction.atomic():
    BusinessAccount.objects.filter(pk=business.pk).update(status="WAITLIST")
    BusinessLogo.objects.create(business=business, content=content)
    CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="PUBLISHED")
    CompanyDirectoryLogo.objects.create(entry=entry, content=content)
rejects(lambda: BusinessLogo.objects.filter(business=business).delete())
rejects(lambda: CompanyDirectoryLogo.objects.filter(entry=entry).delete())
rejects(lambda: BusinessLogo.objects.filter(business=business).update(content=b"RIFFxxxxWEBPbroken"))
assert validate_stored_logo(BusinessLogo.objects.get(business=business).content)
with transaction.atomic():
    CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="DRAFT")
    CompanyDirectoryLogo.objects.filter(entry=entry).delete()
rejects(lambda: CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="PUBLISHED"))
with transaction.atomic():
    # These temporary rows must not alter the release's original preservation census.
    user.is_active = False
    user.save(update_fields=["is_active"])
    user.delete()
    entry.delete()
print("advertiser-logo-db-boundaries-clear")
