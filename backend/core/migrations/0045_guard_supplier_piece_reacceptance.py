from django.db import migrations

# The source reservation trigger must also run when a rejected supplier piece is
# accepted without changing its source ID. Otherwise two posted returns can
# accept the same source through direct SQL or concurrent application writes.
FORWARD = """
DROP TRIGGER IF EXISTS trg_validate_supplier_piece_acceptance ON return_piece_details;
CREATE TRIGGER trg_validate_supplier_piece_acceptance
BEFORE UPDATE OF inspection_status ON return_piece_details
FOR EACH ROW
WHEN (NEW.source_customer_piece_id IS NOT NULL
      AND NEW.inspection_status = 'accepted'
      AND OLD.inspection_status IS DISTINCT FROM NEW.inspection_status)
EXECUTE FUNCTION aht_rms_validate_supplier_return_piece_source();
"""

REVERSE = """
DROP TRIGGER IF EXISTS trg_validate_supplier_piece_acceptance ON return_piece_details;
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0044_allow_audited_piece_inspection_correction")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
