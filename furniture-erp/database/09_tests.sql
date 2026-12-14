SET search_path TO erp, public;

DO $$
DECLARE v_count integer; v_required numeric; v_available numeric;
BEGIN
    SELECT count(*) INTO v_count FROM product;
    IF v_count < 10 THEN RAISE EXCEPTION 'Seed test failed: expected at least 10 products'; END IF;
    SELECT required_quantity INTO v_required FROM get_bom_requirements((SELECT product_id FROM product WHERE sku='FG-OAK-TABLE'), 1) WHERE material_sku='MAT-WOOD-OAK';
    IF v_required IS NULL OR v_required <= 0 THEN RAISE EXCEPTION 'Recursive BOM test failed'; END IF;
    SELECT get_available_stock(1,(SELECT product_id FROM product WHERE sku='MAT-WOOD-OAK')) INTO v_available;
    IF v_available IS NULL THEN RAISE EXCEPTION 'Inventory test failed'; END IF;
    RAISE NOTICE 'Database tests passed: products=%, oak_required_for_one=%, oak_available=%', v_count, v_required, v_available;
END $$;

-- Expected failure test: the transaction must leave inventory unchanged.
BEGIN;
DO $$ BEGIN
    PERFORM adjust_inventory(1, (SELECT product_id FROM product WHERE sku='MAT-WOOD-OAK'), -999999, 'PRODUCTION_ISSUE');
    RAISE EXCEPTION 'Expected insufficient-stock exception did not occur';
EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'Expected insufficient-stock exception received';
END $$;
ROLLBACK;
