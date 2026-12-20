-- Migration 006: protect immutable financial, stock, audit, and calculation snapshots.
-- Corrections must be represented by new reversal/adjustment entries, never by
-- editing posted ledger history in place.

CREATE OR REPLACE FUNCTION aht_rms_reject_ledger_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
  RAISE EXCEPTION 'Ledger history is append-only; record a reversal or adjustment instead'
    USING ERRCODE = '23514';
END;
$$;

DO $$
DECLARE
  v_table TEXT;
BEGIN
  FOREACH v_table IN ARRAY ARRAY[
    'customer_balance_transactions',
    'customer_credit_usages',
    'customer_refunds',
    'supplier_balance_transactions',
    'supplier_credit_settlements',
    'supplier_refunds',
    'stock_movements',
    'audit_logs'
  ]
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS trg_aht_rms_append_only ON %I', v_table);
    EXECUTE format(
      'CREATE TRIGGER trg_aht_rms_append_only BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION aht_rms_reject_ledger_mutation()',
      v_table
    );
  END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION aht_rms_freeze_return_calculation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
  v_line_id BIGINT;
  v_status VARCHAR(16);
BEGIN
  IF TG_OP = 'DELETE' THEN
    v_line_id := OLD.return_line_id;
  ELSE
    v_line_id := NEW.return_line_id;
  END IF;

  SELECT rh.status INTO v_status
  FROM return_headers rh
  JOIN return_lines rl ON rl.return_id = rh.id
  WHERE rl.id = v_line_id
  FOR UPDATE OF rh;

  IF v_status IN ('calculated', 'approved', 'posted', 'rejected', 'cancelled') THEN
    RAISE EXCEPTION 'Return calculation snapshots are immutable after approval'
      USING ERRCODE = '23514';
  END IF;

  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_aht_rms_freeze_return_calculation ON return_calculations;
CREATE TRIGGER trg_aht_rms_freeze_return_calculation
BEFORE INSERT OR UPDATE OR DELETE ON return_calculations
FOR EACH ROW EXECUTE FUNCTION aht_rms_freeze_return_calculation();
