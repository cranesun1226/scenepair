"""원본을 유지한 로컬 복원 DB에서만 구형 QA 협업을 정리한다."""

import io
import json
import re
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import Collector, ProtectedError
from django.utils import timezone

EXPANSION = ("matching", "0038_advertiser_expansion")
TRANSITION = ("matching", "0039_advertiser_transition")
CONTRACT = ("matching", "0040_advertiser_contract")
LEGACY = ("matching", "0037_operationlog_reason_companydirectoryentry_and_more")
QA_DEPENDENTS = {
    "campaign",
    "campaignmessage",
    "campaignreadcursor",
    "matchoffer",
    "message",
    "roomreadcursor",
    "roomfile",
    "scheduleplan",
    "brief",
    "submission",
    "reviewcomment",
    "publication",
    "settlement",
    "operationlog",
    "report",
    "chatpin",
}


def preservation_report():
    output = io.StringIO()
    call_command("advertiser_schema", stdout=output)
    return json.loads(output.getvalue())


def legacy_qa_plan(apps):
    Campaign = apps.get_model("matching", "Campaign")
    Offer = apps.get_model("matching", "MatchOffer")
    Inquiry = apps.get_model("matching", "InquiryThread")
    blockers = []
    if Campaign.objects.exclude(title__startswith="QA ").exists():
        blockers.append("non_qa_campaign")
    expanded = "advertiser" in {field.name for field in Offer._meta.fields}
    orphaned = Offer.objects.filter(campaign=None)
    if expanded:
        orphaned = orphaned.filter(advertiser=None)
    if orphaned.exists():
        blockers.append("orphan_offer")
    legacy_inquiries = (
        Inquiry.objects.filter(advertiser=None).exists() if expanded else Inquiry.objects.exists()
    )
    if legacy_inquiries or Inquiry.objects.exclude(campaign=None).exists():
        blockers.append("legacy_inquiry")
    return {
        "campaigns": Campaign.objects.count(),
        "offers": Offer.objects.exclude(campaign=None).count(),
        "blockers": blockers,
    }


def prune_legacy_qa(apps, baseline):
    """호출자가 복원 DB임을 검증한 뒤 수행한다. 부모 계정·채널은 삭제하지 않는다."""
    with transaction.atomic():
        Campaign = apps.get_model("matching", "Campaign")
        campaigns = Campaign.objects.select_for_update().all()
        list(campaigns)
        plan = legacy_qa_plan(apps)
        if plan["blockers"]:
            raise CommandError(
                "QA 외 기록 또는 미이관 문의가 있습니다. 복원 DB도 변경하지 않습니다."
            )
        collector = Collector(using=connection.alias)
        try:
            collector.collect(campaigns)
        except ProtectedError:
            raise CommandError("보호된 협업 기록이 있습니다. 개별 이관이 필요합니다.") from None
        affected = set(collector.data) | {query.model for query in collector.fast_deletes}
        if any(
            model._meta.app_label != "matching" or model._meta.model_name not in QA_DEPENDENTS
            for model in affected
        ):
            raise CommandError("QA 협업 외 데이터가 연결되어 있어 정리를 중단합니다.")
        Offer = apps.get_model("matching", "MatchOffer")
        targets = [f"campaign:{pk}" for pk in campaigns.values_list("pk", flat=True)]
        targets += [
            f"offer:{pk}"
            for pk in Offer.objects.filter(campaign__in=campaigns).values_list("pk", flat=True)
        ]
        _, deleted = collector.delete()
        notifications, _ = (
            apps.get_model("matching", "Notification").objects.filter(target__in=targets).delete()
        )
        if notifications:
            deleted["matching.Notification"] = notifications
        if preservation_report()["preserve"] != baseline["preserve"]:
            raise CommandError("계정·채널·단가 보존 검사가 실패하여 QA 정리를 되돌렸습니다.")
        return deleted


def stage_incomplete_advertisers(apps):
    """공개 정보가 없는 기존 승인 계정도 원본 값 그대로 비공개 기업에 연결한다."""
    Business = apps.get_model("matching", "BusinessAccount")
    Entry = apps.get_model("matching", "CompanyDirectoryEntry")
    BusinessLogo = apps.get_model("matching", "BusinessLogo")
    Logo = apps.get_model("matching", "CompanyDirectoryLogo")
    count = 0
    with transaction.atomic():
        for business in Business.objects.filter(directory_registered_at__isnull=False):
            if business.name and business.website:
                continue
            if Entry.objects.filter(linked_business=business).exists():
                continue
            entry = Entry.objects.create(
                name=business.name,
                website=business.website,
                status="HIDDEN",
                linked_business=business,
                linked_at=timezone.now(),
                internal_note="로컬 DB 전환: 공개 기업 정보 보완 전까지 비공개로 유지",
            )
            logo = BusinessLogo.objects.filter(business=business).first()
            if logo:
                Logo.objects.create(entry=entry, content=logo.content, version=logo.version)
            count += 1
    return count


class Command(BaseCommand):
    help = "로컬 QA 전환 사전 검사 또는 별도 복원 DB의 QA 정리·마이그레이션"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--target-database")
        parser.add_argument("--baseline")

    def handle(self, *args, **options):
        if (
            not settings.DEBUG
            or connection.vendor != "postgresql"
            or connection.settings_dict.get("HOST") != "postgres"
        ):
            raise CommandError("개발 Compose의 로컬 PostgreSQL에서만 사용할 수 있습니다.")
        source = connection.settings_dict["NAME"]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", source):
            raise CommandError("로컬 DB 이름을 확인하세요.")
        if options["apply"]:
            target = options["target_database"] or ""
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", target) or target == source:
                raise CommandError("원본 DB와 다른 복원 DB를 지정해야 합니다.")
            if not options["baseline"]:
                raise CommandError("백업 시 기록한 보존 지문 파일이 필요합니다.")
            baseline = json.loads(Path(options["baseline"]).read_text())
            connection.close()
            connection.settings_dict["NAME"] = target
        executor = MigrationExecutor(connection)
        applied = executor.loader.applied_migrations
        if TRANSITION in applied or CONTRACT in applied:
            if options["apply"]:
                raise CommandError("이미 전환된 DB의 데이터는 정리하지 않습니다.")
            self.stdout.write(json.dumps({"database": source, "ready": True}))
            return
        if LEGACY not in applied:
            raise CommandError("0037 이전 DB는 별도 이관 검토가 필요합니다.")
        stage = EXPANSION if EXPANSION in applied else LEGACY
        apps = executor.loader.project_state([stage]).apps
        plan = legacy_qa_plan(apps)
        if not options["apply"]:
            self.stdout.write(json.dumps({"database": source, "ready": False, **plan}))
            return
        if preservation_report()["preserve"] != baseline["preserve"]:
            raise CommandError("백업과 복원 DB의 보존 지문이 다릅니다. 원본 연결을 유지합니다.")
        if preservation_report()["legacy_counts"] != baseline["legacy_counts"]:
            raise CommandError("백업과 복원 DB의 캠페인 수가 다릅니다. 원본 연결을 유지합니다.")
        if plan["blockers"]:
            raise CommandError("QA 외 기록이 있어 자동 전환하지 않습니다. 원본 연결을 유지합니다.")
        if EXPANSION not in applied:
            executor.migrate([EXPANSION])
            executor = MigrationExecutor(connection)
            apps = executor.loader.project_state([EXPANSION]).apps
        deleted = prune_legacy_qa(apps, baseline)
        incomplete = stage_incomplete_advertisers(apps)
        call_command("migrate", verbosity=0, stdout=io.StringIO())
        report = preservation_report()
        if report["stage"] != "contract" or report["preserve"] != baseline["preserve"]:
            raise CommandError("전환 후 보존 검사가 실패했습니다. 원본 연결을 유지합니다.")
        self.stdout.write(
            json.dumps(
                {**report, "deleted_qa": deleted, "hidden_incomplete_profiles": incomplete},
                sort_keys=True,
            )
        )
