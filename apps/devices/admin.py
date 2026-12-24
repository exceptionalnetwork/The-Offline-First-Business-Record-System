from django.contrib import admin

from .models import Device


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("device_name", "business", "platform", "status", "last_sync_at", "last_seen_at", "registered_at")
    list_filter = ("status", "business")
    search_fields = ("device_name", "device_uuid", "platform", "business__name")
    readonly_fields = (
        "id",
        "device_uuid",
        "device_token_hash",
        "last_sync_at",
        "last_seen_at",
        "registered_at",
        "revoked_at",
    )

    fieldsets = (
        (None, {"fields": ("id", "business", "device_uuid", "device_name", "platform")}),
        ("Security & Status", {"fields": ("status", "device_token_hash", "revoked_at")}),
        ("Activity Timestamps", {"fields": ("registered_at", "last_seen_at", "last_sync_at")}),
    )

    def has_delete_permission(self, request, obj=None):
        # Preserve historical audit trail; devices must be revoked rather than deleted
        return False
