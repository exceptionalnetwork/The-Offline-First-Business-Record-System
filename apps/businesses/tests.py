import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.exceptions import PermissionDenied as DRFPermissionDenied
from rest_framework.test import APITestCase

from apps.businesses.middleware import ActiveBusinessMiddleware, get_request_active_business
from apps.businesses.models import Business, BusinessMembership
from apps.businesses.permissions import HasActiveBusiness, IsBusinessOwner
from apps.businesses.scoping import (
    BusinessScopedQuerySet,
    BusinessScopedViewMixin,
    validate_same_business,
)
from apps.businesses.services import (
    ACTIVE_BUSINESS_SESSION_KEY,
    clear_active_business,
    create_business,
    deactivate_business,
    get_active_business,
    set_active_business,
    update_business,
)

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



class BusinessServiceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="service-owner@example.com",
            password="StrongPassword123!",
            full_name="Service Owner",
        )
        self.other_user = User.objects.create_user(
            email="service-other@example.com",
            password="OtherPassword123!",
            full_name="Service Other",
        )

    def test_create_business_service_normalizes_and_creates_owner_membership(self):
        business = create_business(
            owner=self.owner,
            name="  Abdu Mart  ",
            currency_code="usd",
            currency_symbol=" $ ",
            settings={"inventory_enabled": True},
        )
        self.assertEqual(business.name, "Abdu Mart")
        self.assertEqual(business.currency_code, "USD")
        self.assertEqual(business.currency_symbol, "$")
        self.assertEqual(business.settings, {"inventory_enabled": True})
        self.assertTrue(
            BusinessMembership.objects.filter(
                business=business,
                user=self.owner,
                role=BusinessMembership.Role.OWNER,
                status=BusinessMembership.Status.ACTIVE,
            ).exists()
        )

    def test_create_business_service_ignores_owner_and_is_active_overrides(self):
        business = create_business(
            owner=self.owner,
            name="Protected Store",
            owner_id=self.other_user.id,
            is_active=False,
        )
        self.assertEqual(business.owner, self.owner)
        self.assertTrue(business.is_active)

    def test_create_business_service_rejects_forbidden_settings_keys(self):
        with self.assertRaises(ValidationError) as ctx:
            create_business(
                owner=self.owner,
                name="Bad Settings Store",
                settings={"permissions": ["all"]},
            )
        self.assertIn("settings", ctx.exception.message_dict)

    def test_update_business_service_updates_fields_and_blocks_deactivated(self):
        business = create_business(owner=self.owner, name="Original Name")
        updated = update_business(
            business,
            name="  Updated Name  ",
            business_type=Business.BusinessType.SALON,
            description="Hair and grooming services",
            currency_code="gbp",
            currency_symbol="£",
            owner=self.other_user,
            is_active=False,
        )
        self.assertEqual(updated.name, "Updated Name")
        self.assertEqual(updated.business_type, Business.BusinessType.SALON)
        self.assertEqual(updated.currency_code, "GBP")
        self.assertEqual(updated.currency_symbol, "£")
        # Owner and activation state cannot be altered via update_business
        self.assertEqual(updated.owner, self.owner)
        self.assertTrue(updated.is_active)

        deactivate_business(updated)
        self.assertFalse(updated.is_active)

        with self.assertRaises(ValidationError):
            update_business(updated, name="Should Fail")


class BusinessAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="api-owner@example.com",
            password="StrongPassword123!",
            full_name="API Owner",
        )
        self.other_user = User.objects.create_user(
            email="api-other@example.com",
            password="OtherPassword123!",
            full_name="API Other",
        )
        self.list_create_url = reverse("businesses:business-list-create")

    def test_unauthenticated_requests_are_rejected(self):
        response = self.client.get(self.list_create_url)
        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

        response = self.client.post(self.list_create_url, {"name": "Unauth Store"}, format="json")
        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_create_business_api_defaults_to_ngn_and_creates_owner_membership(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            self.list_create_url,
            {
                "name": "Kano Electronics",
                "business_type": Business.BusinessType.ELECTRONICS,
                "description": "Phones and accessories",
                "settings": {"inventory_enabled": True, "services_enabled": False},
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["name"], "Kano Electronics")
        self.assertEqual(response.data["currency_code"], "NGN")
        self.assertEqual(response.data["currency_symbol"], "₦")
        self.assertEqual(response.data["owner"], str(self.owner.id))
        self.assertTrue(response.data["is_active"])

        business = Business.objects.get(id=response.data["id"])
        self.assertEqual(business.memberships.filter(user=self.owner, role=BusinessMembership.Role.OWNER).count(), 1)

    def test_create_business_api_rejects_security_keys_and_invalid_currency(self):
        self.client.force_authenticate(user=self.owner)
        bad_settings = self.client.post(
            self.list_create_url,
            {"name": "Unsafe Store", "settings": {"roles": ["ADMIN"]}},
            format="json",
        )
        self.assertEqual(bad_settings.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("settings", bad_settings.data)

        bad_currency = self.client.post(
            self.list_create_url,
            {"name": "Bad Currency Store", "currency_code": "N1"},
            format="json",
        )
        self.assertEqual(bad_currency.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("currency_code", bad_currency.data)

    def test_edit_business_api_updates_fields_and_ignores_owner_override(self):
        business = create_business(owner=self.owner, name="Initial Shop")
        detail_url = reverse("businesses:business-detail-update", args=[business.id])

        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(
            detail_url,
            {
                "name": "Updated Shop",
                "currency_code": "usd",
                "currency_symbol": "$",
                "owner": str(self.other_user.id),
                "is_active": False,
                "settings": {"receipt_footer": "Thank you!"},
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        business.refresh_from_db()
        self.assertEqual(business.name, "Updated Shop")
        self.assertEqual(business.currency_code, "USD")
        self.assertEqual(business.currency_symbol, "$")
        self.assertEqual(business.owner, self.owner)
        self.assertTrue(business.is_active)
        self.assertEqual(business.settings, {"receipt_footer": "Thank you!"})

    def test_list_and_detail_are_scoped_to_owner(self):
        owner_biz = create_business(owner=self.owner, name="Owner Biz")
        other_biz = create_business(owner=self.other_user, name="Other Biz")

        self.client.force_authenticate(user=self.owner)
        list_resp = self.client.get(self.list_create_url)
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        returned_ids = [item["id"] for item in list_resp.data["results"]]
        self.assertEqual(returned_ids, [str(owner_biz.id)])

        other_detail_url = reverse("businesses:business-detail-update", args=[other_biz.id])
        self.assertEqual(self.client.get(other_detail_url).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.client.patch(other_detail_url, {"name": "Hacked"}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_deactivate_endpoint_and_http_delete_disallowed(self):
        business = create_business(owner=self.owner, name="Soft Delete Shop")
        detail_url = reverse("businesses:business-detail-update", args=[business.id])
        deactivate_url = reverse("businesses:business-deactivate", args=[business.id])

        self.client.force_authenticate(user=self.owner)
        delete_resp = self.client.delete(detail_url)
        self.assertEqual(delete_resp.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertTrue(Business.objects.filter(id=business.id).exists())

        # Non-owner cannot deactivate
        self.client.force_authenticate(user=self.other_user)
        self.assertEqual(self.client.post(deactivate_url).status_code, status.HTTP_404_NOT_FOUND)

        # Owner can deactivate; editing afterwards is blocked
        self.client.force_authenticate(user=self.owner)
        deact_resp = self.client.post(deactivate_url)
        self.assertEqual(deact_resp.status_code, status.HTTP_200_OK)
        self.assertFalse(deact_resp.data["is_active"])

        edit_after_deact = self.client.patch(detail_url, {"name": "Nope"}, format="json")
        self.assertEqual(edit_after_deact.status_code, status.HTTP_400_BAD_REQUEST)

        # Filtering by ?is_active=true excludes deactivated business
        active_list = self.client.get(f"{self.list_create_url}?is_active=true")
        self.assertEqual(active_list.data["results"], [])
        inactive_list = self.client.get(f"{self.list_create_url}?is_active=false")
        self.assertEqual([item["id"] for item in inactive_list.data["results"]], [str(business.id)])



class BusinessSwitchingTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="switch-owner@example.com",
            password="StrongPassword123!",
            full_name="Switch Owner",
        )
        self.other_user = User.objects.create_user(
            email="switch-other@example.com",
            password="OtherPassword123!",
            full_name="Switch Other",
        )
        self.biz_a = create_business(owner=self.owner, name="Business Alpha")
        self.biz_b = create_business(owner=self.owner, name="Business Beta")
        self.other_biz = create_business(owner=self.other_user, name="Other User Biz")
        self.active_url = reverse("businesses:business-active")
        self.factory = RequestFactory()

    def _attach_session(self, request, user):
        request.user = user
        request.session = {}
        return request

    def test_unauthenticated_switching_endpoints_rejected(self):
        select_url = reverse("businesses:business-select", args=[self.biz_a.id])
        self.assertIn(self.client.get(self.active_url).status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))
        self.assertIn(self.client.post(select_url).status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_select_and_switch_active_business(self):
        self.client.force_login(self.owner)

        # Initially no active business is selected
        resp = self.client.get(self.active_url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIsNone(resp.data["active_business"])

        # Select Business Alpha
        select_a = self.client.post(reverse("businesses:business-select", args=[self.biz_a.id]))
        self.assertEqual(select_a.status_code, status.HTTP_200_OK)
        self.assertEqual(select_a.data["active_business"]["id"], str(self.biz_a.id))
        self.assertEqual(self.client.session[ACTIVE_BUSINESS_SESSION_KEY], str(self.biz_a.id))

        # Verify GET /active/ returns Alpha
        active_resp = self.client.get(self.active_url)
        self.assertEqual(active_resp.data["active_business"]["id"], str(self.biz_a.id))

        # Switch to Business Beta
        select_b = self.client.post(reverse("businesses:business-select", args=[self.biz_b.id]))
        self.assertEqual(select_b.status_code, status.HTTP_200_OK)
        self.assertEqual(select_b.data["active_business"]["id"], str(self.biz_b.id))
        self.assertEqual(self.client.session[ACTIVE_BUSINESS_SESSION_KEY], str(self.biz_b.id))

    def test_cannot_select_other_users_or_deactivated_business(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("businesses:business-select", args=[self.biz_a.id]))

        # Non-owned business returns 404 and preserves current selection
        non_owned_resp = self.client.post(reverse("businesses:business-select", args=[self.other_biz.id]))
        self.assertEqual(non_owned_resp.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.session[ACTIVE_BUSINESS_SESSION_KEY], str(self.biz_a.id))

        # Deactivated owned business returns 400 and preserves current selection
        deactivate_business(self.biz_b)
        deact_resp = self.client.post(reverse("businesses:business-select", args=[self.biz_b.id]))
        self.assertEqual(deact_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.client.session[ACTIVE_BUSINESS_SESSION_KEY], str(self.biz_a.id))

    def test_deactivating_selected_business_clears_session(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("businesses:business-select", args=[self.biz_a.id]))

        deact_resp = self.client.post(reverse("businesses:business-deactivate", args=[self.biz_a.id]))
        self.assertEqual(deact_resp.status_code, status.HTTP_200_OK)
        self.assertNotIn(ACTIVE_BUSINESS_SESSION_KEY, self.client.session)

        active_resp = self.client.get(self.active_url)
        self.assertIsNone(active_resp.data["active_business"])

    def test_stale_malformed_and_cross_user_session_values_are_cleared(self):
        self.client.force_login(self.owner)

        # Malformed UUID in session
        session = self.client.session
        session[ACTIVE_BUSINESS_SESSION_KEY] = "not-a-uuid"
        session.save()
        resp = self.client.get(self.active_url)
        self.assertIsNone(resp.data["active_business"])
        self.assertNotIn(ACTIVE_BUSINESS_SESSION_KEY, self.client.session)

        # Cross-user business ID injected into session
        session = self.client.session
        session[ACTIVE_BUSINESS_SESSION_KEY] = str(self.other_biz.id)
        session.save()
        resp = self.client.get(self.active_url)
        self.assertIsNone(resp.data["active_business"])
        self.assertNotIn(ACTIVE_BUSINESS_SESSION_KEY, self.client.session)

    def test_switching_service_enforces_ownership_active_status_and_membership(self):
        request = self._attach_session(self.factory.get("/"), self.owner)

        with self.assertRaises(PermissionDenied):
            set_active_business(request, self.other_biz)

        deactivate_business(self.biz_b)
        with self.assertRaises(ValidationError):
            set_active_business(request, self.biz_b)

        # Suspend OWNER membership -> must be rejected
        membership = BusinessMembership.objects.get(business=self.biz_a, user=self.owner)
        membership.status = BusinessMembership.Status.SUSPENDED
        membership.save(update_fields=["status"])
        with self.assertRaises(PermissionDenied):
            set_active_business(request, self.biz_a)

        # Valid selection followed by clear helper
        membership.status = BusinessMembership.Status.ACTIVE
        membership.save(update_fields=["status"])
        self.assertEqual(set_active_business(request, self.biz_a), self.biz_a)
        self.assertEqual(get_active_business(request), self.biz_a)
        clear_active_business(request)
        self.assertIsNone(get_active_business(request))



class BusinessIsolationTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="iso-owner@example.com",
            password="StrongPassword123!",
            full_name="Isolation Owner",
        )
        self.other_user = User.objects.create_user(
            email="iso-other@example.com",
            password="OtherPassword123!",
            full_name="Isolation Other",
        )
        self.biz_a = create_business(owner=self.owner, name="Iso Alpha")
        self.biz_b = create_business(owner=self.owner, name="Iso Beta")
        self.other_biz = create_business(owner=self.other_user, name="Iso Other")
        self.factory = RequestFactory()
        self.middleware = ActiveBusinessMiddleware(lambda req: HttpResponse("ok"))

    def _make_request(self, user=None, session=None):
        request = self.factory.get("/")
        request.user = user if user is not None else AnonymousUser()
        request.session = session if session is not None else {}
        return request

    def test_middleware_attaches_active_business_and_handles_anonymous_and_stale(self):
        # Anonymous user -> None, no session lookup issues
        anon_req = self._make_request()
        self.middleware(anon_req)
        self.assertIsNone(anon_req.active_business)

        # Authenticated with valid active business
        valid_req = self._make_request(
            user=self.owner,
            session={ACTIVE_BUSINESS_SESSION_KEY: str(self.biz_a.id)},
        )
        self.middleware(valid_req)
        self.assertEqual(valid_req.active_business, self.biz_a)

        # Authenticated with cross-user business ID -> cleared and None
        cross_req = self._make_request(
            user=self.owner,
            session={ACTIVE_BUSINESS_SESSION_KEY: str(self.other_biz.id)},
        )
        self.middleware(cross_req)
        self.assertIsNone(cross_req.active_business)
        self.assertNotIn(ACTIVE_BUSINESS_SESSION_KEY, cross_req.session)

    def test_get_request_active_business_reevaluates_when_user_changes(self):
        req = self._make_request(
            user=AnonymousUser(),
            session={ACTIVE_BUSINESS_SESSION_KEY: str(self.biz_a.id)},
        )
        self.middleware(req)
        self.assertIsNone(req.active_business)

        # Simulate DRF setting request.user after Django middleware ran
        req.user = self.owner
        self.assertEqual(get_request_active_business(req), self.biz_a)

        # Switching to a different user invalidates the cached selection
        req.user = self.other_user
        self.assertIsNone(get_request_active_business(req))

    def test_has_active_business_permission(self):
        perm = HasActiveBusiness()

        anon_req = self._make_request()
        self.assertFalse(perm.has_permission(anon_req, None))

        no_biz_req = self._make_request(user=self.owner)
        self.assertFalse(perm.has_permission(no_biz_req, None))

        active_req = self._make_request(
            user=self.owner,
            session={ACTIVE_BUSINESS_SESSION_KEY: str(self.biz_a.id)},
        )
        self.assertTrue(perm.has_permission(active_req, None))

        # Deactivating selected business denies access on subsequent requests
        deactivate_business(self.biz_a)
        after_deact_req = self._make_request(
            user=self.owner,
            session={ACTIVE_BUSINESS_SESSION_KEY: str(self.biz_a.id)},
        )
        self.assertFalse(perm.has_permission(after_deact_req, None))

    def test_is_business_owner_permission_for_business_and_child_records(self):
        perm = IsBusinessOwner()
        child_a = SimpleNamespace(business=self.biz_a)
        child_other = SimpleNamespace(business=self.other_biz)

        owner_req = self._make_request(user=self.owner)
        other_req = self._make_request(user=self.other_user)
        anon_req = self._make_request()

        self.assertFalse(perm.has_permission(anon_req, None))
        self.assertTrue(perm.has_permission(owner_req, None))

        self.assertTrue(perm.has_object_permission(owner_req, None, self.biz_a))
        self.assertTrue(perm.has_object_permission(owner_req, None, child_a))
        self.assertFalse(perm.has_object_permission(owner_req, None, self.other_biz))
        self.assertFalse(perm.has_object_permission(owner_req, None, child_other))
        self.assertFalse(perm.has_object_permission(other_req, None, child_a))

        # Suspended membership denies access even if user is legal owner
        membership = BusinessMembership.objects.get(business=self.biz_a, user=self.owner)
        membership.status = BusinessMembership.Status.SUSPENDED
        membership.save(update_fields=["status"])
        self.assertFalse(perm.has_object_permission(owner_req, None, self.biz_a))

        # Deactivated business denies access
        membership.status = BusinessMembership.Status.ACTIVE
        membership.save(update_fields=["status"])
        deactivate_business(self.biz_a)
        self.assertFalse(perm.has_object_permission(owner_req, None, self.biz_a))

    def test_business_scoped_queryset_fails_closed_and_isolates_tenants(self):
        base_qs = BusinessScopedQuerySet(model=BusinessMembership)

        self.assertEqual(list(base_qs.for_business(None)), [])
        self.assertEqual(list(base_qs.for_owner(AnonymousUser())), [])
        self.assertEqual(list(base_qs.for_owner(None)), [])

        alpha_memberships = list(base_qs.for_business(self.biz_a))
        self.assertEqual(len(alpha_memberships), 1)
        self.assertEqual(alpha_memberships[0].business, self.biz_a)

        owner_memberships = set(base_qs.for_owner(self.owner).values_list("business_id", flat=True))
        self.assertEqual(owner_memberships, {self.biz_a.id, self.biz_b.id})

        # Deactivated business excluded from for_owner
        deactivate_business(self.biz_b)
        owner_memberships = set(base_qs.for_owner(self.owner).values_list("business_id", flat=True))
        self.assertEqual(owner_memberships, {self.biz_a.id})

    def test_business_scoped_view_mixin_filters_and_enforces_active_business(self):
        class BaseDummyView:
            def get_queryset(self):
                return BusinessMembership.objects.all()

        class ScopedDummyView(BusinessScopedViewMixin, BaseDummyView):
            pass

        view = ScopedDummyView()
        view.request = self._make_request(user=self.owner)
        with self.assertRaises(DRFPermissionDenied):
            view.get_queryset()

        view.request = self._make_request(
            user=self.owner,
            session={ACTIVE_BUSINESS_SESSION_KEY: str(self.biz_a.id)},
        )
        qs = view.get_queryset()
        self.assertEqual(set(qs.values_list("business_id", flat=True)), {self.biz_a.id})

        serializer = MagicMock()
        view.perform_create(serializer)
        serializer.save.assert_called_once_with(business=self.biz_a)

        serializer.reset_mock()
        view.perform_update(serializer)
        serializer.save.assert_called_once_with(business=self.biz_a)

        # Switching active business immediately switches visible queryset
        set_active_business(view.request, self.biz_b)
        view.request._active_business_user_id = None
        qs_b = view.get_queryset()
        self.assertEqual(set(qs_b.values_list("business_id", flat=True)), {self.biz_b.id})

    def test_validate_same_business_enforces_fk_boundary(self):
        same_record = SimpleNamespace(business_id=self.biz_a.id)
        other_record = SimpleNamespace(business_id=self.biz_b.id)
        missing_biz_record = SimpleNamespace()

        # Matching business, None, and matching Business/UUID pass
        validate_same_business(self.biz_a, same_record, None, self.biz_a)
        validate_same_business(self.biz_a.id, same_record)

        with self.assertRaises(ValidationError):
            validate_same_business(None, same_record)

        with self.assertRaises(ValidationError):
            validate_same_business(self.biz_a, other_record)

        with self.assertRaises(ValidationError):
            validate_same_business(self.biz_a, missing_biz_record)
