import hashlib
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from apps.businesses.services import create_business
from apps.devices.models import Device

User = get_user_model()


class DeviceModelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="dev-owner@example.com",
            password="StrongPassword123!",
            full_name="Device Owner",
        )
        self.other_user = User.objects.create_user(
            email="dev-other@example.com",
            password="OtherPassword123!",
            full_name="Other Owner",
        )
        self.biz_a = create_business(owner=self.owner, name="Alpha Shop")
        self.biz_b = create_business(owner=self.owner, name="Beta Shop")
        self.sample_hash = hashlib.sha256(b"sample-256-bit-token").hexdigest()

    def test_create_device_and_scoped_manager(self):
        client_uuid = uuid.uuid4()
        device = Device.objects.create(
            business=self.biz_a,
            device_uuid=client_uuid,
            device_name="Counter Laptop #1",
            platform="Windows Chrome",
            device_token_hash=self.sample_hash,
        )
        device.full_clean()

        self.assertIsInstance(device.id, uuid.UUID)
        self.assertEqual(device.status, Device.Status.ACTIVE)
        self.assertIsNone(device.revoked_at)
        self.assertIsNotNone(device.registered_at)

        # BusinessScopedManager isolates devices per business
        self.assertEqual(list(Device.objects.for_business(self.biz_a)), [device])
        self.assertEqual(list(Device.objects.for_business(self.biz_b)), [])
        self.assertEqual(list(Device.objects.for_business(None)), [])
        self.assertEqual(list(Device.objects.for_owner(self.owner)), [device])
        self.assertEqual(list(Device.objects.for_owner(self.other_user)), [])

    def test_device_uuid_unique_per_business_only(self):
        shared_uuid = uuid.uuid4()
        Device.objects.create(
            business=self.biz_a,
            device_uuid=shared_uuid,
            device_name="Device A",
            device_token_hash=self.sample_hash,
        )

        # Same hardware UUID in a DIFFERENT business is allowed
        other_biz_device = Device.objects.create(
            business=self.biz_b,
            device_uuid=shared_uuid,
            device_name="Device B",
            device_token_hash=self.sample_hash,
        )
        self.assertEqual(other_biz_device.device_uuid, shared_uuid)

        # Duplicate hardware UUID in the SAME business raises IntegrityError
        with self.assertRaises(IntegrityError):
            Device.objects.create(
                business=self.biz_a,
                device_uuid=shared_uuid,
                device_name="Duplicate Device",
                device_token_hash=self.sample_hash,
            )

    def test_clean_validates_token_hash_and_device_name(self):
        bad_active = Device(
            business=self.biz_a,
            device_uuid=uuid.uuid4(),
            device_name="  ",
            device_token_hash="short",
            status=Device.Status.ACTIVE,
        )
        with self.assertRaises(ValidationError) as ctx:
            bad_active.full_clean()
        self.assertIn("device_name", ctx.exception.message_dict)
        self.assertIn("device_token_hash", ctx.exception.message_dict)

        bad_revoked = Device(
            business=self.biz_a,
            device_uuid=uuid.uuid4(),
            device_name="Revoked With Hash",
            device_token_hash=self.sample_hash,
            status=Device.Status.REVOKED,
        )
        with self.assertRaises(ValidationError) as ctx:
            bad_revoked.full_clean()
        self.assertIn("device_token_hash", ctx.exception.message_dict)

    def test_suspend_and_reactivate_lifecycle(self):
        device = Device.objects.create(
            business=self.biz_a,
            device_uuid=uuid.uuid4(),
            device_name="Tablet #1",
            device_token_hash=self.sample_hash,
        )

        device.suspend()
        device.refresh_from_db()
        self.assertEqual(device.status, Device.Status.SUSPENDED)
        self.assertEqual(device.device_token_hash, self.sample_hash)

        device.reactivate()
        device.refresh_from_db()
        self.assertEqual(device.status, Device.Status.ACTIVE)

    def test_revoke_is_terminal_and_clears_token_hash(self):
        device = Device.objects.create(
            business=self.biz_a,
            device_uuid=uuid.uuid4(),
            device_name="Lost Phone",
            device_token_hash=self.sample_hash,
        )

        device.revoke()
        device.refresh_from_db()
        self.assertEqual(device.status, Device.Status.REVOKED)
        self.assertIsNotNone(device.revoked_at)
        self.assertEqual(device.device_token_hash, "")

        with self.assertRaises(ValidationError):
            device.suspend()
        with self.assertRaises(ValidationError):
            device.reactivate()

    def test_mark_seen_and_permanent_delete_blocked(self):
        device = Device.objects.create(
            business=self.biz_a,
            device_uuid=uuid.uuid4(),
            device_name="POS Terminal",
            device_token_hash=self.sample_hash,
        )

        device.mark_seen()
        device.refresh_from_db()
        self.assertIsNotNone(device.last_seen_at)
        self.assertIsNone(device.last_sync_at)

        device.mark_seen(sync_completed=True)
        device.refresh_from_db()
        self.assertIsNotNone(device.last_sync_at)

        with self.assertRaises(ValidationError):
            device.delete()
        self.assertTrue(Device.objects.filter(id=device.id).exists())
