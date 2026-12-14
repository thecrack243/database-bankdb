SET search_path TO erp, public;

-- Run as a PostgreSQL administrator. The application should use a parameterized
-- query layer and never concatenate user input into SQL.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='erp_readonly') THEN CREATE ROLE erp_readonly NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='erp_operator') THEN CREATE ROLE erp_operator NOLOGIN; END IF;
END $$;

REVOKE ALL ON SCHEMA erp FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA erp FROM PUBLIC;
GRANT USAGE ON SCHEMA erp TO erp_readonly, erp_operator;
GRANT SELECT ON ALL TABLES IN SCHEMA erp TO erp_readonly;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA erp TO erp_operator;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA erp TO erp_operator;
GRANT EXECUTE ON FUNCTION get_available_stock(bigint,bigint), get_bom_requirements(bigint,numeric), calculate_sales_order_total(bigint) TO erp_readonly, erp_operator;
GRANT EXECUTE ON FUNCTION adjust_inventory(bigint,bigint,numeric,movement_type,varchar,bigint,text) TO erp_operator;
GRANT EXECUTE ON PROCEDURE receive_purchase_order(bigint,varchar,jsonb), issue_materials_for_production(bigint), complete_production(bigint,numeric), ship_sales_order(bigint) TO erp_operator;

-- Optional application login examples; set passwords outside source control.
-- CREATE USER furniture_app WITH PASSWORD 'change-me';
-- GRANT erp_operator TO furniture_app;
