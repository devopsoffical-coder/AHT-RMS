import json

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase
from django.urls import reverse


class SessionAuthenticationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="rms-test-user",
            password="Test-Only-Password-2026!",
            first_name="RMS",
        )
        self.client = Client(enforce_csrf_checks=True)

    def csrf_token(self):
        response = self.client.get(reverse("auth-csrf"))
        self.assertEqual(response.status_code, 200)
        return self.client.cookies["csrftoken"].value

    def test_session_is_required_for_current_user(self):
        response = self.client.get(reverse("auth-me"))
        self.assertEqual(response.status_code, 401)

    def test_login_me_and_logout_flow(self):
        token = self.csrf_token()
        response = self.client.post(
            reverse("auth-login"),
            data=json.dumps({"username": self.user.username, "password": "Test-Only-Password-2026!"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["authenticated"])

        response = self.client.get(reverse("auth-me"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["username"], self.user.username)

        token = self.client.cookies["csrftoken"].value
        response = self.client.post(reverse("auth-logout"), HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 401)

    def test_login_rejects_invalid_credentials(self):
        token = self.csrf_token()
        response = self.client.post(
            reverse("auth-login"),
            data=json.dumps({"username": self.user.username, "password": "wrong-password"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 401)

    def test_login_requires_csrf(self):
        response = self.client.post(
            reverse("auth-login"),
            data=json.dumps({"username": self.user.username, "password": "Test-Only-Password-2026!"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)


class FirstRunSetupTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)

    def csrf_token(self):
        response = self.client.get(reverse("auth-csrf"))
        self.assertEqual(response.status_code, 200)
        return self.client.cookies["csrftoken"].value

    def payload(self):
        return {
            "company_name": "AHT Test Company",
            "first_name": "First Administrator",
            "username": "first-admin",
            "phone": "01000000000",
            "tax_number": "123456789",
            "address": "Cairo",
            "password": "Strong-Test-Password-2026!",
            "password_confirm": "Strong-Test-Password-2026!",
        }

    def test_empty_installation_requires_setup(self):
        response = self.client.get(reverse("auth-setup-status"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["setup_required"])

    def test_initial_setup_creates_company_and_superuser_once(self):
        token = self.csrf_token()
        response = self.client.post(
            reverse("auth-initial-setup"),
            data=json.dumps(self.payload()),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 201)
        user = get_user_model().objects.get(username="first-admin")
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_active)
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)
        with connection.cursor() as cursor:
            cursor.execute("SELECT company_name, tax_number, currency_code FROM company_profile WHERE id = 1")
            company = cursor.fetchone()
        self.assertEqual(company, ("AHT Test Company", "123456789", "EGP"))

        token = self.client.cookies["csrftoken"].value
        duplicate = self.client.post(
            reverse("auth-initial-setup"),
            data=json.dumps(self.payload()),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_initial_setup_rejects_mismatched_password_confirmation(self):
        payload = self.payload()
        payload["password_confirm"] = "Different-Password-2026!"
        response = self.client.post(
            reverse("auth-initial-setup"),
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(get_user_model().objects.exists())
