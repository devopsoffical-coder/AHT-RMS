from django.db import migrations, models

FORWARD = """
ALTER TABLE items
    ADD COLUMN warranty_months smallint NULL,
    ADD COLUMN consumption_date_basis varchar(16) NOT NULL DEFAULT 'invoice',
    ADD CONSTRAINT ck_items_warranty_months CHECK (warranty_months IS NULL OR warranty_months BETWEEN 1 AND 36),
    ADD CONSTRAINT ck_items_consumption_basis CHECK (consumption_date_basis IN ('invoice', 'production'));

CREATE TABLE item_supplier_links (
    id bigserial PRIMARY KEY,
    item_id bigint NOT NULL REFERENCES items(id) ON DELETE RESTRICT,
    supplier_id bigint NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
    is_active boolean NOT NULL DEFAULT true,
    is_preferred boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_item_supplier UNIQUE (item_id, supplier_id)
);
CREATE UNIQUE INDEX uq_item_preferred_supplier ON item_supplier_links(item_id) WHERE is_active AND is_preferred;
CREATE INDEX ix_item_supplier_supplier ON item_supplier_links(supplier_id, item_id);

CREATE TABLE return_piece_details (
    id bigserial PRIMARY KEY,
    return_line_id bigint NOT NULL REFERENCES return_lines(id) ON DELETE RESTRICT,
    piece_code varchar(50) NOT NULL UNIQUE,
    original_invoice_line_id bigint NULL,
    production_date date NULL,
    supplier_id bigint NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
    inspection_status varchar(12) NOT NULL DEFAULT 'pending',
    rejection_reason text NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_return_piece_inspection CHECK (inspection_status IN ('pending', 'accepted', 'rejected')),
    CONSTRAINT ck_return_piece_rejection CHECK (inspection_status <> 'rejected' OR length(trim(coalesce(rejection_reason, ''))) > 0)
);
CREATE INDEX ix_return_piece_line ON return_piece_details(return_line_id);
CREATE INDEX ix_return_piece_supplier ON return_piece_details(supplier_id);

CREATE TABLE return_piece_code_sequences (
    period char(5) PRIMARY KEY,
    last_number integer NOT NULL DEFAULT 0,
    CONSTRAINT ck_return_piece_sequence CHECK (last_number BETWEEN 0 AND 9999)
);
"""
REVERSE = """
DROP TABLE return_piece_code_sequences;
DROP TABLE return_piece_details;
DROP TABLE item_supplier_links;
ALTER TABLE items DROP CONSTRAINT ck_items_consumption_basis;
ALTER TABLE items DROP CONSTRAINT ck_items_warranty_months;
ALTER TABLE items DROP COLUMN consumption_date_basis;
ALTER TABLE items DROP COLUMN warranty_months;
"""

class Migration(migrations.Migration):
    dependencies = [("core", "0026_network_adapters")]
    operations = [migrations.SeparateDatabaseAndState(
        database_operations=[migrations.RunSQL(FORWARD, REVERSE)],
        state_operations=[
            migrations.CreateModel(name="ItemSupplierLink", fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", __import__("django").db.models.DateTimeField(auto_now_add=True)),
                ("is_active", __import__("django").db.models.BooleanField(default=True)),
                ("is_preferred", __import__("django").db.models.BooleanField(default=False)),
            ], options={"managed": False, "db_table": "item_supplier_links"}),
            migrations.CreateModel(name="ReturnPieceDetail", fields=[
                ("id", __import__("django").db.models.BigAutoField(primary_key=True, serialize=False)),
                ("created_at", __import__("django").db.models.DateTimeField(auto_now_add=True)),
                ("piece_code", __import__("django").db.models.CharField(max_length=50, unique=True)),
                ("original_invoice_line_id", __import__("django").db.models.BigIntegerField(blank=True, null=True)),
                ("production_date", __import__("django").db.models.DateField(blank=True, null=True)),
                ("inspection_status", __import__("django").db.models.CharField(max_length=12, choices=[("pending","قيد الفحص"),("accepted","مقبول"),("rejected","مرفوض")], default="pending")),
                ("rejection_reason", __import__("django").db.models.TextField(blank=True, null=True)),
            ], options={"managed": False, "db_table": "return_piece_details"}),
        ],
    )]
