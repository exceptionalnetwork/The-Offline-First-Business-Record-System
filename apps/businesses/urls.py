from django.urls import path

from .views import (
    BusinessDeactivateView,
    BusinessDetailUpdateView,
    BusinessListCreateView,
)

app_name = "businesses"

urlpatterns = [
    path("", BusinessListCreateView.as_view(), name="business-list-create"),
    path("<uuid:business_id>/", BusinessDetailUpdateView.as_view(), name="business-detail-update"),
    path("<uuid:business_id>/deactivate/", BusinessDeactivateView.as_view(), name="business-deactivate"),
]
