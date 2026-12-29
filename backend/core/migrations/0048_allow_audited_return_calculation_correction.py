from django.db import migrations

FORWARD = """
CREATE OR REPLACE FUNCTION aht_rms_freeze_return_calculation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
  v_line_id BIGINT;
  v_return_id BIGINT;
  v_status VARCHAR(16);
  v_correction_key TEXT;
BEGIN
  IF TG_OP = 'DELETE' THEN
    v_line_id := OLD.return_line_id;
  ELSE
    v_line_id := NEW.return_line_id;
  END IF;

  SELECT rh.id, rh.status INTO v_return_id, v_status
  FROM return_headers rh
  JOIN return_lines rl ON rl.return_id = rh.id
  WHERE rl.id = v_line_id
  FOR UPDATE OF rh;

  IF v_status IN ('calculated', 'approved', 'posted', 'rejected', 'cancelled') THEN
    v_correction_key := current_setting('aht_rms.correction_key', true);
    IF TG_OP = 'UPDATE'
       AND OLD.return_line_id = NEW.return_line_id
       AND v_status = 'posted'
       AND v_correction_key IS NOT NULL
       AND length(trim(v_correction_key)) > 0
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

    RAISE EXCEPTION 'Return calculation snapshots are immutable after approval'
      USING ERRCODE = '23514';
  END IF;

  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$;
"""

REVERSE = """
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

  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$;
"""

class Migration(migrations.Migration):
    dependencies = [("core", "0047_allow_audited_production_date_recalculation")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
