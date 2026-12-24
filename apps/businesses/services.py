from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Business

# Security-sensitive keys must never be stored in Business.settings JSONField.
FORBIDDEN_SETTINGS_KEYS = frozenset(
    {
        "role",
        "roles",
        "permission",
        "permissions",
        "is_staff",
        "is_superuser",
        "owner",
        "owner_id",
        "access_control",
    }
)


def validate_business_settings(settings_data):
    """Validate that Business.settings is a dictionary free of security-sensitive keys."""
    if settings_data is None:
        return {}
    if not isinstance(settings_data, dict):
        raise ValidationError({"settings": "Business settings must be a JSON object."})

    forbidden_found = sorted(
        key for key in settings_data.keys() if isinstance(key, str) and key.lower() in FORBIDDEN_SETTINGS_KEYS
    )
    if forbidden_found:
        raise ValidationError(
            {
                "settings": (
                    "Security-sensitive keys are not allowed in business settings: "
                    f"{', '.join(forbidden_found)}."
                )
            }
        )
    return settings_data


def get_owned_businesses(owner, is_active=None):
    """Return businesses legally owned by the given user."""
    queryset = Business.objects.filter(owner=owner)
    if is_active is not None:
        queryset = queryset.filter(is_active=is_active)
    return queryset


@transaction.atomic
def create_business(owner, name, **fields):
    """
    Create a new Business and its active OWNER membership atomically.
    Applies field normalization and full model validation.
    """
    if "settings" in fields:
        fields["settings"] = validate_business_settings(fields["settings"])

    if "currency_code" in fields and fields["currency_code"] is not None:
        fields["currency_code"] = fields["currency_code"].strip().upper()

    if "currency_symbol" in fields and fields["currency_symbol"] is not None:
        fields["currency_symbol"] = fields["currency_symbol"].strip()

    if "name" in fields:
        fields.pop("name")

    # Never allow callers to override owner or is_active through arbitrary fields.
    fields.pop("owner", None)
    fields.pop("owner_id", None)
    fields.pop("is_active", None)

    business = Business.objects.create_business(owner=owner, name=name, **fields)
    business.full_clean()
    business.save()
    return business


@transaction.atomic
def update_business(business, **fields):
    """
    Update editable fields on an active Business.
    Prevents changing ownership, primary key, or activation status via edit.
    """
    if not business.is_active:
        raise ValidationError("Deactivated businesses cannot be edited.")

    editable_fields = {
        "name",
        "business_type",
        "description",
        "currency_code",
        "currency_symbol",
        "settings",
    }

    updated_fields = []
    for field, value in fields.items():
        if field not in editable_fields:
            continue

        if field == "name":
            if not value or not value.strip():
                raise ValidationError({"name": "A business name must be provided."})
            value = value.strip()
        elif field == "currency_code":
            value = (value or "").strip().upper()
        elif field == "currency_symbol":
            value = (value or "").strip()
        elif field == "settings":
            value = validate_business_settings(value)

        setattr(business, field, value)
        updated_fields.append(field)

    if updated_fields:
        business.full_clean()
        updated_fields.append("updated_at")
        business.save(update_fields=updated_fields)

    return business


@transaction.atomic
def deactivate_business(business):
    """Soft-deactivate a Business while preserving all historical records."""
    if business.is_active:
        business.deactivate()
    return business
