SET search_path TO erp, public;

-- Demo A: recursive BOM calculation.
SELECT * FROM get_bom_requirements((SELECT product_id FROM product WHERE sku='FG-WARDROBE'), 3);

-- Demo B: atomic production issue. If any material is unavailable, the entire call rolls back.
BEGIN;
CALL issue_materials_for_production(1::bigint);
COMMIT;

-- Demo C: complete production and update finished inventory atomically.
BEGIN;
CALL complete_production(1::bigint, 10::numeric);
COMMIT;

-- Demo D: purchase receipt. The procedure updates receipt lines, PO status and inventory.
BEGIN;
CALL receive_purchase_order(1::bigint, 'warehouse-user',
    '[{"purchase_order_line_id":1,"quantity":100},{"purchase_order_line_id":2,"quantity":1000}]'::jsonb);
COMMIT;

-- Demo E: sales shipment. This fails and rolls back if finished stock is insufficient.
BEGIN;
CALL ship_sales_order(1::bigint);
COMMIT;

-- Demo F: explicit rollback demonstration.
BEGIN;
UPDATE inventory SET quantity_on_hand = quantity_on_hand + 999 WHERE product_id = 1;
ROLLBACK;

-- Demo G: concurrency test.
-- The following block is intentionally commented out. To test concurrency in
-- pgAdmin, open TWO Query Tool windows connected to furniture_erp.
--
-- Session A: execute these statements, but do not COMMIT yet:
-- SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
-- BEGIN;
-- CALL issue_materials_for_production(1::bigint);
--
-- Session B: in the second Query Tool window, execute these statements:
-- SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
-- BEGIN;
-- CALL issue_materials_for_production(2::bigint);
--
-- Session B may wait while Session A holds inventory row locks. Return to
-- Session A and execute COMMIT; then Session B can continue. Finish Session B:
-- COMMIT;
--
-- If PostgreSQL reports a serialization failure, execute ROLLBACK in that
-- session and retry the complete transaction. Do not run both sessions against
-- the same production order, because that would attempt to issue its materials
-- twice.
