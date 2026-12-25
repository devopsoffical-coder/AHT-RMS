import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.db import connection
from django.test import TransactionTestCase

from .management.commands import rms_maintenance


class MaintenanceResetPreservesSystemMetadataTests(TransactionTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.backup_dir = Path(self.temp.name)
        self.job_dir = self.backup_dir / "jobs"
        self.backup_patch = patch.object(rms_maintenance, "BACKUP_DIR", self.backup_dir)
        self.job_patch = patch.object(rms_maintenance, "JOB_DIR", self.job_dir)
        self.backup_patch.start()
        self.job_patch.start()

    def tearDown(self):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE network_configurations
                SET allowed_hosts = '[]'::jsonb, trusted_origins = '[]'::jsonb,
                    public_base_url = '', updated_by_id = NULL, updated_at = NOW()
                WHERE id = 1
                """
            )
        self.backup_patch.stop()
        self.job_patch.stop()
        self.temp.cleanup()
        super().tearDown()

    @patch("core.management.commands.rms_maintenance.make_backup")
    def test_reset_removes_business_data_but_preserves_permissions_and_network_config(self, make_backup):
        suffix = uuid4().hex[:10]
        user = get_user_model().objects.create_user(
            username=f"reset-user-{suffix}", password="Reset-Test-Password-2026!",
        )
        group = Group.objects.create(name=f"reset-role-{suffix}")
        content_type, _ = ContentType.objects.get_or_create(
            app_label="core", model="returnheader",
        )
        permission, _ = Permission.objects.get_or_create(
            content_type=content_type, codename="view_returnheader",
            defaults={"name": "Can view return header"},
        )
        group.permissions.add(permission)
        user.groups.add(group)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE network_configurations
                SET allowed_hosts = %s::jsonb,
                    trusted_origins = %s::jsonb,
                    public_base_url = %s, updated_by_id = %s
                WHERE id = 1
                """,
                ['["192.168.1.150"]', '["http://192.168.1.150:8081"]',
                 "http://192.168.1.150:8081", user.pk],
            )

        make_backup.return_value = {
            "id": "verified-reset-backup", "verified": True,
            "format": "postgres-custom", "size_bytes": 1,
        }
        job_id = uuid4().hex
        call_command("rms_maintenance", "reset", job_id=job_id)

        self.assertFalse(get_user_model().objects.filter(pk=user.pk).exists())
        self.assertFalse(Group.objects.filter(pk=group.pk).exists())
        self.assertTrue(ContentType.objects.filter(pk=content_type.pk).exists())
        self.assertTrue(Permission.objects.filter(pk=permission.pk).exists())
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT allowed_hosts, trusted_origins, public_base_url, updated_by_id FROM network_configurations WHERE id = 1"
            )
            row = cursor.fetchone()
        self.assertEqual(json.loads(row[0]) if isinstance(row[0], str) else row[0], ["192.168.1.150"])
        self.assertEqual(json.loads(row[1]) if isinstance(row[1], str) else row[1], ["http://192.168.1.150:8081"])
        self.assertEqual(row[2], "http://192.168.1.150:8081")
        self.assertIsNone(row[3])
        job = self.job_dir / f"{job_id}.json"
        self.assertTrue(job.is_file())
