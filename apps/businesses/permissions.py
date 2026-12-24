from rest_framework.permissions import BasePermission

from .middleware import get_request_active_business
from .models import Business, BusinessMembership


class HasActiveBusiness(BasePermission):
    """Allows access only when the authenticated user has a valid active business selected."""

    message = "Please select an active business to continue."

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False
        return get_request_active_business(request) is not None


class IsBusinessOwner(BasePermission):
    """
    Object-level permission enforcing strict MVP ownership isolation.
    Works for both Business instances and records that carry a `business` relation.
    """

    message = "You do not have permission to access this business resource."

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        return bool(user and user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False

        business = obj if isinstance(obj, Business) else getattr(obj, "business", None)
        if business is None or not business.is_active:
            return False

        if business.owner_id != user.id:
            return False

        return BusinessMembership.objects.filter(
            business=business,
            user=user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        ).exists()
