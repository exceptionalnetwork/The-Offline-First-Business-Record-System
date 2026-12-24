import uuid
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from apps.businesses.models import Business, BusinessMembership

User = get_user_model()


class BusinessModelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="owner@example.com",
            password="StrongPassword123!",
            full_name="Abdullahi Yahaya",
        )
        self.other_user = User.objects.create_user(
            email="other@example.com",
            password="OtherPassword123!",
            full_name="Other User",
        )

    def test_atomic_business_and_membership_creation(self):
        """Creating a business must atomically create an active OWNER membership."""
        business = Business.objects.create_business(
            owner=self.owner,
            name="Alpha Retail Ventures",
            business_type=Business.BusinessType.RETAIL,
        )

        self.assertIsInstance(business.id, uuid.UUID)
        self.assertEqual(business.owner, self.owner)
        self.assertEqual(business.name, "Alpha Retail Ventures")
        self.assertTrue(business.is_active)

        # Check atomic creation of BusinessMembership
        memberships = BusinessMembership.objects.filter(business=business)
        self.assertEqual(memberships.count(), 1)
        membership = memberships.first()
        self.assertEqual(membership.user, self.owner)
        self.assertEqual(membership.role, BusinessMembership.Role.OWNER)
        self.assertEqual(membership.status, BusinessMembership.Status.ACTIVE)
        self.assertIsInstance(membership.id, uuid.UUID)

    def test_currency_defaults_to_ngn_and_is_configurable(self):
        """Default currency must be NGN (₦), but configurable per business."""
        default_business = Business.objects.create_business(
            owner=self.owner,
            name="Default Currency Store",
        )
        self.assertEqual(default_business.currency_code, "NGN")
        self.assertEqual(default_business.currency_symbol, "₦")

        custom_business = Business.objects.create_business(
            owner=self.owner,
            name="USD Store",
            currency_code="USD",
            currency_symbol="$",
        )
        self.assertEqual(custom_business.currency_code, "USD")
        self.assertEqual(custom_business.currency_symbol, "$")

    def test_user_can_own_multiple_businesses(self):
        """A single owner can create and own multiple businesses with isolated memberships."""
        biz1 = Business.objects.create_business(owner=self.owner, name="Business One")
        biz2 = Business.objects.create_business(owner=self.owner, name="Business Two")

        self.assertEqual(self.owner.owned_businesses.count(), 2)
        self.assertEqual(self.owner.business_memberships.count(), 2)
        self.assertNotEqual(biz1.id, biz2.id)

    def test_membership_uniqueness_constraint(self):
        """A user cannot have duplicate memberships in the same business."""
        business = Business.objects.create_business(owner=self.owner, name="Unique Membership Store")

        with self.assertRaises(IntegrityError):
            BusinessMembership.objects.create(
                business=business,
                user=self.owner,
                role=BusinessMembership.Role.OWNER,
            )

    def test_owner_membership_consistency(self):
        """An OWNER membership cannot be assigned to someone who is not the legal owner."""
        business = Business.objects.create_business(owner=self.owner, name="Owner Consistency Store")

        mismatch_membership = BusinessMembership(
            business=business,
            user=self.other_user,
            role=BusinessMembership.Role.OWNER,
        )
        with self.assertRaises(ValidationError):
            mismatch_membership.full_clean()

    def test_enforce_owner_only_mvp_restriction(self):
        """Non-owner roles (MANAGER, CASHIER) must be rejected during MVP."""
        business = Business.objects.create_business(owner=self.owner, name="MVP Restrictions Store")

        manager_membership = BusinessMembership(
            business=business,
            user=self.other_user,
            role=BusinessMembership.Role.MANAGER,
        )
        with self.assertRaises(ValidationError) as ctx:
            manager_membership.full_clean()
        self.assertIn("role", ctx.exception.message_dict)

    def test_deactivation_behaviour_preserves_records(self):
        """Deactivating a business sets is_active to False without deleting records."""
        business = Business.objects.create_business(owner=self.owner, name="Store To Deactivate")
        biz_id = business.id

        business.deactivate()
        business.refresh_from_db()

        self.assertFalse(business.is_active)
        self.assertTrue(Business.objects.filter(id=biz_id).exists())
        self.assertTrue(BusinessMembership.objects.filter(business_id=biz_id).exists())

    def test_permanent_deletion_is_prevented(self):
        """Calling delete() on Business must raise ValidationError to protect historical records."""
        business = Business.objects.create_business(owner=self.owner, name="Undeletable Store")

        with self.assertRaises(ValidationError):
            business.delete()

    def test_business_settings_json_storage(self):
        """Business settings field stores flexible module toggles and preferences."""
        settings_payload = {
            "inventory_enabled": True,
            "services_enabled": False,
            "receipt_footer": "Thank you for shopping with us!",
        }
        business = Business.objects.create_business(
            owner=self.owner,
            name="Configurable Store",
            settings=settings_payload,
        )

        business.refresh_from_db()
        self.assertEqual(business.settings["inventory_enabled"], True)
        self.assertEqual(business.settings["services_enabled"], False)
        self.assertEqual(business.settings["receipt_footer"], "Thank you for shopping with us!")
