import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from . import maintenance_views


class MaintenanceApiTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="maintenance-admin", email="admin@example.invalid",
            password="Test-Only-Password-2026!",
        )
        self.user = get_user_model().objects.create_user(
            username="maintenance-user", password="Test-Only-Password-2026!",
        )
        self.temp = tempfile.TemporaryDirectory()
        self.backup_dir = Path(self.temp.name)
        self.job_dir = self.backup_dir / "jobs"
        self.backup_patch = patch.object(maintenance_views, "BACKUP_DIR", self.backup_dir)
        self.job_patch = patch.object(maintenance_views, "JOB_DIR", self.job_dir)
        self.backup_patch.start()
        self.job_patch.start()
        self.addCleanup(self.backup_patch.stop)
        self.addCleanup(self.job_patch.stop)
        self.addCleanup(self.temp.cleanup)

    def test_non_admin_cannot_list_or_start_maintenance(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("maintenance-backups"))
        self.assertEqual(response.status_code, 403)
        response = self.client.post(
            reverse("maintenance-start"),
            data=json.dumps({"action": "backup"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)

    def test_reset_requires_exact_confirmation(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("maintenance-start"),
            data=json.dumps({"action": "reset", "confirmation": "reset"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse((self.backup_dir / ".maintenance.lock").exists())

    @patch("core.maintenance_views.subprocess.Popen")
    def test_backup_job_is_queued_for_superuser(self, popen):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("maintenance-start"),
            data=json.dumps({"action": "backup"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 202)
        job_id = response.json()["job_id"]
        job_path = self.job_dir / f"{job_id}.json"
        self.assertTrue(job_path.is_file())
        self.assertEqual(json.loads(job_path.read_text(encoding="utf-8"))["status"], "queued")
        popen.assert_called_once()
