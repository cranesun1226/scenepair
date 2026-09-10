from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers

from growth.validators import normalize_url


class ManualInputSerializer(serializers.Serializer):
    product_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    description = serializers.CharField(max_length=3000, required=False, allow_blank=True)
    benefits = serializers.ListField(
        child=serializers.CharField(max_length=200), max_length=5, required=False
    )
    target_audience = serializers.CharField(max_length=500, required=False, allow_blank=True)
    price_text = serializers.CharField(max_length=200, required=False, allow_blank=True)
    promotion_text = serializers.CharField(max_length=500, required=False, allow_blank=True)
    desired_direction = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    brand_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    locale = serializers.ChoiceField(choices=["ko-KR"], required=False, default="ko-KR")


class CreativeProjectCreateSerializer(serializers.Serializer):
    product_id = serializers.UUIDField(required=False, allow_null=True)
    url = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    manual_input = ManualInputSerializer(required=False)
    start = serializers.BooleanField(default=True)
    rights_attested = serializers.BooleanField(default=False)
    rights_notice_version = serializers.CharField(max_length=40, required=False, allow_blank=True)

    def validate_url(self, value):
        if not value:
            return ""
        try:
            return normalize_url(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate(self, attrs):
        manual = attrs.get("manual_input") or {}
        if not attrs.get("product_id") and not attrs.get("url") and not any(
            manual.get(key) for key in ("product_name", "description", "benefits")
        ):
            raise serializers.ValidationError(
                {"manual_input": "URL 또는 제품명·설명·혜택 중 하나를 입력해주세요."}
            )
        if attrs.get("rights_attested") and not attrs.get("rights_notice_version"):
            raise serializers.ValidationError(
                {"rights_notice_version": "자료 사용 확인 문구의 버전이 필요합니다."}
            )
        return attrs


class CreativeProjectUpdateSerializer(serializers.Serializer):
    source_url = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    product_id = serializers.UUIDField(required=False, allow_null=True)
    manual_input = ManualInputSerializer(required=False)
    destination_config = serializers.DictField(required=False)

    def validate_source_url(self, value):
        if not value:
            return ""
        try:
            return normalize_url(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_destination_config(self, value):
        allowed = {"mode", "url", "experiment_id", "binding_id"}
        if set(value) - allowed:
            raise serializers.ValidationError("허용되지 않은 목적지 항목이 있습니다.")
        mode = value.get("mode", "direct_product")
        if mode not in {"direct_product", "porturun_find"}:
            raise serializers.ValidationError("지원하지 않는 목적지 방식입니다.")
        if value.get("url"):
            try:
                value["url"] = normalize_url(value["url"])
            except DjangoValidationError as exc:
                raise serializers.ValidationError(exc.messages) from exc
        return value


class CreativeRunCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["initial", "reanalyze"])
    expected_input_version = serializers.IntegerField(min_value=1)


class CreativeDraftEditSerializer(serializers.Serializer):
    base_revision_id = serializers.UUIDField()
    copy = serializers.DictField(required=False)
    image_copy = serializers.DictField(required=False)

    def validate(self, attrs):
        if not attrs.get("copy") and not attrs.get("image_copy"):
            raise serializers.ValidationError("수정할 문구가 필요합니다.")
        limits = {
            "primary_text": 500,
            "headline": 60,
            "description": 100,
            "cta": 20,
        }
        for key, value in (attrs.get("copy") or {}).items():
            if key not in limits or not isinstance(value, str) or len(value) > limits[key]:
                raise serializers.ValidationError({"copy": f"{key} 문구를 확인해주세요."})
        image_limits = {"headline": 30, "supporting": 60, "badge": 12, "cta_label": 12}
        for key, value in (attrs.get("image_copy") or {}).items():
            if key not in image_limits or value is not None and (
                not isinstance(value, str) or len(value) > image_limits[key]
            ):
                raise serializers.ValidationError({"image_copy": f"{key} 문구를 확인해주세요."})
        return attrs


class RegenerateSerializer(serializers.Serializer):
    base_revision_id = serializers.UUIDField()
    scope = serializers.ChoiceField(choices=["copy", "image", "concept"])
    instruction = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class ApproveSerializer(serializers.Serializer):
    revision_id = serializers.UUIDField()
    confirm_facts = serializers.BooleanField()
    confirm_asset_rights = serializers.BooleanField()


class RevokeSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class PublishConfigSerializer(serializers.Serializer):
    ad_account_id = serializers.UUIDField()
    page_id = serializers.RegexField(r"^[0-9]{1,64}$")
    campaign_name = serializers.CharField(max_length=120)
    adset_name = serializers.CharField(max_length=120)
    ad_name = serializers.CharField(max_length=120)
    daily_budget_krw = serializers.IntegerField(min_value=1, max_value=1_000_000)
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField(required=False, allow_null=True)
    country = serializers.ChoiceField(choices=["KR"])
    age_min = serializers.IntegerField(min_value=18, max_value=18)
    age_max = serializers.IntegerField(min_value=65, max_value=65)
    confirm_special_category_none = serializers.BooleanField()
    objective = serializers.ChoiceField(choices=["OUTCOME_TRAFFIC"])
    placement = serializers.ChoiceField(choices=["facebook_feed"])

    def validate(self, attrs):
        if not attrs["confirm_special_category_none"]:
            raise serializers.ValidationError(
                {"confirm_special_category_none": "특수 광고 카테고리를 확인해주세요."}
            )
        minimum = timezone.now() + timedelta(minutes=10)
        if attrs["start_time"] < minimum:
            raise serializers.ValidationError({"start_time": "시작 시각은 현재부터 10분 이후여야 합니다."})
        end = attrs.get("end_time")
        if end and (end <= attrs["start_time"] or end > attrs["start_time"] + timedelta(days=30)):
            raise serializers.ValidationError({"end_time": "종료 시각은 시작 이후 30일 이내여야 합니다."})
        return attrs


class RegistrationCreateSerializer(serializers.Serializer):
    channel = serializers.ChoiceField(choices=["manual", "meta_api"])
    publish_config = PublishConfigSerializer(required=False, allow_null=True)

    def validate(self, attrs):
        if attrs["channel"] == "meta_api" and not attrs.get("publish_config"):
            raise serializers.ValidationError({"publish_config": "Meta 등록 설정이 필요합니다."})
        return attrs


class PublishActionSerializer(serializers.Serializer):
    confirm_paused_creation = serializers.BooleanField()
    snapshot_hash = serializers.CharField(min_length=64, max_length=64)

    def validate_confirm_paused_creation(self, value):
        if not value:
            raise serializers.ValidationError("PAUSED 상태 등록을 확인해주세요.")
        return value


class RegistrationRetrySerializer(serializers.Serializer):
    snapshot_hash = serializers.CharField(min_length=64, max_length=64)
