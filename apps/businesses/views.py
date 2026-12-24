from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import BusinessSerializer
from .services import deactivate_business, get_owned_businesses


class BusinessListCreateView(generics.ListCreateAPIView):
    """
    GET  /api/businesses/ - List businesses owned by the authenticated user.
    POST /api/businesses/ - Create a new business and its active OWNER membership.

    Optional query parameter: ?is_active=true|false
    """

    serializer_class = BusinessSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        is_active_param = self.request.query_params.get("is_active")
        is_active = None
        if is_active_param is not None:
            normalized = is_active_param.strip().lower()
            if normalized in ("true", "1"):
                is_active = True
            elif normalized in ("false", "0"):
                is_active = False
        return get_owned_businesses(self.request.user, is_active=is_active)


class BusinessDetailUpdateView(generics.RetrieveUpdateAPIView):
    """
    GET       /api/businesses/<id>/ - Retrieve an owned business.
    PUT/PATCH /api/businesses/<id>/ - Edit an active owned business.

    DELETE is intentionally disallowed to preserve historical records.
    Use POST /api/businesses/<id>/deactivate/ instead.
    """

    serializer_class = BusinessSerializer
    permission_classes = [IsAuthenticated]
    lookup_url_kwarg = "business_id"

    def get_queryset(self):
        return get_owned_businesses(self.request.user)


class BusinessDeactivateView(APIView):
    """
    POST /api/businesses/<id>/deactivate/ - Soft-deactivate an owned business.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = generics.get_object_or_404(
            get_owned_businesses(request.user),
            pk=business_id,
        )
        deactivate_business(business)
        serializer = BusinessSerializer(business, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)
