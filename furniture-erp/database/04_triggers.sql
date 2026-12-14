SET search_path TO erp, public;

CREATE OR REPLACE FUNCTION validate_bom_products()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_parent product_type; v_component product_type;
BEGIN
    SELECT product_type INTO v_parent FROM product WHERE product_id = NEW.parent_product_id;
    SELECT product_type INTO v_component FROM product WHERE product_id = NEW.component_product_id;
    IF v_parent = 'RAW_MATERIAL' THEN RAISE EXCEPTION 'Raw material cannot have a BOM'; END IF;
    IF v_component = 'FINISHED_GOOD' THEN RAISE EXCEPTION 'Finished good cannot be a BOM component'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_validate_bom BEFORE INSERT OR UPDATE ON bill_of_material
FOR EACH ROW EXECUTE FUNCTION validate_bom_products();

CREATE OR REPLACE FUNCTION set_sales_order_status()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM sales_order_line WHERE sales_order_id = COALESCE(NEW.sales_order_id, OLD.sales_order_id)) THEN
        UPDATE sales_order SET status = CASE WHEN status = 'DRAFT' THEN 'CONFIRMED' ELSE status END
        WHERE sales_order_id = COALESCE(NEW.sales_order_id, OLD.sales_order_id);
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$;
CREATE TRIGGER trg_sales_line_status AFTER INSERT OR UPDATE OR DELETE ON sales_order_line
FOR EACH ROW EXECUTE FUNCTION set_sales_order_status();

CREATE OR REPLACE FUNCTION update_purchase_status()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE purchase_order SET status = CASE WHEN received_quantity = ordered_quantity THEN 'RECEIVED'
        WHEN received_quantity > 0 THEN 'PARTIALLY_RECEIVED' ELSE status END
    FROM (SELECT purchase_order_id, SUM(ordered_quantity) ordered_quantity, SUM(received_quantity) received_quantity
          FROM purchase_order_line WHERE purchase_order_id = NEW.purchase_order_id GROUP BY purchase_order_id) x
    WHERE purchase_order.purchase_order_id = x.purchase_order_id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_purchase_line_status AFTER UPDATE OF received_quantity ON purchase_order_line
FOR EACH ROW EXECUTE FUNCTION update_purchase_status();

CREATE TRIGGER trg_audit_inventory AFTER INSERT OR UPDATE OR DELETE ON inventory
FOR EACH ROW EXECUTE FUNCTION audit_row_change('product_id');
CREATE TRIGGER trg_audit_production AFTER INSERT OR UPDATE OR DELETE ON production_order
FOR EACH ROW EXECUTE FUNCTION audit_row_change('production_order_id');
CREATE TRIGGER trg_audit_sales AFTER INSERT OR UPDATE OR DELETE ON sales_order
FOR EACH ROW EXECUTE FUNCTION audit_row_change('sales_order_id');
