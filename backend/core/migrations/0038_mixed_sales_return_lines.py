from django.db import migrations


FORWARD = r"""
DO $migration$
DECLARE
    original_definition text;
    updated_definition text;
BEGIN
    original_definition := pg_get_functiondef('aht_rms_validate_return_line()'::regprocedure);
    updated_definition := replace(
        original_definition,
        'IF NOT v_manual THEN',
        'IF NOT (v_manual OR (v_return_type = ''sales'' AND v_sales_invoice_id IS NOT NULL AND NEW.external_invoice_no IS NOT NULL AND length(trim(NEW.external_invoice_no)) > 0 AND NEW.original_invoice_date IS NOT NULL)) THEN'
    );
    IF updated_definition = original_definition THEN
        RAISE EXCEPTION 'Could not locate manual return validation in return-line trigger';
    END IF;
    EXECUTE updated_definition;
END;
$migration$;
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0037_guarded_posted_return_reversal")]
    operations = [migrations.RunSQL(FORWARD, migrations.RunSQL.noop)]
