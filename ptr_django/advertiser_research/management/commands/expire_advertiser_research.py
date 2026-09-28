from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from advertiser_research.models import BrandSuggestion, EvidenceContext, VideoSnapshot
from matching.models import AdvertisingCandidate, CompanyAdvertisingEvidence


class Command(BaseCommand):
    help = "외부 호출 없이 30일이 지난 YouTube API 사본을 삭제합니다. 독립 기업 자료와 검수 업무 기록은 보존합니다."

    @transaction.atomic
    def handle(self, *args, **options):
        now = timezone.now()
        cutoff = now - timedelta(days=30)
        ids = set(
            VideoSnapshot.objects.filter(expires_at__lte=now).values_list("candidate_id", flat=True)
        )
        ids.update(
            AdvertisingCandidate.objects.filter(collected_at__lte=cutoff).values_list(
                "pk", flat=True
            )
        )
        candidates = list(
            AdvertisingCandidate.objects.filter(pk__in=ids).select_for_update().order_by("pk")
        )
        for candidate in candidates:
            candidate.title, candidate.channel_name, candidate.published_on = "", "", None
            candidate.excerpt, candidate.estimated_advertisers = "", ""
            candidate.save(
                update_fields=[
                    "title",
                    "channel_name",
                    "published_on",
                    "excerpt",
                    "estimated_advertisers",
                ]
            )
            VideoSnapshot.objects.filter(candidate=candidate).update(
                payload={}, channel_id="", paid_promotion=None, available=False, changed=True
            )
            for suggestion in BrandSuggestion.objects.filter(
                candidate=candidate
            ).select_for_update():
                proposed = dict(suggestion.proposed)
                # 기업 공식 자료는 별도 출처다. API에서 자동 발췌한 근거만 제거한다.
                proposed.pop("evidence", None)
                proposed.pop("brand", None)
                proposed.pop("kind", None)
                suggestion.proposed = proposed
                if not suggestion.reviewed_at:
                    suggestion.brand, suggestion.kind, suggestion.status = (
                        "",
                        "UNKNOWN",
                        "NEEDS_VIDEO",
                    )
                if suggestion.status == "CONFIRMED":
                    suggestion.recheck_required = True
                suggestion.save()
        stale = EvidenceContext.objects.filter(api_metadata_expires_at__lte=now)
        evidence_ids = list(stale.values_list("evidence_id", flat=True))
        CompanyAdvertisingEvidence.objects.filter(
            Q(candidate_id__in=ids) | Q(pk__in=evidence_ids)
        ).update(title="", channel_name="", published_on=None)
        stale.update(api_metadata_expires_at=None)
        self.stdout.write(f"YouTube 원문 만료 처리: 영상 {len(candidates)}건")
