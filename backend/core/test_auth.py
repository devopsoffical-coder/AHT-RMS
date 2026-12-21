import json

from django.contrib.auth import get_user_model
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
