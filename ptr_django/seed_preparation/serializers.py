import ipaddress
from urllib.parse import urlsplit, urlunsplit

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from growth.validators import normalize_url

RIGHTS_NOTICE_VERSION = "creative-assets-2026-09.v1"
APPROVAL_NOTICE_VERSION = "seed-preparation-2026-09.v2"


def normalize_seed_url(value):
    try:
        normalized = normalize_url(value)
        parts = urlsplit(normalized)
        if parts.scheme != "https" or parts.port not in {None, 443}:
            raise serializers.ValidationError("HTTPS 기본 포트의 제품 주소만 사용할 수 있습니다.")
        try:
            ipaddress.ip_address(parts.hostname or "")
        except ValueError:
            pass
        else:
            raise serializers.ValidationError("IP 주소 대신 공개 도메인을 입력해주세요.")
        host = (parts.hostname or "").lower().rstrip(".")
        netloc = host if parts.port in {None, 443} else parts.netloc.lower()
        return urlunsplit(("https", netloc, parts.path or "/", parts.query, ""))
    except (DjangoValidationError, ValueError) as exc:
        raise serializers.ValidationError("공개된 HTTPS 제품 주소를 확인해주세요.") from exc


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({
                key: "지원하지 않는 필드입니다." for key in sorted(unknown)
            })
        return super().to_internal_value(data)


class SeedManualInputSerializer(StrictSerializer):
    product_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    provider_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    description = serializers.CharField(max_length=3000, required=False, allow_blank=True)
    target_audience = serializers.CharField(max_length=500, required=False, allow_blank=True)
    price_text = serializers.CharField(max_length=200, required=False, allow_blank=True)
    benefits = serializers.ListField(
        child=serializers.CharField(max_length=200), max_length=5, required=False
    )
    desired_direction = serializers.CharField(max_length=1000, required=False, allow_blank=True)

    def validate_benefits(self, value):
        return [item.strip() for item in value if item.strip()]


class SeedCreateSerializer(StrictSerializer):
    product_id = serializers.UUIDField(required=False, allow_null=True)
    url = serializers.CharField(max_length=1000)
    manual_input = SeedManualInputSerializer(required=False)
    rights_attested = serializers.BooleanField()
    rights_notice_version = serializers.CharField(max_length=40)
    intent = serializers.ChoiceField(choices=["draft"], default="draft", required=False)

    def validate_url(self, value):
        return normalize_seed_url(value)

    def validate(self, attrs):
        if not attrs["rights_attested"]:
            raise serializers.ValidationError({"rights_attested": "자료 사용 권리를 확인해주세요."})
        if attrs["rights_notice_version"] != RIGHTS_NOTICE_VERSION:
            raise serializers.ValidationError({"rights_notice_version": "최신 권리 고지를 다시 확인해주세요."})
        return attrs


class SeedUpdateSerializer(StrictSerializer):
    confirm_invalidation = serializers.BooleanField(default=False, required=False)
    url = serializers.CharField(max_length=1000, required=False)
    manual_input = SeedManualInputSerializer(required=False)
    rights_attested = serializers.BooleanField(required=False)
    rights_notice_version = serializers.CharField(max_length=40, required=False)

    def validate_url(self, value):
        return normalize_seed_url(value)

    def validate(self, attrs):
        if attrs.get("rights_attested") is False:
            raise serializers.ValidationError({"rights_attested": "자료 사용 권리를 확인해주세요."})
        version = attrs.get("rights_notice_version")
        if version is not None and version != RIGHTS_NOTICE_VERSION:
            raise serializers.ValidationError({"rights_notice_version": "최신 권리 고지를 다시 확인해주세요."})
        return attrs


class ExpectedInputSerializer(StrictSerializer):
    expected_input_version = serializers.IntegerField(min_value=1)


class StartWorkflowSerializer(ExpectedInputSerializer):
    rights_attested = serializers.BooleanField()
    rights_notice_version = serializers.CharField(max_length=40)
    auto_generate = serializers.BooleanField()

    def validate(self, attrs):
        if (
            not attrs["rights_attested"]
            or attrs["rights_notice_version"] != RIGHTS_NOTICE_VERSION
            or not attrs["auto_generate"]
        ):
            raise serializers.ValidationError("최신 권리 안내와 자동 제작 범위를 확인해주세요.")
        return attrs


class ResumeWorkflowSerializer(ExpectedInputSerializer):
    confirm_continue = serializers.BooleanField()

    def validate_confirm_continue(self, value):
        if not value:
            raise serializers.ValidationError("계속 만들기를 확인해주세요.")
        return value


class RequestReviewSerializer(StrictSerializer):
    assessment_id = serializers.UUIDField()
    reason_code = serializers.CharField(max_length=64)
    description = serializers.CharField(min_length=10, max_length=1000)


class RevalidateImportSerializer(ExpectedInputSerializer):
    rights_attested = serializers.BooleanField()
    rights_notice_version = serializers.CharField(max_length=40)

    def validate(self, attrs):
        if not attrs["rights_attested"] or attrs["rights_notice_version"] != RIGHTS_NOTICE_VERSION:
            raise serializers.ValidationError("최신 자료 사용 권리를 확인해주세요.")
        return attrs


class CancelRunSerializer(StrictSerializer):
    run_id = serializers.UUIDField()


class CancelReviewSerializer(StrictSerializer):
    review_id = serializers.UUIDField()


class SeedDraftEditSerializer(StrictSerializer):
    confirm_invalidation = serializers.BooleanField(default=False, required=False)
    base_revision_id = serializers.UUIDField()
    copy = serializers.DictField(required=False)
    image_copy = serializers.DictField(required=False)

    def validate(self, attrs):
        if not attrs.get("copy") and not attrs.get("image_copy"):
            raise serializers.ValidationError("수정할 문구가 필요합니다.")
        limits = {"primary_text": 500, "headline": 60, "description": 100}
        for key, value in (attrs.get("copy") or {}).items():
            if key not in limits or not isinstance(value, str) or len(value) > limits[key]:
                raise serializers.ValidationError({"copy": f"{key} 문구를 확인해주세요."})
        image_limits = {"headline": 30, "supporting": 60, "badge": 12, "cta_label": 12}
        for key, value in (attrs.get("image_copy") or {}).items():
            if key not in image_limits or (value is not None and (not isinstance(value, str) or len(value) > image_limits[key])):
                raise serializers.ValidationError({"image_copy": f"{key} 문구를 확인해주세요."})
        return attrs


class SeedRegenerateSerializer(StrictSerializer):
    confirm_invalidation = serializers.BooleanField(default=False, required=False)
    base_revision_id = serializers.UUIDField(required=False, allow_null=True)
    scope = serializers.ChoiceField(choices=["copy", "image", "concept"])
    instruction = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class ApprovalConfirmationsSerializer(StrictSerializer):
    facts = serializers.BooleanField()
    rights = serializers.BooleanField()
    future_visibility_notice = serializers.BooleanField()
    preparation_only = serializers.BooleanField()

    def validate(self, attrs):
        if not all(attrs.values()):
            raise serializers.ValidationError("필수 확인 사항에 모두 동의해주세요.")
        return attrs


class SeedApproveSerializer(StrictSerializer):
    expected_input_version = serializers.IntegerField(min_value=1)
    revision_ids = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=3
    )
    product_review_id = serializers.UUIDField(required=False)
    product_assessment_id = serializers.UUIDField(required=False)
    notice_version = serializers.CharField(max_length=40)
    confirmations = ApprovalConfirmationsSerializer()

    def validate_notice_version(self, value):
        if value not in {APPROVAL_NOTICE_VERSION, "seed-preparation-2026-09.v1"}:
            raise serializers.ValidationError("최신 승인 고지를 다시 확인해주세요.")
        return value

    def validate_revision_ids(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("같은 소재를 중복 선택할 수 없습니다.")
        return value

    def validate(self, attrs):
        if bool(attrs.get("product_review_id")) == bool(attrs.get("product_assessment_id")):
            raise serializers.ValidationError("현재 제품 판정 또는 기존 제품 검토를 지정해주세요.")
        return attrs


class RevokeApprovalSerializer(StrictSerializer):
    batch_id = serializers.UUIDField()
    reason = serializers.CharField(min_length=1, max_length=300)


class EditProductSerializer(StrictSerializer):
    confirm_invalidation = serializers.BooleanField()

    def validate_confirm_invalidation(self, value):
        if not value:
            raise serializers.ValidationError("기존 검토와 승인이 무효화됨을 확인해주세요.")
        return value


class ArchiveSerializer(StrictSerializer):
    confirm = serializers.BooleanField()

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError("보관 여부를 확인해주세요.")
        return value
