-- Restore the original quantity-only stock balance view.
CREATE OR REPLACE VIEW v_stock_balances AS
SELECT
  sm.warehouse_id,
  w.branch_id,
  sm.item_id,
  i.code AS item_code,
  i.name AS item_name,
  SUM(sm.quantity * sm.direction)::NUMERIC(14,3) AS on_hand_quantity
FROM stock_movements sm
JOIN warehouses w ON w.id = sm.warehouse_id
JOIN items i ON i.id = sm.item_id
GROUP BY sm.warehouse_id, w.branch_id, sm.item_id, i.code, i.name;
