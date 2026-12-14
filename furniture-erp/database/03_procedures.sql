SET search_path TO erp, public;

CREATE OR REPLACE PROCEDURE receive_purchase_order(
    p_purchase_order_id bigint, p_received_by varchar, p_items jsonb)
LANGUAGE plpgsql AS $$
DECLARE v_item jsonb; v_line purchase_order_line%ROWTYPE; v_qty numeric; v_receipt_id bigint;
BEGIN
    SELECT * INTO v_line FROM purchase_order_line WHERE false;
    INSERT INTO goods_receipt(receipt_number, purchase_order_id, received_by)
    VALUES ('GR-' || to_char(clock_timestamp(), 'YYYYMMDDHH24MISSMS'), p_purchase_order_id, p_received_by)
    RETURNING goods_receipt_id INTO v_receipt_id;

    FOR v_item IN SELECT * FROM jsonb_array_elements(p_items) LOOP
        SELECT * INTO v_line FROM purchase_order_line
        WHERE purchase_order_line_id = (v_item->>'purchase_order_line_id')::bigint
        FOR UPDATE;
        IF NOT FOUND OR v_line.purchase_order_id <> p_purchase_order_id THEN
            RAISE EXCEPTION 'Purchase order line is invalid for purchase order %', p_purchase_order_id;
        END IF;
        v_qty := (v_item->>'quantity')::numeric;
        IF v_qty <= 0 OR v_line.received_quantity + v_qty > v_line.ordered_quantity THEN
            RAISE EXCEPTION 'Receipt quantity exceeds remaining quantity for line %', v_line.purchase_order_line_id;
        END IF;
        INSERT INTO goods_receipt_line(goods_receipt_id, purchase_order_line_id, received_quantity)
        VALUES (v_receipt_id, v_line.purchase_order_line_id, v_qty);
        UPDATE purchase_order_line SET received_quantity = received_quantity + v_qty
        WHERE purchase_order_line_id = v_line.purchase_order_line_id;
        PERFORM adjust_inventory(
            (SELECT warehouse_id FROM purchase_order WHERE purchase_order_id = p_purchase_order_id),
            v_line.product_id, v_qty, 'PURCHASE_RECEIPT', 'goods_receipt', v_receipt_id,
            'Goods receipt ' || v_receipt_id);
    END LOOP;
    UPDATE purchase_order po SET status = CASE WHEN NOT EXISTS (
        SELECT 1 FROM purchase_order_line l WHERE l.purchase_order_id = po.purchase_order_id
          AND l.received_quantity < l.ordered_quantity) THEN 'RECEIVED'::purchase_status
        ELSE 'PARTIALLY_RECEIVED'::purchase_status END
    WHERE po.purchase_order_id = p_purchase_order_id;
END;
$$;

CREATE OR REPLACE PROCEDURE issue_materials_for_production(p_production_order_id bigint)
LANGUAGE plpgsql AS $$
DECLARE v_po production_order%ROWTYPE; v_req record; v_existing numeric;
BEGIN
    SELECT * INTO v_po FROM production_order WHERE production_order_id = p_production_order_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Production order % does not exist', p_production_order_id; END IF;
    IF v_po.status IN ('COMPLETED','CANCELLED') THEN RAISE EXCEPTION 'Production order is closed'; END IF;

    -- Lock inventory rows in a stable product order to reduce deadlock risk.
    FOR v_req IN SELECT * FROM get_bom_requirements(v_po.product_id, v_po.planned_quantity) ORDER BY material_id LOOP
        PERFORM 1 FROM inventory WHERE warehouse_id = v_po.warehouse_id AND product_id = v_req.material_id FOR UPDATE;
        IF COALESCE(get_available_stock(v_po.warehouse_id, v_req.material_id), 0) < v_req.required_quantity THEN
            RAISE EXCEPTION 'Insufficient raw material %; required %, available %',
                v_req.material_sku, v_req.required_quantity,
                COALESCE(get_available_stock(v_po.warehouse_id, v_req.material_id), 0);
        END IF;
    END LOOP;

    FOR v_req IN SELECT * FROM get_bom_requirements(v_po.product_id, v_po.planned_quantity) ORDER BY material_id LOOP
        INSERT INTO production_material_issue(production_order_id, product_id, quantity)
        VALUES (p_production_order_id, v_req.material_id, v_req.required_quantity);
        PERFORM adjust_inventory(v_po.warehouse_id, v_req.material_id, -v_req.required_quantity,
                                 'PRODUCTION_ISSUE', 'production_order', p_production_order_id,
                                 'Material issue for ' || v_po.production_number);
    END LOOP;
    UPDATE production_order SET status = 'IN_PROGRESS' WHERE production_order_id = p_production_order_id;
END;
$$;

CREATE OR REPLACE PROCEDURE complete_production(p_production_order_id bigint, p_quantity numeric)
LANGUAGE plpgsql AS $$
DECLARE v_po production_order%ROWTYPE;
BEGIN
    IF p_quantity <= 0 THEN RAISE EXCEPTION 'Completion quantity must be positive'; END IF;
    SELECT * INTO v_po FROM production_order WHERE production_order_id = p_production_order_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Production order % does not exist', p_production_order_id; END IF;
    IF v_po.produced_quantity + p_quantity > v_po.planned_quantity THEN
        RAISE EXCEPTION 'Completion quantity exceeds planned quantity';
    END IF;
    INSERT INTO production_output(production_order_id, product_id, quantity)
    VALUES (p_production_order_id, v_po.product_id, p_quantity);
    PERFORM adjust_inventory(v_po.warehouse_id, v_po.product_id, p_quantity,
                             'PRODUCTION_OUTPUT', 'production_order', p_production_order_id,
                             'Finished goods output for ' || v_po.production_number);
    UPDATE production_order
    SET produced_quantity = produced_quantity + p_quantity,
        status = CASE WHEN produced_quantity + p_quantity = planned_quantity
                      THEN 'COMPLETED' ELSE 'IN_PROGRESS' END
    WHERE production_order_id = p_production_order_id;
END;
$$;

CREATE OR REPLACE PROCEDURE ship_sales_order(p_sales_order_id bigint)
LANGUAGE plpgsql AS $$
DECLARE v_so sales_order%ROWTYPE; v_line record; v_delivery_id bigint;
BEGIN
    SELECT * INTO v_so FROM sales_order WHERE sales_order_id = p_sales_order_id FOR UPDATE;
    IF NOT FOUND OR v_so.status = 'CANCELLED' THEN RAISE EXCEPTION 'Sales order is invalid or cancelled'; END IF;
    FOR v_line IN SELECT * FROM sales_order_line WHERE sales_order_id = p_sales_order_id ORDER BY product_id LOOP
        PERFORM 1 FROM inventory WHERE warehouse_id = v_so.warehouse_id AND product_id = v_line.product_id FOR UPDATE;
        IF COALESCE(get_available_stock(v_so.warehouse_id, v_line.product_id), 0) < v_line.quantity THEN
            RAISE EXCEPTION 'Insufficient finished stock for product %', v_line.product_id;
        END IF;
    END LOOP;
    INSERT INTO delivery(delivery_number, sales_order_id, address, delivery_date, status)
    VALUES ('DEL-' || to_char(clock_timestamp(), 'YYYYMMDDHH24MISSMS'), p_sales_order_id,
            (SELECT address FROM customer WHERE customer_id = v_so.customer_id), current_date, 'DISPATCHED')
    RETURNING delivery_id INTO v_delivery_id;
    FOR v_line IN SELECT * FROM sales_order_line WHERE sales_order_id = p_sales_order_id LOOP
        PERFORM adjust_inventory(v_so.warehouse_id, v_line.product_id, -v_line.quantity,
                                 'SALES_SHIPMENT', 'delivery', v_delivery_id, 'Shipment for ' || v_so.so_number);
    END LOOP;
    UPDATE sales_order SET status = 'DELIVERED' WHERE sales_order_id = p_sales_order_id;
END;
$$;
