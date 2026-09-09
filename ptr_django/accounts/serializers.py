import unicodedata

from rest_framework import serializers

from .models import ConsentDocument, OAuthAttempt


class OAuthStartSerializer(serializers.Serializer):
    intent = serializers.ChoiceField(choices=OAuthAttempt.Intent, default=OAuthAttempt.Intent.LOGIN)
    return_to = serializers.CharField(max_length=300, required=False)


class ConsentInputSerializer(serializers.Serializer):
    key = serializers.ChoiceField(choices=ConsentDocument.Key)
    version = serializers.CharField(max_length=40)
    accepted = serializers.BooleanField()


class SignupSerializer(serializers.Serializer):
    display_name = serializers.CharField(max_length=30, trim_whitespace=True)
    consents = ConsentInputSerializer(many=True)

    def validate_display_name(self, value):
        value = unicodedata.normalize("NFC", value.strip())
        if not value:
            raise serializers.ValidationError("표시 이름을 입력해주세요.")
        if len(value) > 30 or any(unicodedata.category(char).startswith("C") for char in value):
            raise serializers.ValidationError("표시 이름은 줄바꿈 없이 30자 이내로 입력해주세요.")
        return value

    def validate_consents(self, value):
        if any(not item["accepted"] for item in value):
            raise serializers.ValidationError("필수 항목에 동의해주세요.")
        keys = [item["key"] for item in value]
        if len(keys) != len(set(keys)):
            raise serializers.ValidationError("동의 항목이 중복되었습니다.")
        return value


class ProfileSerializer(serializers.Serializer):
    display_name = serializers.CharField(max_length=30, trim_whitespace=True)

    def validate_display_name(self, value):
        return SignupSerializer().validate_display_name(value)
