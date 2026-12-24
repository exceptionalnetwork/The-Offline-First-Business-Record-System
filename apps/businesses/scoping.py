from django.core.exceptions import ValidationError
from django.db import models
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated

from .middleware import get_request_active_business
from .models import Business
from .permissions import HasActiveBusiness, IsBusinessOwner


class BusinessScopedQuerySet(models.QuerySet):
    """Fail-closed queryset helpers for models owned by a Business tenant."""

    def for_business(self, business):
        if business is None:
            return self.none()
        return self.filter(business=business)

    def for_owner(self, user):
        if not user or not getattr(user, "is_authenticated", False):
            return self.none()
        return self.filter(business__owner=user, business__is_active=True)


class BusinessScopedManager(models.Manager.from_queryset(BusinessScopedQuerySet)):
    """Reusable manager providing tenant-scoped query helpers for future apps."""


class BusinessScopedViewMixin:
    """
    DRF view mixin that enforces strict active-business isolation on tenant-owned endpoints.
    - Requires authentication, a selected active business, and ownership.
    - Filters querysets strictly to the active business.
    - Always binds created/updated objects to the active business, ignoring client overrides.
    """

    permission_classes = [IsAuthenticated, HasActiveBusiness, IsBusinessOwner]

    def get_active_business(self):
        business = get_request_active_business(self.request)
        if business is None:
            raise PermissionDenied("Please select an active business to continue.")
        return business

    def get_queryset(self):
        business = self.get_active_business()
        return super().get_queryset().filter(business=business)

    def perform_create(self, serializer):
        serializer.save(business=self.get_active_business())

    def perform_update(self, serializer):
        serializer.save(business=self.get_active_business())


def validate_same_business(business, *related_objects):
    """
    Ensure every provided related object belongs to the specified Business.
    Prevents cross-business foreign key references (ERD integrity rule).
    """
    if business is None:
        raise ValidationError("A target business is required to validate relationships.")

    target_business_id = business.id if isinstance(business, Business) else business

    for obj in related_objects:
        if obj is None:
            continue

        obj_business_id = obj.id if isinstance(obj, Business) else getattr(obj, "business_id", None)
        if obj_business_id is None:
            raise ValidationError(
                f"Related object '{obj}' is not associated with any business."
            )
        if obj_business_id != target_business_id:
            raise ValidationError(
                f"Cross-business relationship rejected: '{obj}' does not belong to the target business."
            )
