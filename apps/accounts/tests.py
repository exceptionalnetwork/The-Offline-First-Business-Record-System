from django.contrib.auth import get_user_model
from django.test import TestCase

User = get_user_model()


class UserModelTests(TestCase):
    def test_create_user_successful(self):
        email = "businessowner@example.com"
        password = "SecurePassword123!"
        full_name = "Abdullahi Yahaya"
        user = User.objects.create_user(email=email, password=password, full_name=full_name)

        self.assertEqual(user.email, email)
        self.assertEqual(user.full_name, full_name)
        self.assertTrue(user.check_password(password))
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertIsNotNone(user.id)

    def test_create_user_without_email_raises_value_error(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password="SecurePassword123!", full_name="No Email User")

    def test_create_superuser_successful(self):
        email = "admin@example.com"
        password = "AdminPassword123!"
        full_name = "System Administrator"
        admin_user = User.objects.create_superuser(email=email, password=password, full_name=full_name)

        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_superuser)
        self.assertTrue(admin_user.is_active)

    def test_user_str_representation(self):
        user = User(email="test@example.com", full_name="Test Owner")
        self.assertEqual(str(user), "Test Owner (test@example.com)")



class AuthAPITests(TestCase):
    def setUp(self):
        from django.urls import reverse
        from rest_framework.test import APIClient

        self.client = APIClient()
        self.register_url = reverse("accounts:register")
        self.login_url = reverse("accounts:login")
        self.logout_url = reverse("accounts:logout")
        self.me_url = reverse("accounts:me")
        self.existing_user = User.objects.create_user(
            email="existing@example.com",
            password="StrongPassword123!",
            full_name="Existing Owner",
            phone_number="+2348000000001",
        )

    def test_register_creates_user_starts_session_and_ignores_privilege_fields(self):
        response = self.client.post(
            self.register_url,
            {
                "email": "  NewOwner@Example.com  ",
                "full_name": "New Owner",
                "phone_number": " +2348012345678 ",
                "password": "VeryStrongPassword99!",
                "password_confirm": "VeryStrongPassword99!",
                "is_staff": True,
                "is_superuser": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["email"], "newowner@example.com")
        self.assertEqual(response.data["full_name"], "New Owner")
        self.assertEqual(response.data["phone_number"], "+2348012345678")

        created = User.objects.get(email="newowner@example.com")
        self.assertFalse(created.is_staff)
        self.assertFalse(created.is_superuser)

        # User is already authenticated in session
        me_resp = self.client.get(self.me_url)
        self.assertEqual(me_resp.status_code, 200)
        self.assertEqual(me_resp.data["id"], str(created.id))

    def test_register_rejects_duplicate_email_mismatch_and_weak_password(self):
        dup = self.client.post(
            self.register_url,
            {
                "email": "EXISTING@example.com",
                "full_name": "Dup User",
                "password": "StrongPassword123!",
                "password_confirm": "StrongPassword123!",
            },
            format="json",
        )
        self.assertEqual(dup.status_code, 400)
        self.assertIn("email", dup.data)

        mismatch = self.client.post(
            self.register_url,
            {
                "email": "mismatch@example.com",
                "full_name": "Mismatch User",
                "password": "StrongPassword123!",
                "password_confirm": "DifferentPassword123!",
            },
            format="json",
        )
        self.assertEqual(mismatch.status_code, 400)
        self.assertIn("password_confirm", mismatch.data)

        weak = self.client.post(
            self.register_url,
            {
                "email": "weak@example.com",
                "full_name": "Weak User",
                "password": "123",
                "password_confirm": "123",
            },
            format="json",
        )
        self.assertEqual(weak.status_code, 400)
        self.assertIn("password", weak.data)

    def test_login_authenticates_and_clears_stale_active_business(self):
        from apps.businesses.services import ACTIVE_BUSINESS_SESSION_KEY

        session = self.client.session
        session[ACTIVE_BUSINESS_SESSION_KEY] = "stale-business-id"
        session.save()

        resp = self.client.post(
            self.login_url,
            {"email": "EXISTING@example.com", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["id"], str(self.existing_user.id))
        self.assertNotIn(ACTIVE_BUSINESS_SESSION_KEY, self.client.session)

    def test_login_rejects_bad_credentials_and_inactive_user(self):
        bad_pw = self.client.post(
            self.login_url,
            {"email": "existing@example.com", "password": "WrongPassword!"},
            format="json",
        )
        self.assertEqual(bad_pw.status_code, 400)

        unknown = self.client.post(
            self.login_url,
            {"email": "nobody@example.com", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(unknown.status_code, 400)

        self.existing_user.is_active = False
        self.existing_user.save(update_fields=["is_active"])
        inactive = self.client.post(
            self.login_url,
            {"email": "existing@example.com", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(inactive.status_code, 400)

    def test_logout_clears_session_and_active_business(self):
        from apps.businesses.services import ACTIVE_BUSINESS_SESSION_KEY

        # Unauthenticated logout rejected
        self.assertIn(self.client.post(self.logout_url).status_code, (401, 403))

        self.client.force_login(self.existing_user)
        session = self.client.session
        session[ACTIVE_BUSINESS_SESSION_KEY] = "some-business-id"
        session.save()

        resp = self.client.post(self.logout_url)
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(ACTIVE_BUSINESS_SESSION_KEY, self.client.session)

        # Subsequent request to /me/ is unauthenticated
        self.assertIn(self.client.get(self.me_url).status_code, (401, 403))

    def test_me_profile_retrieve_and_update_restrictions(self):
        self.assertIn(self.client.get(self.me_url).status_code, (401, 403))

        self.client.force_login(self.existing_user)
        get_resp = self.client.get(self.me_url)
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.data["email"], "existing@example.com")

        patch_resp = self.client.patch(
            self.me_url,
            {
                "full_name": "Updated Owner Name",
                "phone_number": "+2348099999999",
                "email": "hijacked@example.com",
                "is_staff": True,
                "is_superuser": True,
            },
            format="json",
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.existing_user.refresh_from_db()
        self.assertEqual(self.existing_user.full_name, "Updated Owner Name")
        self.assertEqual(self.existing_user.phone_number, "+2348099999999")
        self.assertEqual(self.existing_user.email, "existing@example.com")
        self.assertFalse(self.existing_user.is_staff)
        self.assertFalse(self.existing_user.is_superuser)

        # PUT is disallowed (only GET/PATCH)
        put_resp = self.client.put(self.me_url, {"full_name": "No Put"}, format="json")
        self.assertEqual(put_resp.status_code, 405)
