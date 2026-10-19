"""자체 채널 후보 영상의 LLM 재판정 절차.

1. --export: 광고주명과 채널명이 겹치는 활성 근거의 영상 ID를 JSON으로 내보낸다(읽기 전용).
2. 수집기가 현재 판정 프롬프트로 재판정한 결과를 --judgments로 받는다.
3. 기본 실행은 기존 근거와의 차이만 출력한다(저장 없음). --apply --actor-email로만 반영한다.
   반영은 기존 ingest 경로를 쓰므로 검증·감사·공개 규칙이 그대로 적용된다.
   원문이 보존 기간 밖이라 재판정하지 못한 영상의 겹치는 근거는 삭제하지 않고 보관(비활성)한다.
"""

import json
import re
import uuid
from collections import Counter, defaultdict

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from automation.automatic_services import default_job_options, ingest, lock_youtube_names
from automation.models import AutomaticEvidence, CollectionJob
from automation.youtube_advertiser_contract import (
    MODEL,
    VERSION,
    name_key,
    names_overlap,
)
from matching.directory_services import require_directory_manager
from matching.models import AdvertisingCandidate


class Command(BaseCommand):
    help = (
        "자체 채널 재판정: --export로 대상 영상을 내보내고, --judgments로 수집기 결과를 검토·반영한다. "
        "기본은 차이만 출력하며 --apply --actor-email로만 저장한다."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--export", action="store_true", help="대상 영상 ID를 JSON으로 출력한다."
        )
        parser.add_argument("--judgments", help="수집기 재판정 결과 JSON 경로.")
        parser.add_argument("--apply", action="store_true", help="차이를 실제로 반영한다.")
        parser.add_argument("--actor-email", default="", help="반영 작업을 기록할 관리자 이메일.")
        parser.add_argument("--top", type=int, default=20, help="출력할 광고주명 상위 개수.")

    def handle(self, *args, **options):
        if options["export"]:
            if options["apply"] or options["judgments"]:
                raise CommandError("--export는 --apply·--judgments와 함께 쓸 수 없습니다.")
            self.stdout.write(json.dumps(export_payload(), ensure_ascii=False))
            return
        if not options["judgments"]:
            raise CommandError("--export 또는 --judgments 중 하나가 필요합니다.")
        try:
            with open(options["judgments"], encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError) as exc:
            raise CommandError("재판정 결과 파일을 읽을 수 없습니다.") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("model") != MODEL
            or payload.get("version") != VERSION
        ):
            raise CommandError("재판정 모델·계약 버전이 현재 서버와 다릅니다.")
        results = payload.get("results")
        if not isinstance(results, list):
            raise CommandError("재판정 결과 형식을 확인해 주세요.")
        actor = self._actor(options["actor_email"])
        review = build_review(results, actor)
        self._report(review, options["top"], applied=options["apply"])
        if options["apply"]:
            counts = apply_review(results, actor)
            self.stdout.write(json.dumps(counts, ensure_ascii=False, sort_keys=True))

    def _actor(self, email):
        if not email:
            raise CommandError("실제 서버 규칙으로 차이를 검토하려면 --actor-email이 필요합니다.")
        user = get_user_model().objects.filter(email__iexact=email).first()
        if user is None:
            raise CommandError("관리자 계정을 찾을 수 없습니다.")
        require_directory_manager(user)
        return user

    def _report(self, review, top, *, applied):
        self.stdout.write(f"[{'저장' if applied else '차이 검토(저장 안 함)'}]")
        for key, count in sorted(review.summary.items()):
            self.stdout.write(f"  {key}: {count}")
        self.stdout.write(f"  제거 예정 기존 근거: {sum(review.removed.values())}")
        self.stdout.write(f"  새로 활성화될 근거: {sum(review.added.values())}")
        self.stdout.write(f"제거 예정 광고주명 상위 {top}:")
        for name, count in review.removed.most_common(top):
            self.stdout.write(f"  {name}: {count}")
        self.stdout.write(f"새로 활성화될 광고주명 상위 {top}:")
        for name, count in review.added.most_common(top):
            self.stdout.write(f"  {name}: {count}")


def export_payload():
    rows = AutomaticEvidence.objects.filter(
        active=True, brand__company__origin="YOUTUBE"
    ).values_list("candidate__video_id", "brand__brand", "candidate__channel_name")
    overlapping = [
        (video_id, brand) for video_id, brand, channel in rows if names_overlap(brand, channel)
    ]
    return {
        "generated_at": timezone.now().isoformat(),
        "model": MODEL,
        "version": VERSION,
        "video_ids": sorted({video_id for video_id, _ in overlapping}),
        "relations": len(overlapping),
    }


class Review:
    def __init__(self):
        self.summary = Counter()
        self.removed = Counter()
        self.added = Counter()


def _current_labels(video_ids):
    """영상별 현재 활성 광고주의 {정규화 키: 표시 이름}."""
    labels = defaultdict(dict)
    rows = AutomaticEvidence.objects.filter(
        candidate__video_id__in=list(video_ids), active=True
    ).values_list("candidate__video_id", "brand__company_id", "brand__brand")
    for video_id, company_id, brand in rows:
        labels[video_id][(company_id, name_key(brand))] = brand
    return labels


def validate_results(results):
    if not isinstance(results, list):
        raise CommandError("재판정 결과는 목록이어야 합니다.")
    seen = set()
    for result in results:
        if not isinstance(result, dict):
            raise CommandError("재판정 결과 항목이 올바르지 않습니다.")
        video_id = result.get("video_id")
        if (
            not isinstance(video_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)
            or video_id in seen
        ):
            raise CommandError("영상 ID가 올바르지 않거나 중복되었습니다.")
        seen.add(video_id)
        if result.get("status") not in {"ok", "no_record", "llm_error", "error"}:
            raise CommandError("재판정 상태가 올바르지 않습니다.")
        if result["status"] == "ok" and (
            not isinstance(result.get("record"), dict)
            or result["record"].get("video_id") != video_id
            or not isinstance(result.get("advertisers"), list)
        ):
            raise CommandError("재판정 원문의 영상 ID·광고주 목록이 올바르지 않습니다.")


def build_review(results, actor):
    """실제 ingest를 트랜잭션 안에서 미리 실행하고 모든 변경을 롤백한다."""
    validate_results(results)
    review = Review()
    video_ids = [r["video_id"] for r in results]
    for result in results:
        review.summary[f"status:{result['status']}"] += 1
    with transaction.atomic():
        _lock_results(results)
        current = _current_labels(video_ids)
        review.summary.update(apply_review(results, actor))
        after = _current_labels(video_ids)
        for video_id in video_ids:
            before, judged = current.get(video_id, {}), after.get(video_id, {})
            for key in set(before) - set(judged):
                review.removed[before[key]] += 1
            for key in set(judged) - set(before):
                review.added[judged[key]] += 1
        transaction.set_rollback(True)
    return review


def _lock_results(results):
    # 일괄 미리보기·반영도 일반 ingest와 같은 이름 → 후보 순서로 잠근다.
    lock_youtube_names(
        item["name"]
        for result in results
        for item in result.get("advertisers", [])
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    )
    list(
        AdvertisingCandidate.objects.select_for_update()
        .filter(video_id__in=[result["video_id"] for result in results])
        .order_by("pk")
        .values_list("pk", flat=True)
    )


@transaction.atomic
def apply_review(results, actor):
    """수집기 결과를 ingest로 반영한다. 원문이 없는 겹치는 근거는 보관(비활성)한다."""
    require_directory_manager(actor)
    validate_results(results)
    _lock_results(results)
    counts = Counter()
    # 재판정은 정기 수집 워커가 가져가지 않는 감사용 작업이다. active_key를 비워 정기 작업과 충돌하지 않게 한다.
    job = CollectionJob.objects.create(
        requested_by=actor,
        kind="automatic",
        options=default_job_options(),
        status=CollectionJob.Status.COMPLETE,
        active_key=None,
        reason="self_channel_rejudge",
    )
    title_version = job.options["title_source_version"]
    for result in results:
        status = result.get("status")
        if status == "ok":
            record = {**result["record"], "title_source_version": title_version}
            body = {
                "key": str(uuid.uuid4()),
                "result": {
                    "version": VERSION,
                    "model": MODEL,
                    "record": record,
                    "advertisers": result["advertisers"],
                    "reason": "",
                    "diagnostics": result.get("diagnostics", {}),
                },
            }
            try:
                with transaction.atomic():
                    ingest(job, body)
                counts["applied"] += 1
            except (ValidationError, ValueError, KeyError, TypeError):
                counts["rejected_by_server"] += 1
        elif status == "no_record":
            counts["no_record_videos"] += 1
            counts["archived_relations"] += _archive_overlapping(result.get("video_id", ""))
        else:
            counts[f"skipped:{status}"] += 1
    job.stats = dict(counts)
    job.save(update_fields=["stats"])
    return dict(counts)


def _archive_overlapping(video_id):
    """원문이 없어 재판정하지 못한 겹치는 근거를 삭제하지 않고 비활성으로 보관한다. 사람이 확인한 근거는 유지."""
    archived = 0
    with transaction.atomic():
        rows = (
            AutomaticEvidence.objects.select_for_update(of=("self",))
            .filter(
                candidate__video_id=video_id,
                active=True,
                evidence__research_context__isnull=True,
            )
            .select_related("brand", "candidate")
        )
        for evidence in rows:
            if names_overlap(evidence.brand.brand, evidence.candidate.channel_name):
                evidence.active = False
                evidence.save(update_fields=["active"])
                archived += 1
    return archived
