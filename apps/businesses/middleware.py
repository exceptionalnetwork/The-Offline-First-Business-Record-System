from .services import ACTIVE_BUSINESS_SESSION_KEY, get_active_business


def get_request_active_business(request):
    """
    Resolve and cache the active business for the current request user.
    If request.user changed after middleware ran (e.g., DRF authentication),
    re-evaluates safely against the current user.
    """
    user = getattr(request, "user", None)
    user_id = user.id if user and getattr(user, "is_authenticated", False) else None

    if hasattr(request, "_active_business_user_id") and request._active_business_user_id == user_id:
        return getattr(request, "active_business", None)

    business = get_active_business(request) if user_id is not None else None
    request.active_business = business
    request._active_business_user_id = user_id
    return business


class ActiveBusinessMiddleware:
    """
    Attaches `request.active_business` for authenticated requests with a selected business.
    Avoids database queries when no user is logged in or no business is stored in the session.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and getattr(user, "is_authenticated", False) and ACTIVE_BUSINESS_SESSION_KEY in request.session:
            request.active_business = get_active_business(request)
            request._active_business_user_id = user.id
        else:
            request.active_business = None
            request._active_business_user_id = user.id if user and getattr(user, "is_authenticated", False) else None

        return self.get_response(request)
