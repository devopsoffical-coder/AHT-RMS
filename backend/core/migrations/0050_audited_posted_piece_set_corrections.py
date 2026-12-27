from django.db import migrations


FORWARD = """
CREATE OR REPLACE FUNCTION aht_rms_guard_posted_return_piece()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
  v_return_id BIGINT;
  v_return_status TEXT;
  v_old_return_status TEXT;
  v_line_id BIGINT;
  v_correction_key TEXT;
BEGIN
  v_line_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.return_line_id ELSE NEW.return_line_id END;
  SELECT return_id, status INTO v_return_id, v_return_status
    FROM return_lines JOIN return_headers ON return_headers.id = return_lines.return_id
    WHERE return_lines.id = v_line_id;
  IF TG_OP = 'UPDATE' THEN
    SELECT return_headers.status INTO v_old_return_status
      FROM return_lines JOIN return_headers ON return_headers.id = return_lines.return_id
      WHERE return_lines.id = OLD.return_line_id;
  END IF;
  IF v_return_status IS DISTINCT FROM 'posted' AND v_old_return_status IS DISTINCT FROM 'posted' THEN
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
  END IF;
  v_correction_key := current_setting('aht_rms.correction_key', true);
  IF TG_OP IN ('INSERT','DELETE')
     AND v_correction_key IS NOT NULL AND length(trim(v_correction_key)) > 0
     AND EXISTS (
       SELECT 1 FROM audit_logs
       WHERE entity_type='return' AND entity_id=v_return_id
         AND action='correction_started' AND details->>'request_key'=v_correction_key
         AND details->'line_ids' @> jsonb_build_array(v_line_id)
     )
  THEN
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'UPDATE'
     AND OLD.return_line_id = NEW.return_line_id
     AND v_correction_key IS NOT NULL AND length(trim(v_correction_key)) > 0
     AND (to_jsonb(NEW) - ARRAY['consumption_amount','inspection_status','rejection_reason','source_customer_piece_id','production_date','elapsed_months','consumption_type','consumption_rate_snapshot','manual_reason'])
         = (to_jsonb(OLD) - ARRAY['consumption_amount','inspection_status','rejection_reason','source_customer_piece_id','production_date','elapsed_months','consumption_type','consumption_rate_snapshot','manual_reason'])
     AND (OLD.source_customer_piece_id IS NOT DISTINCT FROM NEW.source_customer_piece_id OR (OLD.inspection_status='rejected' AND NEW.inspection_status='rejected' AND EXISTS (SELECT 1 FROM return_lines rl JOIN return_headers rh ON rh.id=rl.return_id WHERE rl.id=v_line_id AND rh.return_type='purchase')))
     AND NEW.inspection_status IN ('accepted','rejected')
     AND ((NEW.inspection_status = 'accepted' AND NULLIF(trim(NEW.rejection_reason),'') IS NULL)
       OR (NEW.inspection_status = 'rejected' AND NULLIF(trim(NEW.rejection_reason),'') IS NOT NULL))
     AND EXISTS (
       SELECT 1 FROM audit_logs WHERE entity_type='return' AND entity_id=v_return_id
         AND action='correction_started' AND details->>'request_key'=v_correction_key
         AND details->'line_ids' @> jsonb_build_array(v_line_id)
     )
     AND NOT EXISTS (
       SELECT 1 FROM return_piece_details dependent
       JOIN return_lines dl ON dl.id=dependent.return_line_id
       JOIN return_headers dh ON dh.id=dl.return_id
       WHERE dependent.source_customer_piece_id=NEW.id
         AND dh.status NOT IN ('cancelled','rejected','reversed')
     )
  THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'Pieces of a posted return are immutable outside an audited correction'
    USING ERRCODE='23514';
END;
$$;

DO $migration$
DECLARE
  original_definition text;
  updated_definition text;
BEGIN
  original_definition := pg_get_functiondef('aht_rms_validate_return_line()'::regprocedure);
  updated_definition := replace(
    original_definition,
    'ARRAY[''accepted_quantity'',''rejected_quantity'',''original_unit_price'',''rejection_reason'']',
    'ARRAY[''requested_quantity'',''accepted_quantity'',''rejected_quantity'',''original_unit_price'',''rejection_reason'']'
  );
  updated_definition := replace(
    updated_definition,
    'AND NEW.accepted_quantity >= 0',
    'AND NEW.requested_quantity > 0 AND NEW.accepted_quantity >= 0'
  );
  updated_definition := replace(
    updated_definition,
    'AND NEW.accepted_quantity + NEW.rejected_quantity = NEW.requested_quantity',
    'AND (NEW.accepted_quantity + NEW.rejected_quantity = NEW.requested_quantity OR (NEW.requested_quantity > 0 AND EXISTS (SELECT 1 FROM audit_logs WHERE entity_type = ''return'' AND entity_id = v_return_id AND action = ''correction_started'' AND details->>''request_key'' = current_setting(''aht_rms.correction_key'', true) AND details ? ''piece_set_payload_hash'')))'
  );
  IF updated_definition = original_definition THEN
    RAISE EXCEPTION 'Could not locate the posted return-line correction guard';
  END IF;
  EXECUTE updated_definition;
END;
$migration$;
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0049_allow_multiple_audited_return_adjustments")]
    operations = [migrations.RunSQL(FORWARD, migrations.RunSQL.noop)]
