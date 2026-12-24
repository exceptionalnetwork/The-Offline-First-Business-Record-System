import uuid
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction


class BusinessManager(models.Manager):
    """Custom manager providing atomic business and owner-membership creation."""

    @transaction.atomic
    def create_business(self, owner, name, **extra_fields):
        """
        Creates a Business and its corresponding OWNER BusinessMembership atomically.
        Guarantees that every business has an associated active owner membership.
        """
        if not owner:
            raise ValueError("An owner user must be provided to create a business.")
        if not name or not name.strip():
            raise ValueError("A business name must be provided.")

        business = self.create(owner=owner, name=name.strip(), **extra_fields)
        BusinessMembership.objects.create(
            business=business,
            user=owner,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )
        return business


class Business(models.Model):
    """
    Central tenant container for a business.
    Every operational record (catalog, sales, inventory, customers, expenses) is isolated to a Business.
    """

    class BusinessType(models.TextChoices):
        RETAIL = "RETAIL", "Retail Shop"
        SUPERMARKET = "SUPERMARKET", "Supermarket / Provision Store"
        FASHION = "FASHION", "Fashion & Boutique"
        ELECTRONICS = "ELECTRONICS", "Electronics & Phone Accessories"
        SALON = "SALON", "Salon & Barbershop"
        SERVICES = "SERVICES", "Service-based Business"
        DISTRIBUTOR = "DISTRIBUTOR", "Wholesale / Distribution"
        OTHER = "OTHER", "Other Business"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_businesses",
        help_text="User account that legally owns this business.",
    )
    name = models.CharField(max_length=255, db_index=True)
    business_type = models.CharField(
        max_length=50,
        choices=BusinessType.choices,
        default=BusinessType.RETAIL,
    )
    description = models.TextField(blank=True, default="")

    # Financial localization - Default is NGN (₦) as per specification adjustment
    currency_code = models.CharField(
        max_length=3,
        default="NGN",
        help_text="ISO 4217 currency code (e.g., NGN, USD, GBP, EUR).",
    )
    currency_symbol = models.CharField(
        max_length=10,
        default="₦",
        help_text="Display currency symbol (e.g., ₦, $, £, €).",
    )

    # Flexible module configuration and preferences (non-security settings)
    settings = models.JSONField(
        default=dict,
        blank=True,
        help_text="Module configuration and business preferences (e.g., inventory_tracking, receipt_notes).",
    )

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = BusinessManager()

    class Meta:
        verbose_name = "Business"
        verbose_name_plural = "Businesses"
        ordering = ["name"]

    def __str__(self):
        status_suffix = "" if self.is_active else " [Deactivated]"
        return f"{self.name} ({self.currency_code}){status_suffix}"

    def deactivate(self):
        """
        Safely deactivates the business without deleting historical transactions or audit records.
        """
        self.is_active = False
        self.save(update_fields=["is_active", "updated_at"])

    def delete(self, using=None, keep_parents=False):
        """
        Prevents accidental permanent deletion.
        Businesses must be deactivated rather than permanently deleted to preserve historical integrity.
        """
        raise ValidationError(
            "Businesses cannot be permanently deleted as this breaks historical financial records. "
            "Use business.deactivate() instead."
        )


class BusinessMembership(models.Model):
    """
    Associates users with businesses.
    In the MVP, this enforces the owner-only requirement while preserving roles for future expansion.
    """

    class Role(models.TextChoices):
        OWNER = "OWNER", "Owner"
        MANAGER = "MANAGER", "Manager"
        CASHIER = "CASHIER", "Cashier"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(
        Business,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="business_memberships",
    )
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.OWNER,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Business Membership"
        verbose_name_plural = "Business Memberships"
        constraints = [
            models.UniqueConstraint(
                fields=["business", "user"],
                name="unique_business_user_membership",
            )
        ]

    def __str__(self):
        return f"{self.user.email} - {self.business.name} ({self.role})"

    def clean(self):
        super().clean()
        # Enforce owner-only MVP requirement:
        # Prevent assigning non-OWNER roles or memberships to non-owners in MVP
        if self.role != self.Role.OWNER:
            raise ValidationError(
                {"role": "Non-owner roles (Manager, Cashier) are not permitted in the MVP. Only OWNER is supported."}
            )
        if self.business_id and self.user_id:
            if self.role == self.Role.OWNER and self.business.owner_id != self.user_id:
                raise ValidationError(
                    {"user": "The OWNER membership must be held by the legal owner of the business."}
                )
