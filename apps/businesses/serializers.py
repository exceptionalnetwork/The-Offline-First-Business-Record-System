from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Business
from .services import (
    create_business,
    update_business,
    validate_business_settings,
)


class BusinessSerializer(serializers.ModelSerializer):
    """Serializer for creating, reading, and editing a Business."""

    owner = serializers.UUIDField(source="owner_id", read_only=True)

    class Meta:
        model = Business
        fields = [
            "id",
            "owner",
            "name",
            "business_type",
            "description",
            "currency_code",
            "currency_symbol",
            "settings",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "owner", "is_active", "created_at", "updated_at"]

    def validate_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("A business name must be provided.")
        return cleaned

    def validate_currency_code(self, value):
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise serializers.ValidationError("Currency code must be a 3-letter ISO 4217 code (e.g., NGN, USD).")
        return cleaned

    def validate_currency_symbol(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("A currency symbol must be provided.")
        return cleaned

    def validate_settings(self, value):
        try:
            return validate_business_settings(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict.get("settings", exc.messages))

    def create(self, validated_data):
        owner = self.context["request"].user
        name = validated_data.pop("name")
        try:
            return create_business(owner=owner, name=name, **validated_data)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                exc.message_dict if hasattr(exc, "message_dict") else {"detail": exc.messages}
            )

    def update(self, instance, validated_data):
        try:
            return update_business(instance, **validated_data)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                exc.message_dict if hasattr(exc, "message_dict") else {"detail": exc.messages}
            )
