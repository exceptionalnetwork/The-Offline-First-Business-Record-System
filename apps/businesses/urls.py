from django.urls import path

from .views import (
    ActiveBusinessView,
    BusinessDeactivateView,
    BusinessDetailUpdateView,
    BusinessListCreateView,
    BusinessSelectView,
)

app_name = "businesses"

urlpatterns = [
    path("", BusinessListCreateView.as_view(), name="business-list-create"),
    path("active/", ActiveBusinessView.as_view(), name="business-active"),
    path("<uuid:business_id>/", BusinessDetailUpdateView.as_view(), name="business-detail-update"),
    path("<uuid:business_id>/select/", BusinessSelectView.as_view(), name="business-select"),
    path("<uuid:business_id>/deactivate/", BusinessDeactivateView.as_view(), name="business-deactivate"),
]
