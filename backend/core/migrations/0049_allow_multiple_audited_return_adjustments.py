"""Allow multiple audited correction entries per posted return.

A correction is append-only and each request writes its own adjustment ledger
entry. Keep the one-credit/reversal-per-return protections, while relying on
the existing idempotency_key unique indexes for retry safety.
"""
from django.db import migrations


SQL = """
ALTER TABLE customer_balance_transactions
  DROP CONSTRAINT IF EXISTS customer_balance_transactions_return_id_transaction_type_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_balance_return_non_adjustment
  ON customer_balance_transactions(return_id, transaction_type)
  WHERE return_id IS NOT NULL AND transaction_type <> 'adjustment';

ALTER TABLE supplier_balance_transactions
  DROP CONSTRAINT IF EXISTS supplier_balance_transactions_return_id_transaction_type_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_balance_return_non_adjustment
  ON supplier_balance_transactions(return_id, transaction_type)
  WHERE return_id IS NOT NULL AND transaction_type <> 'adjustment';
"""

REVERSE = """
DROP INDEX IF EXISTS uq_supplier_balance_return_non_adjustment;
DROP INDEX IF EXISTS uq_customer_balance_return_non_adjustment;
ALTER TABLE supplier_balance_transactions
  ADD CONSTRAINT supplier_balance_transactions_return_id_transaction_type_key
  UNIQUE (return_id, transaction_type);
ALTER TABLE customer_balance_transactions
  ADD CONSTRAINT customer_balance_transactions_return_id_transaction_type_key
  UNIQUE (return_id, transaction_type);
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0048_allow_audited_return_calculation_correction")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
