from rest_framework import serializers

from .services.contracts import NOTICE_VERSION


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: "지원하지 않는 필드입니다." for key in sorted(unknown)})
        return super().to_internal_value(data)


class QuoteSerializer(StrictSerializer):
    preparation_id = serializers.UUIDField()
    batch_id = serializers.UUIDField()


class ConfirmationsSerializer(StrictSerializer):
    facts = serializers.BooleanField()
    rights = serializers.BooleanField()
    amount_and_cancel = serializers.BooleanField()
    future_visibility = serializers.BooleanField()
    test_only = serializers.BooleanField()

    def validate(self, attrs):
        if not all(attrs.values()):
            raise serializers.ValidationError("필수 확인 사항에 모두 동의해주세요.")
        return attrs


class OrderCreateSerializer(StrictSerializer):
    quote_id = serializers.UUIDField()
    quote_hash = serializers.CharField(min_length=64, max_length=64)
    preparation_version = serializers.IntegerField(min_value=1)
    notice_version = serializers.CharField(max_length=64)
    confirmations = ConfirmationsSerializer()

    def validate_notice_version(self, value):
        if value != NOTICE_VERSION:
            raise serializers.ValidationError("최신 참가 안내를 다시 확인해주세요.")
        return value


class ConfirmPaymentSerializer(StrictSerializer):
    payment_key = serializers.CharField(min_length=1, max_length=200)
    provider_order_id = serializers.CharField(min_length=1, max_length=64)
    amount = serializers.IntegerField(min_value=1, max_value=30_000)


class CancelOrderSerializer(StrictSerializer):
    confirm_whole_order = serializers.BooleanField()
    reason = serializers.ChoiceField(choices=["user_cancelled"])
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)

    def validate_confirm_whole_order(self, value):
        if not value:
            raise serializers.ValidationError("주문 전체 취소를 확인해주세요.")
        return value


class EmptySerializer(StrictSerializer):
    pass
