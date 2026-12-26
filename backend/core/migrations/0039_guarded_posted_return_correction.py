from django.db import migrations


OLD = """  IF v_return_status IN ('calculated', 'approved', 'posted', 'rejected', 'cancelled') THEN
    RAISE EXCEPTION 'Lines of a calculated, approved, posted, rejected, or cancelled return are immutable'
      USING ERRCODE = '23514';
  END IF;"""

NEW = """  IF v_return_status = 'posted' AND TG_OP = 'UPDATE' THEN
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

""" + OLD


def replace_trigger(schema_editor, old, new):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('aht_rms_validate_return_line()'::regprocedure)")
        definition = cursor.fetchone()[0]
        if old not in definition:
            raise RuntimeError("Expected return-line immutability guard was not found")
        cursor.execute(definition.replace(old, new))


def forward(apps, schema_editor):
    replace_trigger(schema_editor, OLD, NEW)


def reverse(apps, schema_editor):
    replace_trigger(schema_editor, NEW, OLD)


class Migration(migrations.Migration):
    dependencies = [("core", "0038_mixed_sales_return_lines")]
    operations = [migrations.RunPython(forward, reverse)]
