"""광고주 전환의 정방향 배포와 보존 기준을 확인한다. 원본 값은 출력하지 않는다."""

import hashlib
import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.core.management.sql import emit_post_migrate_signal
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

STAGES = {
    "expansion": "0038_advertiser_expansion",
    "transition": "0039_advertiser_transition",
    "contract": "0040_advertiser_contract",
}


class Command(BaseCommand):
    help = "광고주 스키마 상태·보존 지문 또는 정방향 단계별 마이그레이션"

    def add_arguments(self, parser):
        parser.add_argument("--compatible", action="store_true")
        parser.add_argument("--billing-compatible", action="store_true")
        parser.add_argument("--billing-state", action="store_true")
        parser.add_argument("--migrate-stage", choices=STAGES)
        parser.add_argument("--check-legacy-empty", action="store_true")

    def handle(self, *args, **options):
        if options["billing_state"]:
            from billing.models import CreditEntry, PaymentOrder

            required = (
                CreditEntry.objects.exists()
                or PaymentOrder.objects.filter(
                    status__in=["CREATED", "CONFIRMING", "PAID", "REVIEW"]
                ).exists()
            )
            self.stdout.write("required" if required else "empty")
            return
        if options["billing_compatible"]:
            from billing.models import CreditEntry

            if CreditEntry._meta.db_table != "billing_creditentry":
                raise CommandError("크레딧 원장과 호환되지 않는 코드입니다.")
            self.stdout.write("billing-compatible-v2")
            return
        if options["compatible"]:
            from matching.models import MatchOffer

            fields = {field.name for field in MatchOffer._meta.fields}
            if "advertiser" not in fields or "campaign" in fields:
                raise CommandError("광고주 전환 데이터와 호환되지 않는 코드입니다.")
            self.stdout.write("advertiser-compatible-v1")
            return
        if options["migrate_stage"]:
            target = STAGES[options["migrate_stage"]]
            executor = MigrationExecutor(connection)
            applied = executor.loader.applied_migrations
            # Compatible expansions branch from transition: they must not force the
            # legacy contract on fresh transition installs. Already contracted
            # installs join both histories without reverting either branch.
            if target == STAGES["contract"] or ("matching", STAGES["contract"]) in applied:
                target = "0069_discovery_transaction_merge"
            elif target == STAGES["transition"]:
                target = "0068_discovery_transaction_revision"
            elif target == STAGES["expansion"]:
                target = "0045_logo_validation_expansion"
            targets = [node for node in executor.loader.graph.leaf_nodes() if node[0] != "matching"]
            if (
                target == "0045_logo_validation_expansion"
                and ("advertiser_research", "0005_deleted_company_archive") not in applied
            ):
                # 0005 depends on the transition-only archive. Expansion must keep
                # accepting the old-slot account/logo fixtures before enforcement.
                targets = [
                    (
                        "advertiser_research",
                        "0004_officialsourcecandidate_officialsourcereview_and_more",
                    )
                    if node[0] == "advertiser_research"
                    else node
                    for node in targets
                ]
            if ("matching", target) not in applied:
                targets.append(("matching", target))
            if any(backwards for _, backwards in executor.migration_plan(targets)):
                raise CommandError("DB 역마이그레이션은 허용하지 않습니다.")
            state = executor.migrate(targets)
            state.clear_delayed_apps_cache()
            # Executor alone does not create content types, permissions or the
            # standard operator groups. Use the applied stage's historical apps,
            # keeping the JSON output and existing group membership unchanged.
            emit_post_migrate_signal(
                0, False, connection.alias, stdout=self.stdout, apps=state.apps
            )
        tables = set(connection.introspection.table_names())
        legacy = {}
        for table in [
            "matching_campaign",
            "matching_campaignmessage",
            "matching_campaignreadcursor",
        ]:
            if table in tables:
                with connection.cursor() as cursor:
                    cursor.execute(f"SELECT COUNT(*) FROM {connection.ops.quote_name(table)}")
                    legacy[table] = cursor.fetchone()[0]
        if options["check_legacy_empty"] and any(legacy.values()):
            raise CommandError(
                "기존 캠페인 기록이 있습니다. 삭제를 중단하고 이관 계획을 보완하세요."
            )
        # 계정·채널·가격·동의·분석의 보존 여부를 원본 노출 없이 비교한다.
        from accounts.models import KakaoIdentity
        from creators.models import Channel, CreatorProfile, MetricSnapshot, OAuthGrant
        from matching.models import (
            BusinessAccount,
            BusinessLogo,
            ChannelAudienceSlice,
            CollaborationPrice,
            CollaborationProfile,
        )

        preserve = {}
        for model, fields in [
            (
                get_user_model(),
                [
                    "id",
                    "username",
                    "email",
                    "password",
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "date_joined",
                    "last_login",
                ],
            ),
            (
                BusinessAccount,
                ["id", "user_id", "status", "directory_registered_at", "consented_at"],
            ),
            (KakaoIdentity, ["id", "user_id", "linked", "withdrawn_at"]),
            (BusinessLogo, ["id", "business_id", "version", "content"]),
            (CreatorProfile, ["id", "user_id", "consented_at", "consent_version"]),
            (Channel, ["id", "user_id", "grant_id", "status", "metadata", "avg_views"]),
            (OAuthGrant, ["id", "user_id", "active", "scopes"]),
            (
                CollaborationProfile,
                [
                    "id",
                    "channel_id",
                    "consented_at",
                    "analytics_consent_version",
                    "analytics_consented_at",
                ],
            ),
            (CollaborationPrice, ["id", "profile_id", "ppl_type", "amount"]),
            (MetricSnapshot, ["id", "channel_id", "report", "period", "payload", "collected_at"]),
            (
                ChannelAudienceSlice,
                ["id", "channel_id", "age_group", "gender", "percentage", "collected_at"],
            ),
        ]:
            if model._meta.db_table not in tables:
                continue
            values = list(model.objects.order_by("pk").values(*fields))
            encoded = json.dumps(values, sort_keys=True, default=str).encode()
            preserve[model._meta.model_name] = {
                "count": len(values),
                "sha256": hashlib.sha256(encoded).hexdigest(),
            }
        applied = MigrationRecorder(connection).applied_migrations()
        stage = next(
            (name for name in reversed(STAGES) if ("matching", STAGES[name]) in applied), "legacy"
        )
        self.stdout.write(
            json.dumps(
                {"stage": stage, "legacy_counts": legacy, "preserve": preserve}, sort_keys=True
            )
        )
