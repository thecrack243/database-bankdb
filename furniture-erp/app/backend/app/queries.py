"""Read queries. All SQL is parameterised and schema-qualified (erp.*).

Availability and totals are computed by the existing PostgreSQL functions
(erp.get_available_stock, erp.calculate_sales_order_total,
erp.get_bom_requirements) rather than re-implemented here.
"""
from __future__ import annotations

from typing import Optional

PRODUCT_TYPES = {"RAW_MATERIAL", "SUBASSEMBLY", "FINISHED_GOOD"}
PURCHASE_STATUSES = {"DRAFT", "ORDERED", "PARTIALLY_RECEIVED", "RECEIVED", "CANCELLED"}
SALES_STATUSES = {"DRAFT", "CONFIRMED", "IN_PRODUCTION", "READY", "DELIVERED", "CANCELLED"}
PRODUCTION_STATUSES = {"DRAFT", "CONFIRMED", "IN_PROGRESS", "COMPLETED", "CANCELLED"}
MOVEMENT_TYPES = {
    "PURCHASE_RECEIPT",
    "PRODUCTION_ISSUE",
    "PRODUCTION_OUTPUT",
    "SALES_SHIPMENT",
    "ADJUSTMENT",
}


def _all(cur, sql, params=()):
    cur.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


def _one(cur, sql, params=()):
    cur.execute(sql, params)
    row = cur.fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------- dashboard
def dashboard(cur) -> dict:
    by_status = {}
    for key, table, status_col in (
        ("purchase_orders_by_status", "erp.purchase_order", "status"),
        ("sales_orders_by_status", "erp.sales_order", "status"),
        ("production_orders_by_status", "erp.production_order", "status"),
    ):
        rows = _all(
            cur,
            f"SELECT {status_col}::text AS status, count(*) AS count "
            f"FROM {table} GROUP BY {status_col} ORDER BY {status_col}",
        )
        by_status[key] = {r["status"]: r["count"] for r in rows}

    products = _one(
        cur,
        "SELECT count(*) AS total, "
        "count(*) FILTER (WHERE product_type='FINISHED_GOOD') AS finished_goods, "
        "count(*) FILTER (WHERE product_type='RAW_MATERIAL') AS raw_materials, "
        "count(*) FILTER (WHERE product_type='SUBASSEMBLY') AS subassemblies "
        "FROM erp.product WHERE active",
    )
    inventory = _one(
        cur,
        "SELECT count(*) AS inventory_rows, "
        "count(*) FILTER (WHERE quantity_on_hand <= reorder_level) AS low_stock_rows, "
        "count(*) FILTER (WHERE quantity_on_hand < 0) AS negative_stock_rows "
        "FROM erp.inventory",
    )
    warehouses = _all(
        cur,
        "SELECT w.warehouse_id, w.warehouse_code, w.warehouse_name, w.location, "
        "count(i.*) FILTER (WHERE i.product_id IS NOT NULL) AS stocked_products "
        "FROM erp.warehouse w LEFT JOIN erp.inventory i USING (warehouse_id) "
        "WHERE w.active GROUP BY w.warehouse_id ORDER BY w.warehouse_id",
    )
    return {
        "products": products,
        "inventory": inventory,
        **by_status,
        "warehouses": warehouses,
        "recent_inventory_movements": list_movements(cur, None, None, None, 10, 0),
        "recent_audit_log": list_audit(cur, None, 10, 0),
    }


# ------------------------------------------------------------------ products
def list_products(cur, product_type: Optional[str], active: Optional[bool], limit, offset):
    sql = (
        "SELECT p.product_id, p.sku, p.product_name, p.product_type::text AS product_type, "
        "c.category_name, p.unit_of_measure, p.standard_cost, p.selling_price, p.active, "
        "COALESCE((SELECT SUM(i.quantity_on_hand) FROM erp.inventory i "
        "          WHERE i.product_id = p.product_id), 0) AS total_quantity_on_hand, "
        "COALESCE((SELECT SUM(erp.get_available_stock(i.warehouse_id, i.product_id)) "
        "          FROM erp.inventory i WHERE i.product_id = p.product_id), 0) AS total_quantity_available "
        "FROM erp.product p LEFT JOIN erp.category c USING (category_id) WHERE 1=1"
    )
    params: list = []
    if product_type:
        sql += " AND p.product_type = %s::erp.product_type"
        params.append(product_type)
    if active is not None:
        sql += " AND p.active = %s"
        params.append(active)
    sql += " ORDER BY p.product_type, p.product_name LIMIT %s OFFSET %s"
    params.extend([limit, offset])
    return _all(cur, sql, params)


def get_product(cur, product_id: int):
    return _one(
        cur,
        "SELECT p.*, c.category_name FROM erp.product p "
        "LEFT JOIN erp.category c USING (category_id) WHERE p.product_id = %s",
        (product_id,),
    )


def direct_bom(cur, product_id: int):
    """Direct BOM lines for a parent product (one level)."""
    return _all(
        cur,
        "SELECT b.bom_id, b.parent_product_id, b.component_product_id, "
        "cp.sku AS component_sku, cp.product_name AS component_name, "
        "cp.product_type::text AS component_type, b.quantity_required, b.scrap_percent "
        "FROM erp.bill_of_material b JOIN erp.product cp ON cp.product_id = b.component_product_id "
        "WHERE b.parent_product_id = %s ORDER BY b.component_product_id",
        (product_id,),
    )


def bom_requirements(cur, product_id: int, quantity):
    """Multi-level recursive explosion via erp.get_bom_requirements."""
    return _all(
        cur,
        "SELECT material_id, material_sku, material_name, required_quantity "
        "FROM erp.get_bom_requirements(%s, %s) ORDER BY material_id",
        (product_id, quantity),
    )


# ----------------------------------------------------------------- inventory
def list_inventory(cur, warehouse_id, product_id, product_type, low_stock, limit, offset):
    sql = (
        "SELECT i.warehouse_id, w.warehouse_code, w.warehouse_name, i.product_id, "
        "p.sku, p.product_name, p.product_type::text AS product_type, p.unit_of_measure, "
        "i.quantity_on_hand, i.quantity_reserved, "
        "COALESCE(erp.get_available_stock(i.warehouse_id, i.product_id), 0) AS quantity_available, "
        "i.reorder_level, (i.quantity_on_hand <= i.reorder_level) AS is_low_stock, i.updated_at "
        "FROM erp.inventory i "
        "JOIN erp.warehouse w USING (warehouse_id) JOIN erp.product p USING (product_id) "
        "WHERE 1=1"
    )
    params: list = []
    if warehouse_id is not None:
        sql += " AND i.warehouse_id = %s"
        params.append(warehouse_id)
    if product_id is not None:
        sql += " AND i.product_id = %s"
        params.append(product_id)
    if product_type:
        sql += " AND p.product_type = %s::erp.product_type"
        params.append(product_type)
    if low_stock:
        sql += " AND i.quantity_on_hand <= i.reorder_level"
    sql += " ORDER BY w.warehouse_code, p.product_type, p.product_name LIMIT %s OFFSET %s"
    params.extend([limit, offset])
    return _all(cur, sql, params)


def list_warehouses(cur):
    return _all(
        cur,
        "SELECT * FROM erp.warehouse WHERE active ORDER BY warehouse_id",
    )


# ------------------------------------------------------------- purchase orders
def list_purchase_orders(cur, status, limit, offset):
    sql = (
        "SELECT po.purchase_order_id, po.po_number, po.status::text AS status, "
        "po.order_date, po.expected_date, po.supplier_id, s.supplier_name, "
        "po.warehouse_id, w.warehouse_code, "
        "COALESCE(SUM(l.ordered_quantity),0) AS total_ordered, "
        "COALESCE(SUM(l.received_quantity),0) AS total_received "
        "FROM erp.purchase_order po "
        "JOIN erp.supplier s USING (supplier_id) JOIN erp.warehouse w USING (warehouse_id) "
        "LEFT JOIN erp.purchase_order_line l USING (purchase_order_id) WHERE 1=1"
    )
    params: list = []
    if status:
        sql += " AND po.status = %s::erp.purchase_status"
        params.append(status)
    sql += (" GROUP BY po.purchase_order_id, s.supplier_name, w.warehouse_code"
            " ORDER BY po.purchase_order_id LIMIT %s OFFSET %s")
    params.extend([limit, offset])
    return _all(cur, sql, params)


def get_purchase_order(cur, purchase_order_id: int):
    po = _one(
        cur,
        "SELECT po.*, s.supplier_name, w.warehouse_code FROM erp.purchase_order po "
        "JOIN erp.supplier s USING (supplier_id) JOIN erp.warehouse w USING (warehouse_id) "
        "WHERE po.purchase_order_id = %s",
        (purchase_order_id,),
    )
    if po is None:
        return None
    po["status"] = str(po["status"])
    po["lines"] = _all(
        cur,
        "SELECT l.*, p.sku, p.product_name, p.unit_of_measure FROM erp.purchase_order_line l "
        "JOIN erp.product p USING (product_id) WHERE l.purchase_order_id = %s "
        "ORDER BY l.purchase_order_line_id",
        (purchase_order_id,),
    )
    return po


# ---------------------------------------------------------------- sales orders
def list_sales_orders(cur, status, limit, offset):
    sql = (
        "SELECT so.sales_order_id, so.so_number, so.status::text AS status, so.order_date, "
        "so.requested_delivery_date, so.customer_id, c.customer_name, "
        "so.warehouse_id, w.warehouse_code, "
        "erp.calculate_sales_order_total(so.sales_order_id) AS total "
        "FROM erp.sales_order so JOIN erp.customer c USING (customer_id) "
        "JOIN erp.warehouse w USING (warehouse_id) WHERE 1=1"
    )
    params: list = []
    if status:
        sql += " AND so.status = %s::erp.sales_status"
        params.append(status)
    sql += " ORDER BY so.sales_order_id LIMIT %s OFFSET %s"
    params.extend([limit, offset])
    return _all(cur, sql, params)


def get_sales_order(cur, sales_order_id: int):
    so = _one(
        cur,
        "SELECT so.*, c.customer_name, w.warehouse_code, "
        "erp.calculate_sales_order_total(so.sales_order_id) AS total "
        "FROM erp.sales_order so JOIN erp.customer c USING (customer_id) "
        "JOIN erp.warehouse w USING (warehouse_id) WHERE so.sales_order_id = %s",
        (sales_order_id,),
    )
    if so is None:
        return None
    so["status"] = str(so["status"])
    so["lines"] = _all(
        cur,
        "SELECT l.*, p.sku, p.product_name, p.unit_of_measure FROM erp.sales_order_line l "
        "JOIN erp.product p USING (product_id) WHERE l.sales_order_id = %s "
        "ORDER BY l.sales_order_line_id",
        (sales_order_id,),
    )
    return so


# ------------------------------------------------------------ production orders
def list_production_orders(cur, status, limit, offset):
    sql = (
        "SELECT po.production_order_id, po.production_number, po.status::text AS status, "
        "po.product_id, p.sku, p.product_name, po.warehouse_id, w.warehouse_code, "
        "po.sales_order_id, so.so_number AS sales_order_number, "
        "po.planned_quantity, po.produced_quantity, po.planned_start, po.planned_end "
        "FROM erp.production_order po JOIN erp.product p USING (product_id) "
        "JOIN erp.warehouse w USING (warehouse_id) "
        "LEFT JOIN erp.sales_order so USING (sales_order_id) WHERE 1=1"
    )
    params: list = []
    if status:
        sql += " AND po.status = %s::erp.order_status"
        params.append(status)
    sql += " ORDER BY po.production_order_id LIMIT %s OFFSET %s"
    params.extend([limit, offset])
    return _all(cur, sql, params)


def get_production_order(cur, production_order_id: int):
    po = _one(
        cur,
        "SELECT po.*, p.sku, p.product_name, w.warehouse_code, so.so_number AS sales_order_number "
        "FROM erp.production_order po JOIN erp.product p USING (product_id) "
        "JOIN erp.warehouse w USING (warehouse_id) "
        "LEFT JOIN erp.sales_order so USING (sales_order_id) "
        "WHERE po.production_order_id = %s",
        (production_order_id,),
    )
    if po is None:
        return None
    po["status"] = str(po["status"])
    po["material_issues"] = _all(
        cur,
        "SELECT mi.*, p.sku, p.product_name FROM erp.production_material_issue mi "
        "JOIN erp.product p USING (product_id) WHERE mi.production_order_id = %s ORDER BY mi.issue_id",
        (production_order_id,),
    )
    po["outputs"] = _all(
        cur,
        "SELECT o.*, p.sku, p.product_name FROM erp.production_output o "
        "JOIN erp.product p USING (product_id) WHERE o.production_order_id = %s ORDER BY o.output_id",
        (production_order_id,),
    )
    po["bom_requirements"] = bom_requirements(cur, po["product_id"], po["planned_quantity"])
    return po


# ------------------------------------------------------- movements & audit log
def list_movements(cur, warehouse_id, product_id, movement_type, limit, offset):
    sql = (
        "SELECT m.movement_id, m.warehouse_id, w.warehouse_code, m.product_id, p.sku, "
        "p.product_name, m.movement_type::text AS movement_type, m.quantity, "
        "m.reference_table, m.reference_id, m.movement_time, m.notes "
        "FROM erp.inventory_movement m JOIN erp.warehouse w USING (warehouse_id) "
        "JOIN erp.product p USING (product_id) WHERE 1=1"
    )
    params: list = []
    if warehouse_id is not None:
        sql += " AND m.warehouse_id = %s"
        params.append(warehouse_id)
    if product_id is not None:
        sql += " AND m.product_id = %s"
        params.append(product_id)
    if movement_type:
        sql += " AND m.movement_type = %s::erp.movement_type"
        params.append(movement_type)
    sql += " ORDER BY m.movement_time DESC, m.movement_id DESC LIMIT %s OFFSET %s"
    params.extend([limit, offset])
    return _all(cur, sql, params)


def list_audit(cur, table_name, limit, offset):
    sql = "SELECT audit_id, table_name, operation, row_identifier, changed_at, changed_by, old_data, new_data FROM erp.audit_log WHERE 1=1"
    params: list = []
    if table_name:
        sql += " AND table_name = %s"
        params.append(table_name)
    sql += " ORDER BY changed_at DESC, audit_id DESC LIMIT %s OFFSET %s"
    params.extend([limit, offset])
    return _all(cur, sql, params)
