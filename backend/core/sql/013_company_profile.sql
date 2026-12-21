-- Company profile created during the first-run setup wizard.
BEGIN;
CREATE TABLE IF NOT EXISTS company_profile (
  id SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  company_name VARCHAR(200) NOT NULL,
  tax_number VARCHAR(60),
  phone VARCHAR(40),
  address TEXT,
  currency_code CHAR(3) NOT NULL DEFAULT 'EGP' CHECK (currency_code ~ '^[A-Z]{3}$'),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMIT;
