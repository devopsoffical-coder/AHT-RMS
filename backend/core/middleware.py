import os
from pathlib import Path

from django.http import JsonResponse


class MaintenanceModeMiddleware:
    """Block normal API traffic while a destructive database operation is running."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.lock_path = Path(os.getenv("RMS_BACKUP_DIR", "/backups")) / ".maintenance.lock"

    def __call__(self, request):
        allowed = (
            request.path.startswith("/api/maintenance/jobs/")
            or request.path == "/api/maintenance/backups/"
            or request.path == "/api/health/"
        )
        if not allowed and self.lock_path.exists():
            return JsonResponse(
                {"error": "النظام في وضع الصيانة؛ انتظر انتهاء النسخ أو الاستعادة."},
                status=503,
            )
        return self.get_response(request)
