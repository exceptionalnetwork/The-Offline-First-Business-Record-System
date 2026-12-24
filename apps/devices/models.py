import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.businesses.models import Business
from apps.businesses.scoping import BusinessScopedManager


class Device(models.Model):
    """
    Authorized client hardware device registered to a Business.
    Stores only the SHA-256 hash of the issued 256-bit device token.
    Devices cannot be permanently deleted; use suspend() or revoke() instead.
    """

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
        REVOKED = "REVOKED", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(
        Business,
        on_delete=models.CASCADE,
        related_name="devices",
    )
    device_uuid = models.UUIDField(
        db_index=True,
        help_text="Client-generated hardware UUID stored in IndexedDB.",
    )
    device_name = models.CharField(
        max_length=100,
        help_text="Friendly label (e.g., Counter Laptop #1).",
    )
    platform = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Client platform (e.g., Windows Chrome, Android PWA).",
    )
    device_token_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="SHA-256 hex digest of the issued 256-bit device token. Cleared on revocation.",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    registered_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    objects = BusinessScopedManager()

    class Meta:
        verbose_name = "Device"
        verbose_name_plural = "Devices"
        ordering = ["-registered_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "device_uuid"],
                name="unique_business_device_uuid",
            )
        ]

    def __str__(self):
        return f"{self.device_name} [{self.status}] ({self.business.name})"

    def clean(self):
        super().clean()
        errors = {}
        if self.device_name is not None and not self.device_name.strip():
            errors["device_name"] = "A device name must be provided."
        if self.status == self.Status.ACTIVE and len(self.device_token_hash or "") != 64:
            errors["device_token_hash"] = (
                "Active devices must have a valid 64-character SHA-256 token hash."
            )
        if self.status == self.Status.REVOKED and self.device_token_hash:
            errors["device_token_hash"] = "Revoked devices must not retain a token hash."
        if errors:
            raise ValidationError(errors)

    def suspend(self):
        """Temporarily suspend an active device without invalidating its token."""
        if self.status == self.Status.REVOKED:
            raise ValidationError("Revoked devices cannot be suspended.")
        if self.status != self.Status.SUSPENDED:
            self.status = self.Status.SUSPENDED
            self.save(update_fields=["status"])

    def reactivate(self):
        """Reactivate a suspended device. Revoked devices cannot be reactivated."""
        if self.status == self.Status.REVOKED:
            raise ValidationError("Revoked devices cannot be reactivated.")
        if not self.device_token_hash or len(self.device_token_hash) != 64:
            raise ValidationError("Cannot reactivate a device without a valid token hash.")
        if self.status != self.Status.ACTIVE:
            self.status = self.Status.ACTIVE
            self.save(update_fields=["status"])

    def revoke(self):
        """
        Permanently revoke the device (terminal state).
        Stamps revoked_at and clears device_token_hash immediately per Sync Spec v2.0.
        """
        if self.status != self.Status.REVOKED:
            self.status = self.Status.REVOKED
            self.revoked_at = timezone.now()
            self.device_token_hash = ""
            self.save(update_fields=["status", "revoked_at", "device_token_hash"])

    def mark_seen(self, sync_completed=False):
        """Update last_seen_at (and optionally last_sync_at) timestamps."""
        now = timezone.now()
        self.last_seen_at = now
        update_fields = ["last_seen_at"]
        if sync_completed:
            self.last_sync_at = now
            update_fields.append("last_sync_at")
        self.save(update_fields=update_fields)

    def delete(self, using=None, keep_parents=False):
        """
        Prevents permanent deletion to preserve historical transaction & sync audit trails.
        Use device.revoke() instead.
        """
        raise ValidationError(
            "Devices cannot be permanently deleted because they are linked to historical records. "
            "Use device.revoke() instead."
        )
