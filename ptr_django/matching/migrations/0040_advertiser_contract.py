"""이전 스키마의 물리 제거. 0039 호환 코드만 롤백 대상으로 사용한다."""

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def contract_guard(apps, schema_editor):
    db = schema_editor.connection
    tables = set(db.introspection.table_names())
    for table in ["matching_campaign", "matching_campaignmessage", "matching_campaignreadcursor"]:
        if table in tables:
            with db.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) FROM {db.ops.quote_name(table)}")
                if cursor.fetchone()[0]:
                    raise RuntimeError(
                        "캠페인 제거 중단: 예상하지 못한 기록이 있습니다. 백업과 이관 계획을 확인하세요."
                    )
    if db.vendor == "postgresql":
        with db.cursor() as cursor:
            cursor.execute(
                "DROP TRIGGER IF EXISTS matching_pitch_offer_guard ON matching_matchoffer"
            )
            cursor.execute("DROP FUNCTION IF EXISTS matching_guard_pitch_offer()")


class Migration(migrations.Migration):
    dependencies = [("matching", "0039_advertiser_transition")]
    operations = [
        migrations.RunPython(contract_guard),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="Campaign",
                    fields=[
                        (
                            "id",
                            models.UUIDField(
                                default=uuid.uuid4,
                                editable=False,
                                primary_key=True,
                                serialize=False,
                                verbose_name="요청 ID",
                            ),
                        ),
                        (
                            "title",
                            models.CharField(blank=True, max_length=120, verbose_name="요청 제목"),
                        ),
                        ("brand", models.CharField(max_length=120, verbose_name="브랜드·제품")),
                        ("product_url", models.URLField(blank=True, verbose_name="제품 URL")),
                        (
                            "category",
                            models.CharField(
                                blank=True, editable=False, max_length=80, verbose_name="이전 업종"
                            ),
                        ),
                        ("objective", models.CharField(max_length=300, verbose_name="캠페인 목표")),
                        ("audience", models.CharField(max_length=300, verbose_name="목표 시청자")),
                        (
                            "budget_min",
                            models.PositiveBigIntegerField(verbose_name="최소 총예산(원)"),
                        ),
                        (
                            "budget_max",
                            models.PositiveBigIntegerField(verbose_name="최대 총예산(원)"),
                        ),
                        (
                            "format",
                            models.CharField(
                                blank=True,
                                editable=False,
                                max_length=80,
                                verbose_name="이전 콘텐츠 형식",
                            ),
                        ),
                        ("schedule", models.CharField(max_length=300, verbose_name="희망 일정")),
                        ("deliverables", models.TextField(verbose_name="산출물·필수 메시지")),
                        ("rights", models.TextField(verbose_name="콘텐츠 활용 범위")),
                        (
                            "revisions",
                            models.PositiveSmallIntegerField(
                                default=1, verbose_name="검수·수정 횟수"
                            ),
                        ),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("DRAFT", "초안"),
                                    ("RECEIVED", "접수"),
                                    ("NEEDS_INFO", "조건 보완 요청"),
                                    ("SOURCING", "섭외 중"),
                                    ("PROPOSED", "후보 제안"),
                                    ("NEGOTIATING", "협의 중"),
                                    ("AGREED", "조건 확정"),
                                    ("COMPLETED", "완료"),
                                    ("CLOSED", "종료"),
                                ],
                                default="DRAFT",
                                max_length=24,
                                verbose_name="진행 상태",
                            ),
                        ),
                        (
                            "public_note",
                            models.TextField(blank=True, verbose_name="광고주에 전달할 진행 안내"),
                        ),
                        (
                            "next_update_at",
                            models.DateTimeField(
                                blank=True, null=True, verbose_name="다음 안내 시점"
                            ),
                        ),
                        (
                            "created_at",
                            models.DateTimeField(auto_now_add=True, verbose_name="접수 시각"),
                        ),
                        (
                            "updated_at",
                            models.DateTimeField(auto_now=True, verbose_name="수정 시각"),
                        ),
                        (
                            "business",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="campaigns",
                                to="matching.businessaccount",
                                verbose_name="광고주",
                            ),
                        ),
                        (
                            "operator",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="managed_campaigns",
                                to=settings.AUTH_USER_MODEL,
                                verbose_name="담당 운영자",
                            ),
                        ),
                        (
                            "mode",
                            models.CharField(
                                choices=[("DIRECT", "직접 거래"), ("OPERATOR", "운영 중재")],
                                default="DIRECT",
                                max_length=16,
                                verbose_name="운영 방식",
                            ),
                        ),
                        (
                            "published_at",
                            models.DateTimeField(
                                blank=True, null=True, verbose_name="인플루언서 공개 시각"
                            ),
                        ),
                        (
                            "origin",
                            models.CharField(
                                choices=[("BUSINESS", "광고주 작성"), ("PITCH", "역제안 생성")],
                                db_default="BUSINESS",
                                default="BUSINESS",
                                max_length=16,
                                verbose_name="생성 경로",
                            ),
                        ),
                        (
                            "desired_ppl_type",
                            models.CharField(
                                blank=True,
                                choices=[
                                    ("BRANDED", "브랜디드 PPL"),
                                    ("PLANNED", "기획 PPL"),
                                    ("SIMPLE", "단순 PPL"),
                                    ("SHORTS", "쇼츠 PPL"),
                                ],
                                max_length=16,
                                null=True,
                                verbose_name="희망 PPL 유형",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "매칭 요청",
                        "verbose_name_plural": "매칭 요청",
                        "indexes": [
                            models.Index(
                                fields=["business", "status", "created_at"],
                                name="campaign_biz_status",
                            ),
                            models.Index(
                                fields=["mode", "status", "published_at"],
                                name="campaign_mode_status",
                            ),
                        ],
                        "constraints": [
                            models.CheckConstraint(
                                condition=models.Q(("budget_max__gte", models.F("budget_min"))),
                                name="matching_budget_order",
                            ),
                            models.CheckConstraint(
                                condition=models.Q(
                                    models.Q(("origin", "PITCH"), _negated=True),
                                    models.Q(("mode", "DIRECT"), ("published_at__isnull", True)),
                                    _connector="OR",
                                ),
                                name="matching_pitch_stays_private",
                            ),
                        ],
                    },
                ),
                migrations.CreateModel(
                    name="CampaignMessage",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        (
                            "side",
                            models.CharField(
                                choices=[("business", "광고주"), ("operator", "포투런")],
                                max_length=16,
                                verbose_name="작성 주체",
                            ),
                        ),
                        ("text", models.TextField(verbose_name="상담 내용")),
                        (
                            "client_key",
                            models.CharField(
                                blank=True, max_length=64, verbose_name="중복 방지 키"
                            ),
                        ),
                        (
                            "created_at",
                            models.DateTimeField(auto_now_add=True, verbose_name="작성 시각"),
                        ),
                        (
                            "author",
                            models.ForeignKey(
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                to=settings.AUTH_USER_MODEL,
                                verbose_name="작성자",
                            ),
                        ),
                        (
                            "campaign",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="consultation_messages",
                                to="matching.campaign",
                                verbose_name="매칭 요청",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "의뢰 상담 메시지",
                        "verbose_name_plural": "의뢰 상담 메시지",
                        "ordering": ["id"],
                        "indexes": [
                            models.Index(
                                fields=["campaign", "id"], name="matching_ca_campaig_bdf1dc_idx"
                            )
                        ],
                        "constraints": [
                            models.UniqueConstraint(
                                condition=models.Q(("client_key__gt", "")),
                                fields=("campaign", "author", "client_key"),
                                name="one_consultation_message_per_client_key",
                            )
                        ],
                    },
                ),
                migrations.CreateModel(
                    name="CampaignReadCursor",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        (
                            "last_read_id",
                            models.BigIntegerField(
                                default=0, verbose_name="마지막으로 읽은 메시지 ID"
                            ),
                        ),
                        (
                            "updated_at",
                            models.DateTimeField(auto_now=True, verbose_name="갱신 시각"),
                        ),
                        (
                            "campaign",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="consultation_cursors",
                                to="matching.campaign",
                                verbose_name="매칭 요청",
                            ),
                        ),
                        (
                            "user",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                to=settings.AUTH_USER_MODEL,
                                verbose_name="회원",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "의뢰 상담 읽음 위치",
                        "verbose_name_plural": "의뢰 상담 읽음 위치",
                        "constraints": [
                            models.UniqueConstraint(
                                fields=("campaign", "user"), name="one_consultation_cursor_per_user"
                            )
                        ],
                        "indexes": [],
                    },
                ),
                migrations.AddField(
                    model_name="matchoffer",
                    name="campaign",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="offers",
                        to="matching.campaign",
                        verbose_name="이전 매칭 요청",
                    ),
                ),
                migrations.AddField(
                    model_name="inquirythread",
                    name="campaign",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="inquiries",
                        to="matching.campaign",
                    ),
                ),
                migrations.AddField(
                    model_name="inquirythread",
                    name="business",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="inquiries",
                        to="matching.businessaccount",
                    ),
                ),
                migrations.AddField(
                    model_name="operationlog",
                    name="campaign",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="operation_logs",
                        to="matching.campaign",
                        verbose_name="매칭 요청",
                    ),
                ),
                migrations.AddField(
                    model_name="report",
                    name="campaign",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="reports",
                        to="matching.campaign",
                        verbose_name="매칭 요청",
                    ),
                ),
                migrations.AddField(
                    model_name="chatpin",
                    name="campaign",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="chat_pins",
                        to="matching.campaign",
                    ),
                ),
            ]
        ),
        migrations.RemoveField(
            model_name="operationlog",
            name="campaign",
        ),
        migrations.RemoveField(
            model_name="inquirythread",
            name="campaign",
        ),
        migrations.RemoveField(
            model_name="matchoffer",
            name="campaign",
        ),
        migrations.RemoveField(
            model_name="report",
            name="campaign",
        ),
        migrations.RemoveField(
            model_name="chatpin",
            name="campaign",
        ),
        migrations.RemoveField(
            model_name="inquirythread",
            name="business",
        ),
        migrations.DeleteModel(
            name="Campaign",
        ),
        migrations.DeleteModel(
            name="CampaignMessage",
        ),
        migrations.DeleteModel(
            name="CampaignReadCursor",
        ),
    ]
