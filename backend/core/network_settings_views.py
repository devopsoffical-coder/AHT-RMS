import ipaddress
import json
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import AuditLog
from .network_middleware import NetworkConfigurationMiddleware


_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)"
    r"(?:\.(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?))*$"
)


def _normalize_host(value):
    if not isinstance(value, str):
        raise ValueError("كل عنوان يجب أن يكون نصًا.")
    host = value.strip().rstrip(".")
    if not host or "*" in host or "/" in host or "://" in host or "%" in host:
        raise ValueError("أدخل اسم جهاز أو عنوان IP فقط، دون بروتوكول أو منفذ.")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        if not _HOSTNAME_RE.fullmatch(host):
            raise ValueError(f"اسم الجهاز أو النطاق غير صحيح: {host}")
        return host.lower()


def _normalize_host_list(value, label):
    if not isinstance(value, list) or len(value) > 50:
        raise ValueError(f"{label}: أدخل قائمة لا تتجاوز 50 عنوانًا.")
    result = []
    for entry in value:
        host = _normalize_host(entry)
        if host not in result:
            result.append(host)
    return result


def _normalize_origin(value, allowed_hosts):
    if not isinstance(value, str) or len(value.strip()) > 300:
        raise ValueError("عنوان المصدر الموثوق غير صحيح.")
    raw = value.strip().rstrip("/")
    parsed = urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("المصدر الموثوق يجب أن يبدأ بـ http:// أو https://.")
    if parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("أدخل أصل الموقع فقط دون مسار أو بيانات دخول.")
    try:
        host = _normalize_host(parsed.hostname or "")
        port = parsed.port
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if port == 0:
        raise ValueError("رقم المنفذ يجب أن يكون بين 1 و65535.")
    if host not in allowed_hosts:
        raise ValueError(f"أضف العنوان {host} إلى قائمة الأجهزة المسموح بها أولًا.")
    netloc = f"[{host}]" if ":" in host else host
    if port:
        netloc = f"{netloc}:{port}"
    return f"{parsed.scheme.lower()}://{netloc}"


def _read_network_configuration():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT allowed_hosts, trusted_origins, public_base_url, updated_at, updated_by_id, lan_address, lan_adapter_id, lan_adapters
            FROM network_configurations WHERE id = 1
            """
        )
        row = cursor.fetchone()
    if not row:
        return {"allowed_hosts": [], "trusted_origins": [], "public_base_url": "", "updated_at": None, "updated_by_id": None, "lan_address": "", "lan_adapter_id": "", "lan_adapters": []}
    return {
        "allowed_hosts": row[0] if isinstance(row[0], list) else json.loads(row[0] or "[]"),
        "trusted_origins": row[1] if isinstance(row[1], list) else json.loads(row[1] or "[]"),
        "public_base_url": row[2] or "",
        "updated_at": row[3].isoformat() if row[3] else None,
        "updated_by_id": row[4],
        "lan_address": row[5],
        "lan_adapter_id": row[6],
        "lan_adapters": row[7] if isinstance(row[7], list) else json.loads(row[7] or "[]"),
    }


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def network_configuration(request):
    if not request.user.is_superuser:
        return Response({"error": "إعدادات الشبكة متاحة لمدير النظام فقط."}, status=403)

    try:
        if request.method == "GET":
            config = _read_network_configuration()
            config["effective_allowed_hosts"] = list(settings.ALLOWED_HOSTS)
            config["effective_trusted_origins"] = list(settings.CSRF_TRUSTED_ORIGINS)
            config["lan_url"] = f"http://{config['lan_address']}:{settings.APP_PORT}" if config["lan_address"] else ""
            config["app_port"] = settings.APP_PORT
            config["app_port_editable"] = False
            config["port_note"] = "منفذ النشر الحالي يديره Docker Compose على جهاز الخادم؛ تغييره يحتاج إعادة إنشاء خدمة الواجهة."
            return Response(config)

        if not isinstance(request.data, dict):
            raise ValueError("بيانات إعدادات الشبكة غير صحيحة.")
        hosts = _normalize_host_list(request.data.get("allowed_hosts", []), "العناوين المسموح بها")
        trusted_origins = request.data.get("trusted_origins", [])
        if not isinstance(trusted_origins, list) or len(trusted_origins) > 50:
            raise ValueError("قائمة المصادر الموثوقة يجب ألا تتجاوز 50 عنوانًا.")
        effective_hosts = list(dict.fromkeys([
            *getattr(settings, "ENV_ALLOWED_HOSTS", settings.ALLOWED_HOSTS),
            *hosts,
        ]))
        normalized_origins = []
        for origin in trusted_origins:
            normalized = _normalize_origin(origin, effective_hosts)
            if normalized not in normalized_origins:
                normalized_origins.append(normalized)

        public_base_url = request.data.get("public_base_url", "")
        if not isinstance(public_base_url, str) or len(public_base_url.strip()) > 300:
            raise ValueError("عنوان النظام الرئيسي غير صحيح.")
        public_base_url = public_base_url.strip().rstrip("/")
        if public_base_url:
            public_base_url = _normalize_origin(public_base_url, effective_hosts)

        adapter_id = request.data.get("lan_adapter_id", "")
        with transaction.atomic():
            with connection.cursor() as lock_cursor:
                lock_cursor.execute("SELECT id FROM network_configurations WHERE id=1 FOR UPDATE")
            current = _read_network_configuration()
            if not isinstance(adapter_id, str) or (adapter_id and adapter_id != current["lan_adapter_id"] and adapter_id not in [a["id"] for a in current["lan_adapters"]]):
                raise ValueError("كارت الشبكة المختار غير متاح في القائمة.")
            selected = next((a for a in current["lan_adapters"] if a["id"] == adapter_id), None)
            lan_address = selected["address"] if selected else (current["lan_adapters"][0]["address"] if current["lan_adapters"] else "")

            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO network_configurations
                          (id, allowed_hosts, trusted_origins, public_base_url, updated_by_id, updated_at, lan_adapter_id, lan_address)
                        VALUES (1, %s::jsonb, %s::jsonb, %s, %s, NOW(), %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                          allowed_hosts = EXCLUDED.allowed_hosts,
                          trusted_origins = EXCLUDED.trusted_origins,
                          public_base_url = EXCLUDED.public_base_url,
                          updated_by_id = EXCLUDED.updated_by_id,
                          updated_at = NOW(),
                          lan_adapter_id = EXCLUDED.lan_adapter_id,
                          lan_address = EXCLUDED.lan_address
                        """,
                        [json.dumps(hosts), json.dumps(normalized_origins), public_base_url, request.user.pk, adapter_id, lan_address],
                    )
                AuditLog.objects.create(
                    entity_type="network_configuration", entity_id=1, action="updated",
                    details={
                        "allowed_hosts": hosts,
                        "trusted_origins": normalized_origins,
                        "public_base_url": public_base_url,
                        "updated_by_id": request.user.pk,
                        "lan_adapter_id": adapter_id,
                    },
                )
            NetworkConfigurationMiddleware.invalidate_cache()
            saved = _read_network_configuration()
            saved["effective_allowed_hosts"] = effective_hosts
            saved["effective_trusted_origins"] = list(dict.fromkeys([
                *getattr(settings, "ENV_CSRF_TRUSTED_ORIGINS", settings.CSRF_TRUSTED_ORIGINS),
                *normalized_origins,
            ]))
            saved["lan_url"] = f"http://{saved['lan_address']}:{settings.APP_PORT}" if saved["lan_address"] else ""
            saved["app_port"] = settings.APP_PORT
            saved["app_port_editable"] = False
            saved["port_note"] = "منفذ النشر الحالي يديره Docker Compose على جهاز الخادم؛ تغييره يحتاج إعادة إنشاء خدمة الواجهة."
            return Response(saved)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=400)
    except DatabaseError:
        return Response({"error": "تعذر حفظ إعدادات الشبكة في قاعدة البيانات."}, status=503)
