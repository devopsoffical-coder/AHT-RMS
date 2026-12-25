import ipaddress
import json
import sys
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from core.network_middleware import NetworkConfigurationMiddleware

def private_address(value):
    ip = ipaddress.IPv4Address(value)
    if not ip.is_private or ip.is_loopback or ip.is_link_local:
        raise ValueError()
    return str(ip)

class Command(BaseCommand):
    help = "Synchronize Windows host network adapters."

    def add_arguments(self, parser):
        parser.add_argument("address", nargs="?")

    def handle(self, *args, **options):
        try:
            if options["address"]:
                adapters = [{"id": "legacy", "name": "LAN", "address": private_address(options["address"])}]
            else:
                raw = json.load(sys.stdin)
                if not isinstance(raw, list) or len(raw) > 100:
                    raise ValueError()
                adapters = []
                seen = set()
                for a in raw:
                    if not isinstance(a, dict) or not isinstance(a.get("id"), str) or not isinstance(a.get("name"), str):
                        raise ValueError()
                    if not a["id"] or len(a["id"]) > 128 or len(a["name"]) > 256:
                        raise ValueError()
                    if a["id"] in seen:
                        continue
                    seen.add(a["id"])
                    adapters.append({"id": a["id"], "name": a["name"], "address": private_address(a["address"])})
        except (ValueError, KeyError, TypeError):
            raise CommandError("Invalid network adapter inventory.")
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SELECT lan_adapter_id FROM network_configurations WHERE id=1 FOR UPDATE")
            row = cursor.fetchone()
            preferred = row[0] if row else ""
            selected = next((a for a in adapters if a["id"] == preferred), None) if preferred else next(iter(adapters), None)
            address = selected["address"] if selected else ""
            cursor.execute("""
                INSERT INTO network_configurations (id, lan_address, lan_adapters)
                VALUES (1, %s, %s::jsonb)
                ON CONFLICT (id) DO UPDATE SET lan_address=EXCLUDED.lan_address,
                    lan_adapters=EXCLUDED.lan_adapters
            """, [address, json.dumps(adapters)])
        NetworkConfigurationMiddleware.invalidate_cache()
        self.stdout.write(self.style.SUCCESS(f"LAN adapters synchronized: {len(adapters)}; address: {address or 'unavailable'}"))
