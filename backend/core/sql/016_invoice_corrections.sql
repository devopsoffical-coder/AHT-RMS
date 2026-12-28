-- Append-only correction documents. Original posted invoices and lines remain unchanged.
CREATE TABLE invoice_corrections (
    id bigserial PRIMARY KEY,
    sales_invoice_id bigint REFERENCES sales_invoices(id),
    purchase_invoice_id bigint REFERENCES purchase_invoices(id),
    idempotency_key varchar(128) NOT NULL UNIQUE,
    payload_fingerprint char(64) NOT NULL,
    reason varchar(500) NOT NULL CHECK (length(trim(reason)) >= 5),
    old_total numeric(14,2) NOT NULL CHECK (old_total >= 0),
    new_total numeric(14,2) NOT NULL CHECK (new_total >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(sales_invoice_id, purchase_invoice_id) = 1)
);
CREATE TABLE invoice_correction_lines (
    id bigserial PRIMARY KEY,
    correction_id bigint NOT NULL REFERENCES invoice_corrections(id),
    sales_line_id bigint REFERENCES sales_invoice_lines(id),
    purchase_line_id bigint REFERENCES purchase_invoice_lines(id),
    old_quantity numeric(14,3) NOT NULL CHECK (old_quantity > 0),
    new_quantity numeric(14,3) NOT NULL CHECK (new_quantity > 0),
    old_unit_price numeric(14,2) NOT NULL CHECK (old_unit_price >= 0),
    new_unit_price numeric(14,2) NOT NULL CHECK (new_unit_price >= 0),
    CHECK (num_nonnulls(sales_line_id, purchase_line_id) = 1)
);
CREATE UNIQUE INDEX invoice_correction_sales_line ON invoice_correction_lines(correction_id,sales_line_id) WHERE sales_line_id IS NOT NULL;
CREATE UNIQUE INDEX invoice_correction_purchase_line ON invoice_correction_lines(correction_id,purchase_line_id) WHERE purchase_line_id IS NOT NULL;
CREATE FUNCTION reject_invoice_correction_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Invoice correction audit records are immutable';
END $$;
CREATE TRIGGER invoice_correction_immutable BEFORE UPDATE OR DELETE ON invoice_corrections FOR EACH ROW EXECUTE FUNCTION reject_invoice_correction_mutation();
CREATE TRIGGER invoice_correction_line_immutable BEFORE UPDATE OR DELETE ON invoice_correction_lines FOR EACH ROW EXECUTE FUNCTION reject_invoice_correction_mutation();
