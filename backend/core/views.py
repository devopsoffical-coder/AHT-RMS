from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET

@require_GET
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return JsonResponse({"status": "ok", "service": "AHT RMS API", "database": "connected"})
    except Exception:
        return JsonResponse({"status": "error", "service": "AHT RMS API", "database": "unavailable"}, status=503)
