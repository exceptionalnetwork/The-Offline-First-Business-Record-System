from django.contrib import admin
from .models import Business, BusinessMembership


class BusinessMembershipInline(admin.TabularInline):
    model = BusinessMembership
    extra = 0
    readonly_fields = ("id", "created_at")
    can_delete = False


@admin.register(Business)
class BusinessAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "business_type", "currency_code", "currency_symbol", "is_active", "created_at")
    list_filter = ("is_active", "business_type", "currency_code")
    search_fields = ("name", "owner__email", "owner__full_name")
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = [BusinessMembershipInline]

    fieldsets = (
        (None, {"fields": ("id", "name", "owner", "business_type", "description")}),
        ("Currency & Localization", {"fields": ("currency_code", "currency_symbol")}),
        ("Settings & Toggles", {"fields": ("settings", "is_active")}),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )

    def has_delete_permission(self, request, obj=None):
        # Prevent hard deletion in admin portal; businesses must be deactivated
        return False


@admin.register(BusinessMembership)
class BusinessMembershipAdmin(admin.ModelAdmin):
    list_display = ("business", "user", "role", "status", "created_at")
    list_filter = ("role", "status")
    search_fields = ("business__name", "user__email", "user__full_name")
    readonly_fields = ("id", "created_at")
