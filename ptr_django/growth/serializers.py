from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Product
from .validators import NEEDS, ROLES, normalize_url


class SubmissionSerializer(serializers.Serializer):
    url = serializers.CharField(max_length=1000)

    def validate_url(self, value):
        try:
            return normalize_url(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc


class ReceiptSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display")

    class Meta:
        model = Product
        fields = [
            "id",
            "url",
            "name",
            "status",
            "status_label",
            "public_note",
            "created_at",
            "updated_at",
        ]


class AdvertiserProductSerializer(ReceiptSerializer):
    latest_experiment = serializers.SerializerMethodField()

    def get_latest_experiment(self, obj):
        experiment = next(iter(obj.experiments.all()), None)
        if not experiment:
            return None
        return {
            "id": experiment.id,
            "name": experiment.name,
            "status": experiment.status,
            "has_meta_binding": hasattr(experiment, "meta_binding"),
        }

    class Meta(ReceiptSerializer.Meta):
        fields = [*ReceiptSerializer.Meta.fields, "latest_experiment"]


class VisitSerializer(serializers.Serializer):
    campaign = serializers.SlugField(max_length=80, required=False, allow_blank=True)
    tracking = serializers.UUIDField(required=False, allow_null=True)
    client_event_id = serializers.UUIDField(required=False, allow_null=True)


class MatchSerializer(serializers.Serializer):
    visit = serializers.UUIDField()
    role = serializers.ChoiceField(choices=ROLES)
    need = serializers.ChoiceField(choices=NEEDS)
