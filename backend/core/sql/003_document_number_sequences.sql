-- Transaction-safe automatic numbering for master data and business documents.
BEGIN;
CREATE TABLE IF NOT EXISTS document_number_sequences (
  sequence_key VARCHAR(40) PRIMARY KEY,
  prefix VARCHAR(12) NOT NULL,
  next_value BIGINT NOT NULL DEFAULT 1 CHECK (next_value > 0)
);
COMMIT;
