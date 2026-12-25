-- Reverse migration 0022: restore the legacy formula when rolling back.
CREATE OR REPLACE VIEW v_customer_credit_balances AS
SELECT
  c.id AS customer_id,
  c.code AS customer_code,
  c.name AS customer_name,
  (COALESCE(c.opening_balance, 0) + COALESCE(SUM(t.amount * t.direction), 0))::NUMERIC(14,2) AS available_credit
FROM customers c
LEFT JOIN customer_balance_transactions t ON t.customer_id = c.id
GROUP BY c.id, c.code, c.name;
