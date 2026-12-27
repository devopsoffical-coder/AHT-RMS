import re

from django.db import migrations


NEW_BLOCK = """
  IF v_return_status = 'posted' AND TG_OP = 'UPDATE' THEN
    IF current_setting('aht_rms.correction_key', true) IS NOT NULL
       AND length(trim(current_setting('aht_rms.correction_key', true))) > 0
       AND EXISTS (
         SELECT 1 FROM audit_logs
         WHERE entity_type = 'return' AND entity_id = v_return_id
           AND action = 'correction_started'
           AND details->>'request_key' = current_setting('aht_rms.correction_key', true)
           AND details->'line_ids' @> jsonb_build_array(NEW.id)
       )
       AND NEW.return_id = OLD.return_id
       AND NEW.item_id = OLD.item_id
       AND NEW.original_invoice_line_id IS NOT DISTINCT FROM OLD.original_invoice_line_id
       AND NEW.external_invoice_no IS NOT DISTINCT FROM OLD.external_invoice_no
       AND NEW.original_invoice_date IS NOT DISTINCT FROM OLD.original_invoice_date
       AND NEW.source_customer_return_line_id IS NOT DISTINCT FROM OLD.source_customer_return_line_id
       AND NEW.original_unit_cost IS NOT DISTINCT FROM OLD.original_unit_cost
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
    pattern = re.compile(
        r"  IF v_return_status = 'posted' AND TG_OP = 'UPDATE' THEN.*?"
        r"  END IF;\n\n(?=  IF TG_OP = 'DELETE' THEN)",
        re.DOTALL,
    )
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('aht_rms_validate_return_line()'::regprocedure)")
        definition = cursor.fetchone()[0]
        updated, count = pattern.subn(NEW_BLOCK, definition, count=1)
        if count != 1:
            raise RuntimeError("Could not replace the posted return-line correction guard")
        cursor.execute(updated)


class Migration(migrations.Migration):
    dependencies = [("core", "0051_allow_mixed_return_consumption_snapshot")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
