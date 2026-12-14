SET search_path TO erp, public;

-- 1. Product catalogue
SELECT p.sku, p.product_name, c.category_name, p.selling_price FROM product p LEFT JOIN category c USING(category_id) WHERE p.active ORDER BY c.category_name, p.product_name;
-- 2. Low-stock report
SELECT w.warehouse_code, p.sku, p.product_name, i.quantity_on_hand, i.reorder_level FROM inventory i JOIN warehouse w USING(warehouse_id) JOIN product p USING(product_id) WHERE i.quantity_on_hand <= i.reorder_level;
-- 3. Multi-level recursive BOM explosion
SELECT * FROM get_bom_requirements((SELECT product_id FROM product WHERE sku='FG-OAK-TABLE'), 10);
-- 4. Available finished goods
SELECT w.warehouse_code, p.sku, p.product_name, get_available_stock(i.warehouse_id,i.product_id) AS available FROM inventory i JOIN warehouse w USING(warehouse_id) JOIN product p USING(product_id) WHERE p.product_type='FINISHED_GOOD';
-- 5. Purchase order status
SELECT po.po_number, s.supplier_name, po.status, SUM(l.ordered_quantity) ordered, SUM(l.received_quantity) received FROM purchase_order po JOIN supplier s USING(supplier_id) JOIN purchase_order_line l USING(purchase_order_id) GROUP BY po.po_number,s.supplier_name,po.status;
-- 6. Sales order totals
SELECT so.so_number, c.customer_name, so.status, calculate_sales_order_total(so.sales_order_id) AS total FROM sales_order so JOIN customer c USING(customer_id);
-- 7. Production progress
SELECT production_number, p.product_name, planned_quantity, produced_quantity, status FROM production_order po JOIN product p USING(product_id);
-- 8. Inventory movement history
SELECT movement_time, p.sku, movement_type, quantity, notes FROM inventory_movement im JOIN product p USING(product_id) ORDER BY movement_time DESC;
-- 9. Supplier spend by supplier
SELECT s.supplier_name, SUM(l.ordered_quantity*l.unit_price) AS committed_value FROM supplier s JOIN purchase_order po USING(supplier_id) JOIN purchase_order_line l USING(purchase_order_id) GROUP BY s.supplier_name ORDER BY committed_value DESC;
-- 10. Customer order value
SELECT c.customer_name, SUM(calculate_sales_order_total(so.sales_order_id)) AS order_value FROM customer c JOIN sales_order so USING(customer_id) GROUP BY c.customer_name ORDER BY order_value DESC;
