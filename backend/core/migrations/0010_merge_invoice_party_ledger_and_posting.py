"""Merge the parallel document-number and invoice-party-ledger migration branches."""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0009_invoice_posting_idempotency"),
        ("core", "0008_party_ledger_settlement_entries"),
    ]
    operations = []
