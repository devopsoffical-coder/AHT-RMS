-- Opening customer balances are receivables, not return credit.
-- Available return credit comes only from the customer credit transaction ledger.
CREATE OR REPLACE VIEW v_customer_credit_balances AS
SELECT
  c.id AS customer_id,
  c.code AS customer_code,
  c.name AS customer_name,
  GREATEST(
    COALESCE(SUM(t.amount * t.direction), 0),
    0
  )::NUMERIC(14,2) AS available_credit
FROM customers c
LEFT JOIN customer_balance_transactions t ON t.customer_id = c.id
GROUP BY c.id, c.code, c.name;
