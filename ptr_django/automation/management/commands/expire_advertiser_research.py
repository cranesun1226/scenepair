from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from automation.models import (
    AutomaticBrand,
    AutomaticEvidence,
    AutomaticObservation,
    BrandSuggestion,
    EvidenceContext,
    VideoSnapshot,
)
from matching.models import AdvertisingCandidate, CompanyAdvertisingEvidence, CompanyDirectoryEntry


class Command(BaseCommand):
    help = "외부 호출 없이 30일이 지난 YouTube API 사본을 삭제합니다. 독립 기업 자료와 검수 업무 기록은 보존합니다."

    @transaction.atomic
    def handle(self, *args, **options):
        now = timezone.now()
        cutoff = now - timedelta(days=30)
        ids = set(
            VideoSnapshot.objects.filter(expires_at__lte=now)
            .exclude(payload={})
            .values_list("candidate_id", flat=True)
        )
        ids.update(
            AdvertisingCandidate.objects.filter(collected_at__lte=cutoff)
            .exclude(
                title="", channel_name="", published_on=None, excerpt="", estimated_advertisers=""
            )
            .values_list("pk", flat=True)
        )
        candidates = list(
            AdvertisingCandidate.objects.filter(pk__in=ids).select_for_update().order_by("video_id")
        )
        expired_ids = set()
        for candidate in candidates:
            # 가져오기와 같은 순서로 잠근 뒤 만료를 재확인한다. 잠금을 기다리는
            # 사이 새 API 사본이 들어왔다면 갱신한 영상 정보를 지우지 않는다.
            if (
                candidate.collected_at
                and candidate.collected_at > cutoff
                and not VideoSnapshot.objects.filter(
                    candidate=candidate, expires_at__lte=now
                ).exists()
            ):
                continue
            expired_ids.add(candidate.pk)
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
                suggestion.revision += 1
                suggestion.save()
        stale = EvidenceContext.objects.filter(api_metadata_expires_at__lte=now)
        evidence_ids = list(stale.values_list("evidence_id", flat=True))
        CompanyAdvertisingEvidence.objects.filter(
            Q(candidate_id__in=expired_ids) | Q(pk__in=evidence_ids)
        ).update(title="", channel_name="", published_on=None)
        stale.update(api_metadata_expires_at=None)
        AutomaticObservation.objects.filter(expires_at__lte=now).update(payload={})
        AutomaticEvidence.objects.filter(expires_at__lte=now).update(
            active=False,
            excerpt="",
            product="",
            source_field="",
            source_links=[],
            promoted_names=[],
            keywords=[],
        )
        AutomaticBrand.objects.filter(expires_at__lte=now).update(payload={}, logo=b"")
        AutomaticBrand.objects.filter(
            Q(company__origin="YOUTUBE") | Q(identity_key=F("company__observed_identity_key")),
            expires_at__lte=now,
        ).update(brand="")
        # API에서 얻은 이름도 새 원문 없이 영구 보관하지 않는다. 거래·감사 ID와
        # 비가역 안내 범위 digest는 남겨 다음 유효한 관측을 같은 프로필에 연결한다.
        CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").exclude(
            automatic_brands__expires_at__gt=now
        ).update(name="영상 광고주 확인 필요", description="", products="")
        from matching.directory_services import require_directory_manager
        from matching.legacy_automatic_profiles import retire_legacy_automatic_profiles

        actor = (
            get_user_model()
            .objects.filter(pk=settings.ADVERTISER_AUTOMATIC_ACTOR_ID, is_active=True)
            .first()
        )
        if actor is not None:
            try:
                require_directory_manager(actor)
            except PermissionDenied:
                actor = None
        retired = retire_legacy_automatic_profiles(actor)
        if actor is None:
            self.stdout.write(
                "이전 자동 프로필: 운영 권한 없음 · 공개 응답 보호 및 비개인 출처만 보존"
            )
        self.stdout.write(
            f"YouTube 원문 만료 처리: 영상 {len(expired_ids)}건 · 이전 자동 프로필 종료 {retired}건"
        )
