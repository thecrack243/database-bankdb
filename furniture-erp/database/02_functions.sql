SET search_path TO erp, public;

CREATE OR REPLACE FUNCTION get_available_stock(p_warehouse_id bigint, p_product_id bigint)
RETURNS numeric LANGUAGE sql STABLE AS $$
    SELECT COALESCE(quantity_on_hand - quantity_reserved, 0)
    FROM inventory
    WHERE warehouse_id = p_warehouse_id AND product_id = p_product_id;
$$;

CREATE OR REPLACE FUNCTION get_bom_requirements(p_product_id bigint, p_quantity numeric)
RETURNS TABLE(material_id bigint, material_sku varchar, material_name varchar, required_quantity numeric)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE exploded(component_id, required_qty, depth, path) AS (
        SELECT b.component_product_id,
               p_quantity * b.quantity_required * (1 + b.scrap_percent / 100),
               1,
               ARRAY[p_product_id, b.component_product_id]
        FROM bill_of_material b
        WHERE b.parent_product_id = p_product_id

        UNION ALL

        SELECT b.component_product_id,
               e.required_qty * b.quantity_required * (1 + b.scrap_percent / 100),
               e.depth + 1,
               e.path || b.component_product_id
        FROM exploded e
        JOIN bill_of_material b ON b.parent_product_id = e.component_id
        WHERE e.depth < 50
          AND NOT b.component_product_id = ANY(e.path)
    )
    SELECT p.product_id, p.sku, p.product_name, SUM(e.required_qty)::numeric
    FROM exploded e
    JOIN product p ON p.product_id = e.component_id
    WHERE p.product_type = 'RAW_MATERIAL'
    GROUP BY p.product_id, p.sku, p.product_name
    ORDER BY p.product_id;
$$;

CREATE OR REPLACE FUNCTION calculate_sales_order_total(p_sales_order_id bigint)
RETURNS numeric LANGUAGE sql STABLE AS $$
    SELECT COALESCE(SUM(quantity * unit_price), 0)::numeric(14,2)
    FROM sales_order_line WHERE sales_order_id = p_sales_order_id;
$$;

CREATE OR REPLACE FUNCTION adjust_inventory(
    p_warehouse_id bigint, p_product_id bigint, p_quantity_delta numeric,
    p_movement_type movement_type, p_reference_table varchar DEFAULT NULL,
    p_reference_id bigint DEFAULT NULL, p_notes text DEFAULT NULL)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE v_new_quantity numeric;
BEGIN
    INSERT INTO inventory(warehouse_id, product_id, quantity_on_hand)
    VALUES (p_warehouse_id, p_product_id, 0)
    ON CONFLICT (warehouse_id, product_id) DO NOTHING;

    SELECT quantity_on_hand + p_quantity_delta INTO v_new_quantity
    FROM inventory
    WHERE warehouse_id = p_warehouse_id AND product_id = p_product_id
    FOR UPDATE;

    IF v_new_quantity < 0 THEN
        RAISE EXCEPTION 'Insufficient stock for product %, warehouse %. Requested delta %, resulting quantity %',
            p_product_id, p_warehouse_id, p_quantity_delta, v_new_quantity
            USING ERRCODE = '23514';
    END IF;

    UPDATE inventory
    SET quantity_on_hand = v_new_quantity, updated_at = now()
    WHERE warehouse_id = p_warehouse_id AND product_id = p_product_id;

    INSERT INTO inventory_movement(warehouse_id, product_id, movement_type, quantity,
                                   reference_table, reference_id, notes)
    VALUES (p_warehouse_id, p_product_id, p_movement_type, p_quantity_delta,
            p_reference_table, p_reference_id, p_notes);
END;
$$;

CREATE OR REPLACE FUNCTION audit_row_change()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO audit_log(table_name, operation, row_identifier, old_data, new_data)
    VALUES (TG_TABLE_NAME, TG_OP,
            COALESCE(to_jsonb(NEW)->>TG_ARGV[0], to_jsonb(OLD)->>TG_ARGV[0]),
            CASE WHEN TG_OP IN ('UPDATE','DELETE') THEN to_jsonb(OLD) END,
            CASE WHEN TG_OP IN ('INSERT','UPDATE') THEN to_jsonb(NEW) END);
    RETURN COALESCE(NEW, OLD);
END;
$$;
