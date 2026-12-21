import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .ai_assistant import ProviderUnavailable, _answer


class AIAssistantTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user(username="ai-test", password="Safe-test-password-12345")
        self.client.force_authenticate(self.user)

    def test_chat_requires_last_user_message(self):
        response = self.client.post("/api/ai/chat/", {"messages": [{"role": "assistant", "content": "hello"}]}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_chat_rejects_oversized_message(self):
        response = self.client.post("/api/ai/chat/", {"messages": [{"role": "user", "content": "x" * 4001}]}, format="json")
        self.assertEqual(response.status_code, 400)

    @patch("core.ai_assistant._call_provider")
    def test_hybrid_falls_back_to_local(self, call_provider):
        call_provider.side_effect = [ProviderUnavailable("cloud unavailable"), "local answer"]
        with patch.dict(os.environ, {"AI_PROVIDER_MODE": "hybrid"}):
            answer, provider = _answer([{"role": "user", "content": "مرحبا"}])
        self.assertEqual(answer, "local answer")
        self.assertEqual(provider, "local")
        self.assertEqual([call.args[0] for call in call_provider.call_args_list], ["cloud", "local"])

    @patch("core.ai_assistant._call_provider")
    def test_local_mode_never_calls_cloud(self, call_provider):
        call_provider.return_value = "local answer"
        with patch.dict(os.environ, {"AI_PROVIDER_MODE": "local"}):
            answer, provider = _answer([{"role": "user", "content": "مرحبا"}])
        self.assertEqual(answer, "local answer")
        self.assertEqual(provider, "local")
        call_provider.assert_called_once()
        self.assertEqual(call_provider.call_args.args[0], "local")

    @patch("core.ai_assistant._call_provider")
    def test_provider_failure_returns_service_unavailable(self, call_provider):
        call_provider.side_effect = ProviderUnavailable("offline")
        with patch.dict(os.environ, {"AI_PROVIDER_MODE": "hybrid"}):
            response = self.client.post("/api/ai/chat/", {"messages": [{"role": "user", "content": "مرحبا"}]}, format="json")
        self.assertEqual(response.status_code, 503)
