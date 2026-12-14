SET search_path TO erp, public;

INSERT INTO category(category_name, description) VALUES
('Tables','Dining and work tables'),('Chairs','Dining and office chairs'),('Storage','Wardrobes and cabinets'),
('Wood','Wood and board materials'),('Hardware','Fasteners and fittings'),('Textile','Fabric and upholstery materials');

INSERT INTO warehouse(warehouse_code, warehouse_name, location) VALUES
('WH-MAIN','Main Factory Warehouse','Kunming Industrial Park'),('WH-FIN','Finished Goods Warehouse','Kunming Logistics Area');

INSERT INTO supplier(supplier_code, supplier_name, phone, email, address)
SELECT 'SUP-' || lpad(g::text,3,'0'), 'Supplier ' || g, '0871-555-' || lpad(g::text,4,'0'),
       'supplier' || g || '@example.com', 'Industrial Road ' || g
FROM generate_series(1,10) g;

INSERT INTO customer(customer_code, customer_name, phone, email, address)
SELECT 'CUS-' || lpad(g::text,3,'0'), 'Customer ' || g, '1380000' || lpad(g::text,4,'0'),
       'customer' || g || '@example.com', 'Customer Street ' || g
FROM generate_series(1,15) g;

INSERT INTO product(sku, product_name, product_type, category_id, unit_of_measure, standard_cost, selling_price, dimensions)
VALUES
('MAT-WOOD-OAK','Oak Wood Board','RAW_MATERIAL',(SELECT category_id FROM category WHERE category_name='Wood'),'sheet',180, NULL,'{"thickness_mm":18}'),
('MAT-WOOD-PINE','Pine Wood Board','RAW_MATERIAL',(SELECT category_id FROM category WHERE category_name='Wood'),'sheet',120, NULL,'{"thickness_mm":18}'),
('MAT-FABRIC-GRY','Grey Upholstery Fabric','RAW_MATERIAL',(SELECT category_id FROM category WHERE category_name='Textile'),'meter',45, NULL,'{"width_cm":140}'),
('MAT-METAL-LEG','Metal Table Leg','RAW_MATERIAL',(SELECT category_id FROM category WHERE category_name='Hardware'),'piece',25, NULL,'{}'),
('MAT-SCREW-M8','M8 Furniture Screw','RAW_MATERIAL',(SELECT category_id FROM category WHERE category_name='Hardware'),'piece',0.8, NULL,'{}'),
('MAT-GLASS-CLR','Clear Glass Panel','RAW_MATERIAL',(SELECT category_id FROM category WHERE category_name='Wood'),'piece',220, NULL,'{"thickness_mm":8}'),
('SUB-TABLE-TOP','Table Top Assembly','SUBASSEMBLY',(SELECT category_id FROM category WHERE category_name='Tables'),'piece',380, NULL,'{}'),
('SUB-CHAIR-SEAT','Chair Seat Assembly','SUBASSEMBLY',(SELECT category_id FROM category WHERE category_name='Chairs'),'piece',150, NULL,'{}'),
('FG-OAK-TABLE','Oak Dining Table','FINISHED_GOOD',(SELECT category_id FROM category WHERE category_name='Tables'),'piece',650,1299,'{"length_cm":180,"width_cm":90}'),
('FG-GREY-CHAIR','Grey Dining Chair','FINISHED_GOOD',(SELECT category_id FROM category WHERE category_name='Chairs'),'piece',280,699,'{"height_cm":85}'),
('FG-WARDROBE','Two-Door Wardrobe','FINISHED_GOOD',(SELECT category_id FROM category WHERE category_name='Storage'),'piece',1100,2499,'{"height_cm":200,"width_cm":120}');

INSERT INTO bill_of_material(parent_product_id, component_product_id, quantity_required, scrap_percent)
VALUES
((SELECT product_id FROM product WHERE sku='SUB-TABLE-TOP'),(SELECT product_id FROM product WHERE sku='MAT-WOOD-OAK'),1.2,5),
((SELECT product_id FROM product WHERE sku='SUB-TABLE-TOP'),(SELECT product_id FROM product WHERE sku='MAT-SCREW-M8'),8,0),
((SELECT product_id FROM product WHERE sku='FG-OAK-TABLE'),(SELECT product_id FROM product WHERE sku='SUB-TABLE-TOP'),1,0),
((SELECT product_id FROM product WHERE sku='FG-OAK-TABLE'),(SELECT product_id FROM product WHERE sku='MAT-METAL-LEG'),4,2),
((SELECT product_id FROM product WHERE sku='SUB-CHAIR-SEAT'),(SELECT product_id FROM product WHERE sku='MAT-WOOD-PINE'),0.5,5),
((SELECT product_id FROM product WHERE sku='SUB-CHAIR-SEAT'),(SELECT product_id FROM product WHERE sku='MAT-FABRIC-GRY'),1.1,3),
((SELECT product_id FROM product WHERE sku='FG-GREY-CHAIR'),(SELECT product_id FROM product WHERE sku='SUB-CHAIR-SEAT'),1,0),
((SELECT product_id FROM product WHERE sku='FG-GREY-CHAIR'),(SELECT product_id FROM product WHERE sku='MAT-METAL-LEG'),4,0),
((SELECT product_id FROM product WHERE sku='FG-WARDROBE'),(SELECT product_id FROM product WHERE sku='MAT-WOOD-PINE'),4,8),
((SELECT product_id FROM product WHERE sku='FG-WARDROBE'),(SELECT product_id FROM product WHERE sku='MAT-GLASS-CLR'),2,2),
((SELECT product_id FROM product WHERE sku='FG-WARDROBE'),(SELECT product_id FROM product WHERE sku='MAT-SCREW-M8'),20,0);

INSERT INTO inventory(warehouse_id, product_id, quantity_on_hand, reorder_level)
SELECT (SELECT warehouse_id FROM warehouse WHERE warehouse_code='WH-MAIN'), product_id,
       CASE WHEN product_type='RAW_MATERIAL' THEN 500 ELSE 0 END, 50
FROM product;
INSERT INTO inventory(warehouse_id, product_id, quantity_on_hand, reorder_level)
SELECT (SELECT warehouse_id FROM warehouse WHERE warehouse_code='WH-FIN'), product_id,
       CASE WHEN product_type='FINISHED_GOOD' THEN 5 ELSE 0 END, 2
FROM product;

INSERT INTO purchase_order(po_number, supplier_id, warehouse_id, status)
VALUES ('PO-2026-0001',1,1,'ORDERED'),('PO-2026-0002',2,1,'ORDERED');
INSERT INTO purchase_order_line(purchase_order_id, product_id, ordered_quantity, unit_price)
VALUES (1,(SELECT product_id FROM product WHERE sku='MAT-WOOD-OAK'),100,180),
       (1,(SELECT product_id FROM product WHERE sku='MAT-SCREW-M8'),1000,0.8),
       (2,(SELECT product_id FROM product WHERE sku='MAT-FABRIC-GRY'),100,45);

INSERT INTO sales_order(so_number, customer_id, warehouse_id, status)
VALUES ('SO-2026-0001',1,2,'DRAFT'),('SO-2026-0002',2,2,'DRAFT');
INSERT INTO sales_order_line(sales_order_id, product_id, quantity, unit_price)
VALUES (1,(SELECT product_id FROM product WHERE sku='FG-OAK-TABLE'),2,1299),
       (2,(SELECT product_id FROM product WHERE sku='FG-GREY-CHAIR'),3,699);

INSERT INTO production_order(production_number, product_id, warehouse_id, sales_order_id, planned_quantity, status)
VALUES ('PROD-2026-0001',(SELECT product_id FROM product WHERE sku='FG-OAK-TABLE'),1,1,10,'CONFIRMED'),
       ('PROD-2026-0002',(SELECT product_id FROM product WHERE sku='FG-GREY-CHAIR'),1,2,8,'CONFIRMED');
