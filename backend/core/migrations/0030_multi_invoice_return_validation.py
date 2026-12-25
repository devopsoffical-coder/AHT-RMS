from django.db import migrations


FORWARD = r"""
DO $migration$
DECLARE
    original_definition text;
    updated_definition text;
BEGIN
    original_definition := pg_get_functiondef('aht_rms_validate_return_line()'::regprocedure);
    updated_definition := regexp_replace(
        original_definition,
        '([[:alnum:]_.]*invoice_id)[[:space:]]*=[[:space:]]*v_sales_invoice_id',
        $replacement$(/* AHT_MULTI_INVOICE */ \1 = v_sales_invoice_id OR EXISTS (
            SELECT 1 FROM sales_invoices mi
            JOIN return_headers mr ON mr.id = NEW.return_id
            WHERE mi.id = \1
              AND mi.customer_id = mr.customer_id
              AND mi.branch_id = mr.branch_id
              AND mi.status = 'posted'
        ))$replacement$,
        'i'
    );
    IF updated_definition = original_definition THEN
        RAISE EXCEPTION 'Could not locate sales invoice validation in return-line trigger';
    END IF;
    EXECUTE updated_definition;
END;
$migration$;
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0029_six_digit_piece_sequence")]
    operations = [migrations.RunSQL(FORWARD, migrations.RunSQL.noop)]
