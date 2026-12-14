-- Furniture ERP schema. Run while connected to furniture_erp.

CREATE SCHEMA IF NOT EXISTS erp;
SET search_path TO erp, public;

CREATE TYPE product_type AS ENUM ('RAW_MATERIAL', 'SUBASSEMBLY', 'FINISHED_GOOD');
CREATE TYPE order_status AS ENUM ('DRAFT', 'CONFIRMED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED');
CREATE TYPE purchase_status AS ENUM ('DRAFT', 'ORDERED', 'PARTIALLY_RECEIVED', 'RECEIVED', 'CANCELLED');
CREATE TYPE sales_status AS ENUM ('DRAFT', 'CONFIRMED', 'IN_PRODUCTION', 'READY', 'DELIVERED', 'CANCELLED');
CREATE TYPE movement_type AS ENUM ('PURCHASE_RECEIPT', 'PRODUCTION_ISSUE', 'PRODUCTION_OUTPUT', 'SALES_SHIPMENT', 'ADJUSTMENT');

CREATE TABLE category (
    category_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category_name varchar(80) NOT NULL UNIQUE,
    description text
);

CREATE TABLE product (
    product_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku varchar(40) NOT NULL UNIQUE,
    product_name varchar(150) NOT NULL,
    product_type product_type NOT NULL,
    category_id bigint REFERENCES category(category_id),
    unit_of_measure varchar(20) NOT NULL DEFAULT 'piece',
    standard_cost numeric(12,2) NOT NULL DEFAULT 0 CHECK (standard_cost >= 0),
    selling_price numeric(12,2) CHECK (selling_price IS NULL OR selling_price >= 0),
    dimensions jsonb NOT NULL DEFAULT '{}'::jsonb,
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE supplier (
    supplier_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    supplier_code varchar(30) NOT NULL UNIQUE,
    supplier_name varchar(150) NOT NULL,
    phone varchar(40), email varchar(150), address text,
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE customer (
    customer_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_code varchar(30) NOT NULL UNIQUE,
    customer_name varchar(150) NOT NULL,
    phone varchar(40), email varchar(150), address text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE warehouse (
    warehouse_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    warehouse_code varchar(20) NOT NULL UNIQUE,
    warehouse_name varchar(100) NOT NULL,
    location text NOT NULL,
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE inventory (
    warehouse_id bigint NOT NULL REFERENCES warehouse(warehouse_id),
    product_id bigint NOT NULL REFERENCES product(product_id),
    quantity_on_hand numeric(14,3) NOT NULL DEFAULT 0 CHECK (quantity_on_hand >= 0),
    quantity_reserved numeric(14,3) NOT NULL DEFAULT 0 CHECK (quantity_reserved >= 0),
    reorder_level numeric(14,3) NOT NULL DEFAULT 0 CHECK (reorder_level >= 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (warehouse_id, product_id),
    CHECK (quantity_reserved <= quantity_on_hand)
);

CREATE TABLE inventory_movement (
    movement_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    warehouse_id bigint NOT NULL REFERENCES warehouse(warehouse_id),
    product_id bigint NOT NULL REFERENCES product(product_id),
    movement_type movement_type NOT NULL,
    quantity numeric(14,3) NOT NULL CHECK (quantity <> 0),
    reference_table varchar(50), reference_id bigint,
    movement_time timestamptz NOT NULL DEFAULT now(),
    notes text
);

CREATE TABLE bill_of_material (
    bom_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    parent_product_id bigint NOT NULL REFERENCES product(product_id),
    component_product_id bigint NOT NULL REFERENCES product(product_id),
    quantity_required numeric(14,4) NOT NULL CHECK (quantity_required > 0),
    scrap_percent numeric(5,2) NOT NULL DEFAULT 0 CHECK (scrap_percent BETWEEN 0 AND 100),
    UNIQUE (parent_product_id, component_product_id),
    CHECK (parent_product_id <> component_product_id)
);

CREATE TABLE purchase_order (
    purchase_order_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    po_number varchar(30) NOT NULL UNIQUE,
    supplier_id bigint NOT NULL REFERENCES supplier(supplier_id),
    warehouse_id bigint NOT NULL REFERENCES warehouse(warehouse_id),
    status purchase_status NOT NULL DEFAULT 'DRAFT',
    order_date date NOT NULL DEFAULT current_date,
    expected_date date,
    CHECK (expected_date IS NULL OR expected_date >= order_date)
);

CREATE TABLE purchase_order_line (
    purchase_order_line_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    purchase_order_id bigint NOT NULL REFERENCES purchase_order(purchase_order_id) ON DELETE CASCADE,
    product_id bigint NOT NULL REFERENCES product(product_id),
    ordered_quantity numeric(14,3) NOT NULL CHECK (ordered_quantity > 0),
    unit_price numeric(12,2) NOT NULL CHECK (unit_price >= 0),
    received_quantity numeric(14,3) NOT NULL DEFAULT 0 CHECK (received_quantity >= 0),
    UNIQUE (purchase_order_id, product_id),
    CHECK (received_quantity <= ordered_quantity)
);

CREATE TABLE goods_receipt (
    goods_receipt_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    receipt_number varchar(30) NOT NULL UNIQUE,
    purchase_order_id bigint NOT NULL REFERENCES purchase_order(purchase_order_id),
    received_at timestamptz NOT NULL DEFAULT now(),
    received_by varchar(100) NOT NULL
);

CREATE TABLE goods_receipt_line (
    goods_receipt_line_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    goods_receipt_id bigint NOT NULL REFERENCES goods_receipt(goods_receipt_id) ON DELETE CASCADE,
    purchase_order_line_id bigint NOT NULL REFERENCES purchase_order_line(purchase_order_line_id),
    received_quantity numeric(14,3) NOT NULL CHECK (received_quantity > 0),
    UNIQUE (goods_receipt_id, purchase_order_line_id)
);

CREATE TABLE sales_order (
    sales_order_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    so_number varchar(30) NOT NULL UNIQUE,
    customer_id bigint NOT NULL REFERENCES customer(customer_id),
    warehouse_id bigint NOT NULL REFERENCES warehouse(warehouse_id),
    status sales_status NOT NULL DEFAULT 'DRAFT',
    order_date date NOT NULL DEFAULT current_date,
    requested_delivery_date date
);

CREATE TABLE sales_order_line (
    sales_order_line_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sales_order_id bigint NOT NULL REFERENCES sales_order(sales_order_id) ON DELETE CASCADE,
    product_id bigint NOT NULL REFERENCES product(product_id),
    quantity numeric(14,3) NOT NULL CHECK (quantity > 0),
    unit_price numeric(12,2) NOT NULL CHECK (unit_price >= 0),
    UNIQUE (sales_order_id, product_id)
);

CREATE TABLE production_order (
    production_order_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    production_number varchar(30) NOT NULL UNIQUE,
    product_id bigint NOT NULL REFERENCES product(product_id),
    warehouse_id bigint NOT NULL REFERENCES warehouse(warehouse_id),
    sales_order_id bigint REFERENCES sales_order(sales_order_id),
    planned_quantity numeric(14,3) NOT NULL CHECK (planned_quantity > 0),
    produced_quantity numeric(14,3) NOT NULL DEFAULT 0 CHECK (produced_quantity >= 0),
    status order_status NOT NULL DEFAULT 'DRAFT',
    planned_start date NOT NULL DEFAULT current_date,
    planned_end date,
    CHECK (produced_quantity <= planned_quantity)
);

CREATE TABLE production_material_issue (
    issue_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    production_order_id bigint NOT NULL REFERENCES production_order(production_order_id) ON DELETE CASCADE,
    product_id bigint NOT NULL REFERENCES product(product_id),
    quantity numeric(14,3) NOT NULL CHECK (quantity > 0),
    issued_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE production_output (
    output_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    production_order_id bigint NOT NULL REFERENCES production_order(production_order_id) ON DELETE CASCADE,
    product_id bigint NOT NULL REFERENCES product(product_id),
    quantity numeric(14,3) NOT NULL CHECK (quantity > 0),
    produced_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE delivery (
    delivery_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    delivery_number varchar(30) NOT NULL UNIQUE,
    sales_order_id bigint NOT NULL REFERENCES sales_order(sales_order_id),
    delivery_date date,
    address text NOT NULL,
    status varchar(20) NOT NULL DEFAULT 'PLANNED' CHECK (status IN ('PLANNED','DISPATCHED','DELIVERED','CANCELLED'))
);

CREATE TABLE payment (
    payment_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sales_order_id bigint NOT NULL REFERENCES sales_order(sales_order_id),
    payment_date date NOT NULL DEFAULT current_date,
    amount numeric(14,2) NOT NULL CHECK (amount > 0),
    method varchar(30) NOT NULL,
    reference varchar(80)
);

CREATE TABLE audit_log (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    table_name text NOT NULL,
    operation text NOT NULL,
    row_identifier text,
    changed_at timestamptz NOT NULL DEFAULT now(),
    changed_by text NOT NULL DEFAULT current_user,
    old_data jsonb,
    new_data jsonb
);

CREATE INDEX idx_product_type ON product(product_type);
CREATE INDEX idx_inventory_product ON inventory(product_id);
CREATE INDEX idx_inventory_movement_product_time ON inventory_movement(product_id, movement_time);
CREATE INDEX idx_bom_parent ON bill_of_material(parent_product_id);
CREATE INDEX idx_bom_component ON bill_of_material(component_product_id);
CREATE INDEX idx_po_supplier_status ON purchase_order(supplier_id, status);
CREATE INDEX idx_so_customer_status ON sales_order(customer_id, status);
CREATE INDEX idx_production_status ON production_order(status);
