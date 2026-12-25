from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory
from rest_framework.test import APIClient, APITestCase

from .models import AuditLog
from .network_middleware import NetworkConfigurationMiddleware


class NetworkSettingsApiTests(APITestCase):
    def setUp(self):
        suffix = uuid4().hex[:10]
        self.admin = get_user_model().objects.create_superuser(
            username=f"network-admin-{suffix}",
            email=f"network-admin-{suffix}@example.test",
            password="Strong-Network-Password-2026!",
        )
        self.operator = get_user_model().objects.create_user(
            username=f"network-operator-{suffix}",
            password="Strong-Operator-Password-2026!",
        )
        self.admin_client = APIClient()
        self.admin_client.force_authenticate(user=self.admin)
        self.operator_client = APIClient()
        self.operator_client.force_authenticate(user=self.operator)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE network_configurations
                SET allowed_hosts = '[]'::jsonb, trusted_origins = '[]'::jsonb,
                    public_base_url = '', updated_by_id = NULL, updated_at = NOW()
                WHERE id = 1
                """
            )
        NetworkConfigurationMiddleware.invalidate_cache()

    def tearDown(self):
        NetworkConfigurationMiddleware.invalidate_cache()
        super().tearDown()

    def test_superuser_can_save_network_hosts_and_apply_them_to_requests(self):
        payload = {
            "allowed_hosts": ["192.168.1.100", "aht-server"],
            "trusted_origins": [
                "http://192.168.1.100:8081",
                "http://aht-server:8081",
            ],
            "public_base_url": "http://192.168.1.100:8081",
        }
        response = self.admin_client.put(
            "/api/system/network-settings/", payload, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["allowed_hosts"], payload["allowed_hosts"])
        self.assertEqual(response.data["trusted_origins"], payload["trusted_origins"])
        self.assertFalse(response.data["app_port_editable"])

        lan_client = APIClient()
        health = lan_client.get("/api/health/", HTTP_HOST="192.168.1.100")
        self.assertEqual(health.status_code, 200, health.content.decode())

        self.assertTrue(AuditLog.objects.filter(
            entity_type="network_configuration", entity_id=1, action="updated",
        ).exists())

    def test_middleware_loads_database_hosts_before_django_host_validation(self):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE network_configurations
                SET allowed_hosts = %s::jsonb, trusted_origins = %s::jsonb
                WHERE id = 1
                """,
                ['["192.168.1.110"]', '["http://192.168.1.110:8081"]'],
            )
        NetworkConfigurationMiddleware.invalidate_cache()
        request = RequestFactory().get("/", HTTP_HOST="192.168.1.110")
        middleware = NetworkConfigurationMiddleware(lambda req: HttpResponse(req.get_host()))
        response = middleware(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), "192.168.1.110")
        self.assertIn("http://192.168.1.110:8081", settings.CSRF_TRUSTED_ORIGINS)
        NetworkConfigurationMiddleware.invalidate_cache()

    def test_non_superuser_cannot_read_or_change_network_settings(self):
        read_response = self.operator_client.get("/api/system/network-settings/")
        self.assertEqual(read_response.status_code, 403)
        write_response = self.operator_client.put(
            "/api/system/network-settings/",
            {"allowed_hosts": ["192.168.1.101"], "trusted_origins": []},
            format="json",
        )
        self.assertEqual(write_response.status_code, 403)

    def test_network_settings_reject_wildcards_and_unlisted_origins(self):
        wildcard = self.admin_client.put(
            "/api/system/network-settings/",
            {"allowed_hosts": ["*"], "trusted_origins": [], "public_base_url": ""},
            format="json",
        )
        self.assertEqual(wildcard.status_code, 400)

        unlisted_origin = self.admin_client.put(
            "/api/system/network-settings/",
            {
                "allowed_hosts": ["192.168.1.102"],
                "trusted_origins": ["http://192.168.1.103:8081"],
                "public_base_url": "",
            },
            format="json",
        )
        self.assertEqual(unlisted_origin.status_code, 400)
