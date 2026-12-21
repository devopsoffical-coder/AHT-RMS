-- Allow non-invoice settlement ledger entries while retaining strict invoice linkage.
BEGIN;

DO $$
DECLARE
  constraint_name text;
BEGIN
  SELECT c.conname INTO constraint_name
  FROM pg_constraint c
  JOIN pg_class t ON t.oid = c.conrelid
  JOIN pg_namespace n ON n.oid = t.relnamespace
  WHERE n.nspname = current_schema()
    AND t.relname = 'invoice_party_ledger'
    AND c.contype = 'c'
    AND pg_get_constraintdef(c.oid) ILIKE '%sales_invoice_id IS NOT NULL%'
    AND pg_get_constraintdef(c.oid) ILIKE '%purchase_invoice_id IS NOT NULL%'
  LIMIT 1;

  IF constraint_name IS NOT NULL THEN
    EXECUTE format('ALTER TABLE invoice_party_ledger DROP CONSTRAINT %I', constraint_name);
  END IF;
END $$;

ALTER TABLE invoice_party_ledger
  ADD CONSTRAINT ck_invoice_party_ledger_party_link CHECK (
    (
      party_type = 'customer'
      AND customer_id IS NOT NULL AND supplier_id IS NULL
      AND purchase_invoice_id IS NULL
      AND transaction_type IN ('sales_invoice','receipt','adjustment','reversal')
      AND (transaction_type <> 'sales_invoice' OR sales_invoice_id IS NOT NULL)
    )
    OR
    (
      party_type = 'supplier'
      AND supplier_id IS NOT NULL AND customer_id IS NULL
      AND sales_invoice_id IS NULL
      AND transaction_type IN ('purchase_invoice','payment','adjustment','reversal')
      AND (transaction_type <> 'purchase_invoice' OR purchase_invoice_id IS NOT NULL)
    )
  );

COMMIT;
