import json
import threading
import time

from django.conf import settings
from django.db import DatabaseError, connection


class NetworkConfigurationMiddleware:
    """Apply administrator-managed LAN hosts and CSRF origins before host validation."""

    _cache = None
    _cache_expires_at = 0.0
    _cache_lock = threading.Lock()
    _last_applied_hosts = set()
    _last_applied_origins = set()
    CACHE_SECONDS = 5

    def __init__(self, get_response):
        self.get_response = get_response

    @classmethod
    def invalidate_cache(cls):
        with cls._cache_lock:
            cls._cache_expires_at = 0.0

    @staticmethod
    def _as_list(value):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                return []
        if not isinstance(value, (list, tuple)):
            return []
        return [entry for entry in value if isinstance(entry, str) and entry.strip()]

    @classmethod
    def _load_configuration(cls):
        now = time.monotonic()
        if cls._cache is not None and now < cls._cache_expires_at:
            return cls._cache
        with cls._cache_lock:
            now = time.monotonic()
            if cls._cache is not None and now < cls._cache_expires_at:
                return cls._cache
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT allowed_hosts, trusted_origins, lan_address "
                        "FROM network_configurations WHERE id = 1"
                    )
                    row = cursor.fetchone()
                config = {
                    "allowed_hosts": cls._as_list(row[0]) if row else [],
                    "trusted_origins": cls._as_list(row[1]) if row else [],
                    "lan_address": row[2] if row else "",
                }
                cls._cache = config
                cls._cache_expires_at = now + cls.CACHE_SECONDS
                return config
            except DatabaseError:
                # Keep the last known good configuration if PostgreSQL is temporarily unavailable.
                if cls._cache is not None:
                    cls._cache_expires_at = now + cls.CACHE_SECONDS
                    return cls._cache
                return {"allowed_hosts": [], "trusted_origins": [], "lan_address": ""}

    def __call__(self, request):
        config = self._load_configuration()
        lan = config.get("lan_address", "")
        if lan:
            config = {**config, "allowed_hosts": [*config["allowed_hosts"], lan],
                      "trusted_origins": [*config["trusted_origins"], f"http://{lan}:{settings.APP_PORT}"]}
        env_hosts = list(getattr(settings, "ENV_ALLOWED_HOSTS", tuple(settings.ALLOWED_HOSTS)))
        env_origins = list(getattr(settings, "ENV_CSRF_TRUSTED_ORIGINS", tuple(settings.CSRF_TRUSTED_ORIGINS)))
        # Preserve runtime overrides such as Django's testserver host, while removing
        # values that this middleware added during the previous request.
        runtime_hosts = [
            host for host in settings.ALLOWED_HOSTS
            if host not in self._last_applied_hosts and host not in env_hosts
        ]
        runtime_origins = [
            origin for origin in settings.CSRF_TRUSTED_ORIGINS
            if origin not in self._last_applied_origins and origin not in env_origins
        ]
        settings.ALLOWED_HOSTS = list(dict.fromkeys([
            *env_hosts, *runtime_hosts, *config["allowed_hosts"],
        ]))
        settings.CSRF_TRUSTED_ORIGINS = list(dict.fromkeys([
            *env_origins, *runtime_origins, *config["trusted_origins"],
        ]))
        self.__class__._last_applied_hosts = set(config["allowed_hosts"])
        self.__class__._last_applied_origins = set(config["trusted_origins"])
        return self.get_response(request)
