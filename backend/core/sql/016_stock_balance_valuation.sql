-- Extend the existing stock balance view with book value and moving weighted-average cost.
-- Existing six columns keep their order; valuation fields are appended for compatibility.
CREATE OR REPLACE VIEW v_stock_balances AS
SELECT
  sm.warehouse_id,
  w.branch_id,
  sm.item_id,
  i.code AS item_code,
  i.name AS item_name,
  SUM(sm.quantity * sm.direction)::NUMERIC(14,3) AS on_hand_quantity,
  SUM(sm.quantity * sm.unit_cost * sm.direction)::NUMERIC(14,2) AS stock_value,
  CASE
    WHEN SUM(sm.quantity * sm.direction) <> 0
    THEN (
      SUM(sm.quantity * sm.unit_cost * sm.direction)
      / SUM(sm.quantity * sm.direction)
    )::NUMERIC(14,4)
    ELSE 0::NUMERIC(14,4)
  END AS average_unit_cost
FROM stock_movements sm
JOIN warehouses w ON w.id = sm.warehouse_id
JOIN items i ON i.id = sm.item_id
GROUP BY sm.warehouse_id, w.branch_id, sm.item_id, i.code, i.name;
