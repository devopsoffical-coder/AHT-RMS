import ipaddress
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from core.network_middleware import NetworkConfigurationMiddleware

class Command(BaseCommand):
    help = "Synchronize the Windows host LAN address (run only from the trusted local host)."

    def add_arguments(self, parser):
        parser.add_argument("address")

    def handle(self, *args, **options):
        try:
            ip = ipaddress.IPv4Address(options["address"])
            if not ip.is_private or ip.is_loopback or ip.is_link_local:
                raise ValueError()
        except (ValueError, ipaddress.AddressValueError):
            raise CommandError("A private non-loopback IPv4 address is required.")
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO network_configurations (id, lan_address)
                VALUES (1, %s)
                ON CONFLICT (id) DO UPDATE SET lan_address = EXCLUDED.lan_address
            """, [str(ip)])
        NetworkConfigurationMiddleware.invalidate_cache()
        self.stdout.write(self.style.SUCCESS(f"LAN address synchronized: {ip}"))
