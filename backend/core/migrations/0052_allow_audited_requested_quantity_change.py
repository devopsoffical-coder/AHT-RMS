from django.db import migrations


OLD = """  IF v_return_status = 'posted' AND TG_OP = 'UPDATE' THEN
    IF current_setting('aht_rms.correction_key', true) IS NOT NULL
       AND EXISTS (
         SELECT 1 FROM audit_logs
         WHERE entity_type = 'return' AND entity_id = v_return_id
           AND action = 'correction_started'
           AND details->>'request_key' = current_setting('aht_rms.correction_key', true)
           AND details->'line_ids' @> jsonb_build_array(NEW.id)
       )
       AND (to_jsonb(NEW) - ARRAY['accepted_quantity','rejected_quantity','original_unit_price','rejection_reason'])
           = (to_jsonb(OLD) - ARRAY['accepted_quantity','rejected_quantity','original_unit_price','rejection_reason'])
       AND NEW.accepted_quantity >= 0 AND NEW.rejected_quantity >= 0
       AND NEW.original_unit_price >= 0
       AND NEW.accepted_quantity + NEW.rejected_quantity = NEW.requested_quantity
       AND (NEW.rejected_quantity = 0 OR length(trim(COALESCE(NEW.rejection_reason, ''))) > 0)
    THEN
      RETURN NEW;
    END IF;
  END IF;

"""

NEW = """  IF v_return_status = 'posted' AND TG_OP = 'UPDATE' THEN
    IF current_setting('aht_rms.correction_key', true) IS NOT NULL
       AND length(trim(current_setting('aht_rms.correction_key', true))) > 0
       AND EXISTS (
         SELECT 1 FROM audit_logs
         WHERE entity_type = 'return' AND entity_id = v_return_id
           AND action = 'correction_started'
           AND details->>'request_key' = current_setting('aht_rms.correction_key', true)
           AND details->'line_ids' @> jsonb_build_array(NEW.id)
       )
       AND (to_jsonb(NEW) - ARRAY['requested_quantity','accepted_quantity','rejected_quantity','original_unit_price','rejection_reason'])
           = (to_jsonb(OLD) - ARRAY['requested_quantity','accepted_quantity','rejected_quantity','original_unit_price','rejection_reason'])
       AND NEW.requested_quantity > 0
       AND NEW.accepted_quantity >= 0 AND NEW.rejected_quantity >= 0
       AND NEW.original_unit_price >= 0
       AND NEW.accepted_quantity + NEW.rejected_quantity <= NEW.requested_quantity
       AND (NEW.rejected_quantity = 0 OR length(trim(COALESCE(NEW.rejection_reason, ''))) > 0)
    THEN
      RETURN NEW;
    END IF;
  END IF;

"""


def forward(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('aht_rms_validate_return_line()'::regprocedure)")
        definition = cursor.fetchone()[0]
        if OLD not in definition:
            raise RuntimeError("Expected posted return-line correction guard was not found")
        cursor.execute(definition.replace(OLD, NEW))


class Migration(migrations.Migration):
    dependencies = [("core", "0051_allow_mixed_return_consumption_snapshot")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
