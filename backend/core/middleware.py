import fcntl
import os
from pathlib import Path

from django.http import JsonResponse


class MaintenanceModeMiddleware:
    """Block normal API traffic while a destructive database operation is running."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.lock_path = Path(os.getenv("RMS_BACKUP_DIR", "/backups")) / ".maintenance.lock"

    def __call__(self, request):
        # Maintenance endpoints must be able to acquire the exclusive lock and
        # poll job status. All application requests hold a shared lock until
        # their view has completed; an exclusive operation drains in-flight views.
        allowed = (
            request.path.startswith("/api/maintenance/")
            or request.path == "/api/health/"
        )
        if allowed:
            return self.get_response(request)
        fd = None
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            if (self.lock_path.parent / ".restore-pending").exists():
                return JsonResponse({"error": "استعادة غير مكتملة؛ راجع مدير النظام قبل متابعة العمل."}, status=503)
            fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            if fd is not None:
                os.close(fd)
            return JsonResponse(
                {"error": "النظام في وضع الصيانة؛ انتظر انتهاء العملية."},
                status=503,
            )
        try:
            return self.get_response(request)
        finally:
            os.close(fd)
