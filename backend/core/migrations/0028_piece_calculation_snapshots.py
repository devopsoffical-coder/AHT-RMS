from django.db import migrations

class Migration(migrations.Migration):
    dependencies = [("core", "0027_item_supplier_return_details")]
    operations = [migrations.RunSQL("""
ALTER TABLE return_piece_details ADD COLUMN elapsed_months integer NULL,
    ADD COLUMN consumption_type varchar(10) NULL,
    ADD COLUMN consumption_amount numeric(14,2) NULL,
    ADD COLUMN manual_reason text NULL;
ALTER TABLE return_calculations DROP CONSTRAINT IF EXISTS return_calculations_consumption_type_check;
ALTER TABLE return_calculations ADD CONSTRAINT return_calculations_consumption_type_check
    CHECK (consumption_type IN ('percent','fixed','manual','mixed'));
""", """
ALTER TABLE return_calculations DROP CONSTRAINT return_calculations_consumption_type_check;
ALTER TABLE return_calculations ADD CONSTRAINT return_calculations_consumption_type_check
    CHECK (consumption_type IN ('percent','fixed','manual'));
ALTER TABLE return_piece_details DROP COLUMN manual_reason, DROP COLUMN consumption_amount,
    DROP COLUMN consumption_type, DROP COLUMN elapsed_months;
""")]
