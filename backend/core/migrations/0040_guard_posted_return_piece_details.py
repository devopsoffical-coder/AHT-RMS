from django.db import migrations


FORWARD = """
CREATE OR REPLACE FUNCTION aht_rms_guard_posted_return_piece()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
  v_return_id BIGINT;
  v_return_status TEXT;
  v_old_return_status TEXT;
  v_line_id BIGINT;
  v_correction_key TEXT;
BEGIN
  IF TG_OP = 'DELETE' THEN
    v_line_id := OLD.return_line_id;
  ELSE
    v_line_id := NEW.return_line_id;
  END IF;

  SELECT return_id, status
    INTO v_return_id, v_return_status
    FROM return_lines
    JOIN return_headers ON return_headers.id = return_lines.return_id
    WHERE return_lines.id = v_line_id;

  IF TG_OP = 'UPDATE' THEN
    SELECT return_headers.status
      INTO v_old_return_status
      FROM return_lines
      JOIN return_headers ON return_headers.id = return_lines.return_id
      WHERE return_lines.id = OLD.return_line_id;
  END IF;

  IF v_return_status IS DISTINCT FROM 'posted'
     AND v_old_return_status IS DISTINCT FROM 'posted' THEN
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
  END IF;

  v_correction_key := current_setting('aht_rms.correction_key', true);

  IF TG_OP = 'UPDATE' THEN
    IF OLD.return_line_id = NEW.return_line_id
       AND v_correction_key IS NOT NULL
       AND length(trim(v_correction_key)) > 0
       AND (to_jsonb(NEW) - 'consumption_amount')
           = (to_jsonb(OLD) - 'consumption_amount')
       AND EXISTS (
         SELECT 1 FROM audit_logs
         WHERE entity_type = 'return'
           AND entity_id = v_return_id
           AND action = 'correction_started'
           AND details->>'request_key' = v_correction_key
           AND details->'line_ids' @> jsonb_build_array(v_line_id)
       )
    THEN
      RETURN NEW;
    END IF;
  END IF;

  RAISE EXCEPTION 'Pieces of a posted return are immutable outside an audited correction'
    USING ERRCODE = '23514';
END;
$$;

DROP TRIGGER IF EXISTS trg_guard_posted_return_piece ON return_piece_details;
CREATE TRIGGER trg_guard_posted_return_piece
BEFORE INSERT OR UPDATE OR DELETE ON return_piece_details
FOR EACH ROW EXECUTE FUNCTION aht_rms_guard_posted_return_piece();
"""

REVERSE = """
DROP TRIGGER IF EXISTS trg_guard_posted_return_piece ON return_piece_details;
DROP FUNCTION IF EXISTS aht_rms_guard_posted_return_piece();
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0039_guarded_posted_return_correction")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
