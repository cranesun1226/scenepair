"""Relevant normal ORM mutations invalidate official publication, including Admin inlines.

No raw/update bypass is offered to operators. Old deployment slots must remain frozen
until the protected rollback release understands these guards.
"""

from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver

from matching.models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    OperationLog,
)

from .models import OfficialSourceCandidate
from .official_sources import demote, validate_official_publication


@receiver(post_save, sender=CompanyDirectoryEntry)
@receiver(post_save, sender=CompanyAdvertisingEvidence)
@receiver(post_delete, sender=CompanyAdvertisingEvidence)
@receiver(post_save, sender=CompanyDirectoryLogo)
@receiver(post_delete, sender=CompanyDirectoryLogo)
def recheck_official_publication(sender, instance, raw=False, **kwargs):
    if raw:
        return
    entry_id = instance.pk if sender is CompanyDirectoryEntry else instance.entry_id
    # Ignore all existing brands and their publication behavior.
    if not OfficialSourceCandidate.objects.filter(company_id=entry_id).exists():
        return
    with transaction.atomic():
        entry = (
            CompanyDirectoryEntry.objects.select_for_update()
            .filter(pk=entry_id, status="PUBLISHED")
            .first()
        )
        if entry is None:
            return
        try:
            validate_official_publication(entry)
        except ValidationError:
            demote(
                entry,
                "기업 내용·근거·로고 변경으로 공식 자료 승인과 불일치",
                getattr(instance, "updated_by", None),
            )
            if sender is CompanyDirectoryEntry:
                instance.status = entry.status


@receiver(post_save, sender=CompanyAdvertisingEvidence)
@receiver(pre_delete, sender=CompanyAdvertisingEvidence)
def preserve_known_mixed_origin(sender, instance, raw=False, **kwargs):
    if raw or not OfficialSourceCandidate.objects.filter(company_id=instance.entry_id).exists():
        return
    host = (urlsplit(instance.url).hostname or "").lower().rstrip(".")
    if (
        instance.candidate_id
        or instance.source == "YOUTUBE"
        or any(
            host == domain or host.endswith("." + domain)
            for domain in ("youtube.com", "youtu.be", "youtube-nocookie.com")
        )
    ):
        OperationLog.objects.get_or_create(
            directory_entry_id=instance.entry_id, action="YouTube 광고 근거 출처 보존"
        )
