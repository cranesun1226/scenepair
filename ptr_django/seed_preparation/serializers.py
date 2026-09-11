from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from growth.validators import normalize_url

RIGHTS_NOTICE_VERSION = "creative-assets-2026-09.v1"
APPROVAL_NOTICE_VERSION = "seed-preparation-2026-09.v1"


class SeedManualInputSerializer(serializers.Serializer):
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


class SeedCreateSerializer(serializers.Serializer):
    product_id = serializers.UUIDField(required=False, allow_null=True)
    url = serializers.CharField(max_length=1000)
    manual_input = SeedManualInputSerializer(required=False)
    rights_attested = serializers.BooleanField()
    rights_notice_version = serializers.CharField(max_length=40)

    def validate_url(self, value):
        try:
            normalized = normalize_url(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        if not normalized.startswith("https://"):
            raise serializers.ValidationError("HTTPS 제품 주소만 사용할 수 있습니다.")
        return normalized

    def validate(self, attrs):
        if not attrs["rights_attested"]:
            raise serializers.ValidationError({"rights_attested": "자료 사용 권리를 확인해주세요."})
        if attrs["rights_notice_version"] != RIGHTS_NOTICE_VERSION:
            raise serializers.ValidationError({"rights_notice_version": "최신 권리 고지를 다시 확인해주세요."})
        return attrs


class SeedUpdateSerializer(serializers.Serializer):
    url = serializers.CharField(max_length=1000, required=False)
    manual_input = SeedManualInputSerializer(required=False)
    rights_attested = serializers.BooleanField(required=False)
    rights_notice_version = serializers.CharField(max_length=40, required=False)

    def validate_url(self, value):
        try:
            normalized = normalize_url(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        if not normalized.startswith("https://"):
            raise serializers.ValidationError("HTTPS 제품 주소만 사용할 수 있습니다.")
        return normalized

    def validate(self, attrs):
        if attrs.get("rights_attested") is False:
            raise serializers.ValidationError({"rights_attested": "자료 사용 권리를 확인해주세요."})
        version = attrs.get("rights_notice_version")
        if version is not None and version != RIGHTS_NOTICE_VERSION:
            raise serializers.ValidationError({"rights_notice_version": "최신 권리 고지를 다시 확인해주세요."})
        return attrs


class ExpectedInputSerializer(serializers.Serializer):
    expected_input_version = serializers.IntegerField(min_value=1)


class CancelRunSerializer(serializers.Serializer):
    run_id = serializers.UUIDField()


class CancelReviewSerializer(serializers.Serializer):
    review_id = serializers.UUIDField()


class SeedDraftEditSerializer(serializers.Serializer):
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


class SeedRegenerateSerializer(serializers.Serializer):
    base_revision_id = serializers.UUIDField(required=False, allow_null=True)
    scope = serializers.ChoiceField(choices=["copy", "image", "concept"])
    instruction = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class ApprovalConfirmationsSerializer(serializers.Serializer):
    facts = serializers.BooleanField()
    rights = serializers.BooleanField()
    future_visibility_notice = serializers.BooleanField()
    preparation_only = serializers.BooleanField()

    def validate(self, attrs):
        if not all(attrs.values()):
            raise serializers.ValidationError("필수 확인 사항에 모두 동의해주세요.")
        return attrs


class SeedApproveSerializer(serializers.Serializer):
    expected_input_version = serializers.IntegerField(min_value=1)
    revision_ids = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=3
    )
    product_review_id = serializers.UUIDField()
    notice_version = serializers.CharField(max_length=40)
    confirmations = ApprovalConfirmationsSerializer()

    def validate_notice_version(self, value):
        if value != APPROVAL_NOTICE_VERSION:
            raise serializers.ValidationError("최신 승인 고지를 다시 확인해주세요.")
        return value

    def validate_revision_ids(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("같은 소재를 중복 선택할 수 없습니다.")
        return value


class RevokeApprovalSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField()
    reason = serializers.CharField(min_length=1, max_length=300)


class EditProductSerializer(serializers.Serializer):
    confirm_invalidation = serializers.BooleanField()

    def validate_confirm_invalidation(self, value):
        if not value:
            raise serializers.ValidationError("기존 검토와 승인이 무효화됨을 확인해주세요.")
        return value


class ArchiveSerializer(serializers.Serializer):
    confirm = serializers.BooleanField()

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError("보관 여부를 확인해주세요.")
        return value
