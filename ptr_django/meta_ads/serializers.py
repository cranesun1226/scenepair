from rest_framework import serializers

from meta_ads.models import MetaOAuthAttempt


class MetaConnectSerializer(serializers.Serializer):
    intent = serializers.ChoiceField(choices=MetaOAuthAttempt.Intent)


class AdAccountSelectSerializer(serializers.Serializer):
    external_id = serializers.RegexField(r"^(act_)?[0-9]{1,64}$")


class BindingSerializer(serializers.Serializer):
    campaign_id = serializers.UUIDField()
    confirm_exclusive = serializers.BooleanField()


class SyncSerializer(serializers.Serializer):
    experiment_id = serializers.IntegerField(min_value=1)


class DisconnectSerializer(serializers.Serializer):
    confirm = serializers.BooleanField()

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError("연결 해제를 확인해주세요.")
        return value
