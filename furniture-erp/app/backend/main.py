"""FURNI-BASE ERP simulation API.

Thin API layer over the PostgreSQL procedures/functions in ../../database.
Business rules (stock checks, BOM explosion, locking, rollback) stay in the
database; this module only validates input, opens transactions, calls the
procedures, and reports before/after stock plus a categorized error.

Run:  uvicorn main:app --reload --port 8000
Env:  DATABASE_URL=postgresql://user:password@host:5432/furniture_erp
"""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

import psycopg2
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from db import connect

app = FastAPI(title="FURNI-BASE ERP API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _clean_message(raw: str) -> str:
    """Keep only the first error line; drop CONTEXT/QUERY noise."""
    text = (raw or "").strip()
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("ERROR:"):
            return line[len("ERROR:"):].strip()
        if line and not line.startswith(("CONTEXT:", "QUERY:", "LINE ")):
            return line
    return text.splitlines()[0] if text else "Database error"


def categorize(exc: Exception) -> tuple[str, int, str]:
    """Return (error_category, http_status, message) for a database error."""
    msg = _clean_message(str(getattr(exc, "pgerror", None) or exc))
    pgcode = getattr(getattr(exc, "diag", None), "sqlstate", None) or getattr(exc, "pgcode", None)
    low = msg.lower()
    if pgcode == "40001" or "serialization" in low or "could not serialize" in low:
        return "serialization_failure", 409, msg
    if pgcode == "23514" or "insufficient" in low:
        return "insufficient_stock", 409, msg
    if pgcode in ("23503", "23505") or "does not exist" in low or "invalid" in low \
            or "exceeds" in low or "closed" in low or "must be positive" in low \
            or "cancelled" in low:
        return "validation_error", 400, msg
    return "database_error", 500, msg or exc.__class__.__name__


def action_error(exc: Exception) -> JSONResponse:
    category, status, message = categorize(exc)
    return JSONResponse(
        status_code=status,
        content={
            "success": False,
            "message": message,
            "error_category": category,
            "rolled_back": True,
        },
    )


class StateConflict(Exception):
    """The row's current state forbids the action (already delivered,
    materials already issued). The PostgreSQL procedures remain the
    authority for stock/BOM/locking checks; this only guards states
    that ship_sales_order / issue_materials_for_production do not check,
    so a repeat call can never report a false success or deduct twice.
    """


def state_conflict_response(exc: StateConflict) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "success": False,
            "message": str(exc),
            "error_category": "validation_error",
            "rolled_back": True,
        },
    )


def fetch_all(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def fetch_one(sql: str, params: tuple = ()) -> Optional[dict[str, Any]]:
    rows = fetch_all(sql, params)
    return rows[0] if rows else None


def stock_snapshots(cur, warehouse_id: int, product_ids: list[int]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for pid in product_ids:
        cur.execute(
            "SELECT COALESCE(get_available_stock(%s,%s),0) AS available,"
            "       COALESCE((SELECT quantity_on_hand FROM inventory"
            "                  WHERE warehouse_id=%s AND product_id=%s),0) AS on_hand",
            (warehouse_id, pid, warehouse_id, pid),
        )
        r = cur.fetchone()
        out[str(pid)] = {
            "available": float(r["available"]),
            "on_hand": float(r["on_hand"]),
        }
    return out


def run_procedure(work) -> dict[str, Any]:
    """Run work(cur) inside one transaction; commit on success, rollback on error.

    work returns a dict merged into the success envelope.
    """
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("BEGIN")
            result = work(cur)
            conn.commit()
        return {"success": True, "rolled_back": False, **result}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# Health / dashboard
# --------------------------------------------------------------------------- #

@app.get("/health")
def health():
    try:
        row = fetch_one("SELECT 1 AS ok")
        return {"status": "ok" if row else "error", "database": "connected" if row else "disconnected"}
    except Exception:  # pragma: no cover - connectivity probe
        # Never leak connection details (host/user/DSN) to the browser.
        return JSONResponse(status_code=503, content={
            "status": "error", "database": "disconnected",
            "message": "Database unavailable. Check DATABASE_URL and that PostgreSQL is running.",
        })


@app.get("/api/dashboard")
def dashboard():
    summary = fetch_one("""
        SELECT
          (SELECT count(*) FROM product WHERE active) AS products_count,
          (SELECT count(*) FROM inventory) AS inventory_rows,
          (SELECT count(*) FROM inventory WHERE quantity_on_hand <= reorder_level) AS low_stock_count,
          (SELECT count(*) FROM sales_order WHERE status NOT IN ('DELIVERED','CANCELLED')) AS open_sales_orders,
          (SELECT count(*) FROM purchase_order WHERE status NOT IN ('RECEIVED','CANCELLED')) AS open_purchase_orders,
          (SELECT count(*) FROM production_order WHERE status NOT IN ('COMPLETED','CANCELLED')) AS open_production_orders,
          (SELECT count(*) FROM inventory_movement) AS movements_count,
          (SELECT count(*) FROM audit_log) AS audit_count
    """) or {}
    summary = {k: int(v) for k, v in summary.items()}
    return {
        **summary,
        "recent_movements": fetch_all(MOVEMENTS_RECENT_SQL, (10,)),
        "recent_audit": fetch_all(AUDIT_RECENT_SQL, (10,)),
    }


# --------------------------------------------------------------------------- #
# Reads
# --------------------------------------------------------------------------- #

PRODUCT_SQL = """
    SELECT p.product_id, p.sku, p.product_name, p.product_type,
           p.unit_of_measure, p.standard_cost, p.selling_price,
           c.category_name
    FROM product p LEFT JOIN category c USING (category_id)
    WHERE p.active ORDER BY p.product_type, p.product_name
"""

INVENTORY_SQL = """
    SELECT i.warehouse_id, w.warehouse_code, w.warehouse_name,
           i.product_id, p.sku, p.product_name, p.product_type,
           i.quantity_on_hand, i.quantity_reserved,
           get_available_stock(i.warehouse_id, i.product_id) AS available_quantity,
           i.reorder_level, i.updated_at
    FROM inventory i
    JOIN warehouse w USING (warehouse_id)
    JOIN product p USING (product_id)
    WHERE (%s IS NULL OR i.warehouse_id = %s)
      AND (%s IS NULL OR p.product_type = %s::product_type)
    ORDER BY w.warehouse_code, p.product_name
"""

PURCHASE_ORDERS_SQL = """
    SELECT po.purchase_order_id, po.po_number, po.status, po.order_date, po.expected_date,
           po.supplier_id, s.supplier_name, po.warehouse_id, w.warehouse_code
    FROM purchase_order po
    JOIN supplier s USING (supplier_id)
    JOIN warehouse w USING (warehouse_id)
    ORDER BY po.purchase_order_id DESC
"""

PURCHASE_LINES_SQL = """
    SELECT l.purchase_order_line_id, l.purchase_order_id, l.product_id,
           p.sku, p.product_name, l.ordered_quantity, l.received_quantity,
           (l.ordered_quantity - l.received_quantity) AS remaining_quantity,
           l.unit_price
    FROM purchase_order_line l JOIN product p USING (product_id)
    WHERE l.purchase_order_id = %s ORDER BY l.purchase_order_line_id
"""

SALES_ORDERS_SQL = """
    SELECT so.sales_order_id, so.so_number, so.status, so.order_date,
           so.customer_id, c.customer_name, so.warehouse_id, w.warehouse_code,
           calculate_sales_order_total(so.sales_order_id) AS total
    FROM sales_order so
    JOIN customer c USING (customer_id)
    JOIN warehouse w USING (warehouse_id)
    ORDER BY so.sales_order_id DESC
"""

SALES_LINES_SQL = """
    SELECT l.sales_order_line_id, l.sales_order_id, l.product_id,
           p.sku, p.product_name, l.quantity, l.unit_price,
           (l.quantity * l.unit_price) AS line_total
    FROM sales_order_line l JOIN product p USING (product_id)
    WHERE l.sales_order_id = %s ORDER BY l.sales_order_line_id
"""

PRODUCTION_ORDERS_SQL = """
    SELECT po.production_order_id, po.production_number, po.status,
           po.planned_quantity, po.produced_quantity,
           (po.planned_quantity - po.produced_quantity) AS remaining_quantity,
           po.product_id, p.sku, p.product_name,
           po.warehouse_id, w.warehouse_code, po.sales_order_id
    FROM production_order po
    JOIN product p USING (product_id)
    JOIN warehouse w USING (warehouse_id)
    ORDER BY po.production_order_id DESC
"""

MOVEMENTS_SQL = """
    SELECT im.movement_id, im.movement_time, im.warehouse_id, w.warehouse_code,
           im.product_id, p.sku, p.product_name, im.movement_type, im.quantity,
           im.reference_table, im.reference_id, im.notes
    FROM inventory_movement im
    JOIN warehouse w USING (warehouse_id)
    JOIN product p USING (product_id)
    WHERE (%s IS NULL OR im.movement_type::text = %s)
    ORDER BY im.movement_time DESC, im.movement_id DESC LIMIT %s
"""
MOVEMENTS_RECENT_SQL = """
    SELECT im.movement_id, im.movement_time, im.warehouse_id, w.warehouse_code,
           im.product_id, p.sku, p.product_name, im.movement_type, im.quantity,
           im.reference_table, im.reference_id, im.notes
    FROM inventory_movement im
    JOIN warehouse w USING (warehouse_id)
    JOIN product p USING (product_id)
    ORDER BY im.movement_time DESC, im.movement_id DESC LIMIT %s
"""

AUDIT_SQL = """
    SELECT audit_id, table_name, operation, row_identifier, changed_at, changed_by
    FROM audit_log
    WHERE (%s IS NULL OR table_name = %s)
    ORDER BY changed_at DESC, audit_id DESC LIMIT %s
"""

AUDIT_RECENT_SQL = """
    SELECT audit_id, table_name, operation, row_identifier, changed_at, changed_by
    FROM audit_log
    ORDER BY changed_at DESC, audit_id DESC LIMIT %s
"""


def _with_lines(orders: list[dict], lines_sql: str, key: str) -> list[dict]:
    for order in orders:
        order["lines"] = fetch_all(lines_sql, (order[key],))
    return orders


@app.get("/api/products")
def list_products():
    return fetch_all(PRODUCT_SQL)


@app.get("/api/products/{product_id}/bom-requirements")
def bom_requirements(product_id: int, quantity: float = Query(1, gt=0)):
    return fetch_all(
        "SELECT material_id, material_sku, material_name, required_quantity"
        " FROM get_bom_requirements(%s, %s) ORDER BY material_id",
        (product_id, quantity),
    )


@app.get("/api/inventory")
def list_inventory(warehouse_id: Optional[int] = None, product_type: Optional[str] = None):
    return fetch_all(INVENTORY_SQL, (warehouse_id, warehouse_id, product_type, product_type))


@app.get("/api/warehouses")
def list_warehouses():
    return fetch_all("SELECT * FROM warehouse WHERE active ORDER BY warehouse_code")


@app.get("/api/customers")
def list_customers():
    return fetch_all("SELECT customer_id, customer_code, customer_name FROM customer ORDER BY customer_id")


@app.get("/api/suppliers")
def list_suppliers():
    return fetch_all("SELECT supplier_id, supplier_code, supplier_name FROM supplier WHERE active ORDER BY supplier_id")


@app.get("/api/purchase-orders")
def list_purchase_orders():
    return _with_lines(fetch_all(PURCHASE_ORDERS_SQL), PURCHASE_LINES_SQL, "purchase_order_id")


@app.get("/api/purchase-orders/{purchase_order_id}")
def get_purchase_order(purchase_order_id: int):
    order = fetch_one(PURCHASE_ORDERS_SQL.replace("ORDER BY po.purchase_order_id DESC", "")
                      + " WHERE po.purchase_order_id = %s", (purchase_order_id,))
    if not order:
        return JSONResponse(status_code=404, content={"success": False, "message": "Purchase order not found", "error_category": "not_found", "rolled_back": False})
    order["lines"] = fetch_all(PURCHASE_LINES_SQL, (purchase_order_id,))
    return order


@app.get("/api/sales-orders")
def list_sales_orders():
    return _with_lines(fetch_all(SALES_ORDERS_SQL), SALES_LINES_SQL, "sales_order_id")


@app.get("/api/production-orders")
def list_production_orders():
    return fetch_all(PRODUCTION_ORDERS_SQL)


@app.get("/api/inventory-movements")
def list_movements(limit: int = Query(100, ge=1, le=500), movement_type: Optional[str] = None):
    return fetch_all(MOVEMENTS_SQL, (movement_type, movement_type, limit))


@app.get("/api/audit-log")
def list_audit(limit: int = Query(100, ge=1, le=500), table_name: Optional[str] = None):
    return fetch_all(AUDIT_SQL, (table_name, table_name, limit))





# --------------------------------------------------------------------------- #
# Request models
# --------------------------------------------------------------------------- #

class ShipRequest(BaseModel):
    sales_order_id: int


class ReceiveItem(BaseModel):
    purchase_order_line_id: int
    quantity: float = Field(gt=0)


class ReceiveRequest(BaseModel):
    purchase_order_id: int
    received_by: str = "warehouse-user"
    items: list[ReceiveItem]


class IssueRequest(BaseModel):
    production_order_id: int


class CompleteRequest(BaseModel):
    production_order_id: int
    quantity: float = Field(gt=0)


class SalesLineIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)


class CreateSalesOrderRequest(BaseModel):
    customer_id: int
    warehouse_id: int
    lines: list[SalesLineIn]


class InsufficientStockRequest(BaseModel):
    product_id: int
    warehouse_id: int
    quantity: float = Field(gt=0)
    customer_id: Optional[int] = None


class ConcurrencyRequest(BaseModel):
    product_id: int
    warehouse_id: int
    order_a_quantity: float = Field(gt=0)
    order_b_quantity: float = Field(gt=0)
    customer_a_id: Optional[int] = None
    customer_b_id: Optional[int] = None


# --------------------------------------------------------------------------- #
# Actions (PostgreSQL procedures are the source of truth)
# --------------------------------------------------------------------------- #

def _sales_order_context(cur, sales_order_id: int):
    cur.execute(
        "SELECT warehouse_id, status FROM sales_order WHERE sales_order_id=%s", (sales_order_id,)
    )
    row = cur.fetchone()
    if not row:
        raise ValueError(f"Sales order {sales_order_id} does not exist")
    cur.execute(
        "SELECT product_id FROM sales_order_line WHERE sales_order_id=%s", (sales_order_id,)
    )
    product_ids = [r["product_id"] for r in cur.fetchall()]
    return row["warehouse_id"], product_ids, str(row["status"])


def _ship_in_transaction(cur, sales_order_id: int) -> dict[str, Any]:
    warehouse_id, product_ids, status = _sales_order_context(cur, sales_order_id)
    # ship_sales_order does not re-check DELIVERED; refuse a repeat shipment
    # here so stock can never be deducted twice for the same order.
    if status == "DELIVERED":
        raise StateConflict(f"Sales order {sales_order_id} is already delivered; nothing was shipped again.")
    if status == "CANCELLED":
        raise StateConflict(f"Sales order {sales_order_id} is cancelled; nothing was shipped.")
    before = stock_snapshots(cur, warehouse_id, product_ids)
    cur.execute("CALL ship_sales_order(%s)", (sales_order_id,))
    cur.execute("SELECT status FROM sales_order WHERE sales_order_id=%s", (sales_order_id,))
    status = cur.fetchone()["status"]
    cur.execute(
        "SELECT delivery_id, delivery_number FROM delivery"
        " WHERE sales_order_id=%s ORDER BY delivery_id DESC LIMIT 1", (sales_order_id,)
    )
    delivery = cur.fetchone() or {}
    after = stock_snapshots(cur, warehouse_id, product_ids)
    return {
        "message": f"Sales order {sales_order_id} shipped and marked {status}.",
        "sales_order_id": sales_order_id,
        "status": status,
        "delivery_id": delivery.get("delivery_id"),
        "delivery_number": delivery.get("delivery_number"),
        "before": before,
        "after": after,
    }


@app.post("/api/actions/ship-sales-order")
def ship_sales_order(req: ShipRequest):
    try:
        return run_procedure(lambda cur: _ship_in_transaction(cur, req.sales_order_id))
    except StateConflict as exc:
        return state_conflict_response(exc)
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"success": False, "message": str(exc), "error_category": "not_found", "rolled_back": True})
    except Exception as exc:
        return action_error(exc)


@app.post("/api/actions/receive-purchase-order")
def receive_purchase_order(req: ReceiveRequest):
    if not req.items:
        return JSONResponse(status_code=400, content={"success": False, "message": "At least one receipt line is required.", "error_category": "validation_error", "rolled_back": True})

    def work(cur):
        cur.execute("SELECT warehouse_id, status FROM purchase_order WHERE purchase_order_id=%s", (req.purchase_order_id,))
        po = cur.fetchone()
        if not po:
            raise ValueError(f"Purchase order {req.purchase_order_id} does not exist")
        product_ids = [it.purchase_order_line_id for it in req.items]
        cur.execute(
            "SELECT product_id FROM purchase_order_line WHERE purchase_order_line_id = ANY(%s)",
            (product_ids,),
        )
        actual_ids = [r["product_id"] for r in cur.fetchall()]
        before = stock_snapshots(cur, po["warehouse_id"], actual_ids)
        items_json = json.dumps([it.model_dump() for it in req.items])
        cur.execute("CALL receive_purchase_order(%s, %s, %s::jsonb)",
                    (req.purchase_order_id, req.received_by, items_json))
        cur.execute("SELECT status FROM purchase_order WHERE purchase_order_id=%s", (req.purchase_order_id,))
        status = cur.fetchone()["status"]
        after = stock_snapshots(cur, po["warehouse_id"], actual_ids)
        return {
            "message": f"Purchase order {req.purchase_order_id} received; status is now {status}.",
            "purchase_order_id": req.purchase_order_id,
            "status": status,
            "before": before,
            "after": after,
        }

    try:
        return run_procedure(work)
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"success": False, "message": str(exc), "error_category": "not_found", "rolled_back": True})
    except Exception as exc:
        return action_error(exc)


@app.post("/api/actions/issue-production-materials")
def issue_materials(req: IssueRequest):
    def work(cur):
        cur.execute(
            "SELECT warehouse_id, product_id, planned_quantity FROM production_order WHERE production_order_id=%s",
            (req.production_order_id,),
        )
        po = cur.fetchone()
        if not po:
            raise ValueError(f"Production order {req.production_order_id} does not exist")
        # issue_materials_for_production does not check for a previous issue;
        # refuse a second issue here so materials can never be deducted twice.
        cur.execute(
            "SELECT 1 FROM production_material_issue WHERE production_order_id=%s LIMIT 1",
            (req.production_order_id,),
        )
        if cur.fetchone():
            raise StateConflict(
                f"Materials were already issued for production order {req.production_order_id}; nothing was deducted again."
            )
        cur.execute("SELECT material_id FROM get_bom_requirements(%s,%s)",
                    (po["product_id"], po["planned_quantity"]))
        material_ids = [r["material_id"] for r in cur.fetchall()]
        before = stock_snapshots(cur, po["warehouse_id"], material_ids)
        cur.execute("CALL issue_materials_for_production(%s)", (req.production_order_id,))
        cur.execute("SELECT status FROM production_order WHERE production_order_id=%s", (req.production_order_id,))
        status = cur.fetchone()["status"]
        after = stock_snapshots(cur, po["warehouse_id"], material_ids)
        return {
            "message": f"Materials issued for production order {req.production_order_id}; status is now {status}.",
            "production_order_id": req.production_order_id,
            "status": status,
            "before": before,
            "after": after,
        }

    try:
        return run_procedure(work)
    except StateConflict as exc:
        return state_conflict_response(exc)
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"success": False, "message": str(exc), "error_category": "not_found", "rolled_back": True})
    except Exception as exc:
        return action_error(exc)


@app.post("/api/actions/complete-production")
def complete_production(req: CompleteRequest):
    def work(cur):
        cur.execute(
            "SELECT warehouse_id, product_id FROM production_order WHERE production_order_id=%s",
            (req.production_order_id,),
        )
        po = cur.fetchone()
        if not po:
            raise ValueError(f"Production order {req.production_order_id} does not exist")
        before = stock_snapshots(cur, po["warehouse_id"], [po["product_id"]])
        cur.execute("CALL complete_production(%s,%s)", (req.production_order_id, req.quantity))
        cur.execute(
            "SELECT status, produced_quantity, planned_quantity FROM production_order WHERE production_order_id=%s",
            (req.production_order_id,),
        )
        row = cur.fetchone()
        after = stock_snapshots(cur, po["warehouse_id"], [po["product_id"]])
        return {
            "message": f"Production order {req.production_order_id} completed {req.quantity} unit(s); status is now {row['status']}.",
            "production_order_id": req.production_order_id,
            "status": row["status"],
            "produced_quantity": float(row["produced_quantity"]),
            "planned_quantity": float(row["planned_quantity"]),
            "before": before,
            "after": after,
        }

    try:
        return run_procedure(work)
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"success": False, "message": str(exc), "error_category": "not_found", "rolled_back": True})
    except Exception as exc:
        return action_error(exc)


def _insert_sales_order(cur, customer_id: int, warehouse_id: int,
                        lines: list[SalesLineIn]) -> tuple[int, str]:
    """Insert a demo sales order and its lines on the caller's cursor.

    The caller owns the transaction: it must commit only when the whole
    unit of work (e.g. order creation + shipment) has succeeded, and roll
    back on any exception so a failed scenario leaves no order behind.
    Returns (sales_order_id, so_number).
    """
    so_number = "SO-DEMO-" + uuid.uuid4().hex[:12].upper()
    cur.execute(
        "INSERT INTO sales_order(so_number, customer_id, warehouse_id, status)"
        " VALUES (%s, %s, %s, 'DRAFT')"
        " RETURNING sales_order_id",
        (so_number, customer_id, warehouse_id),
    )
    so_id = cur.fetchone()["sales_order_id"]
    for line in lines:
        cur.execute("SELECT COALESCE(selling_price, standard_cost, 0) AS price FROM product WHERE product_id=%s", (line.product_id,))
        price_row = cur.fetchone()
        if not price_row:
            raise ValueError(f"Product {line.product_id} does not exist")
        cur.execute(
            "INSERT INTO sales_order_line(sales_order_id, product_id, quantity, unit_price) VALUES (%s,%s,%s,%s)",
            (so_id, line.product_id, line.quantity, price_row["price"]),
        )
    return so_id, so_number


def create_sales_order_record(customer_id: int, warehouse_id: int, lines: list[SalesLineIn]) -> int:
    """Create a standalone sales order in its own committed transaction."""
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("BEGIN")
            so_id, _so_number = _insert_sales_order(cur, customer_id, warehouse_id, lines)
            conn.commit()
        return so_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.post("/api/sales-orders")
def create_sales_order(req: CreateSalesOrderRequest):
    if not req.lines:
        return JSONResponse(status_code=400, content={"success": False, "message": "At least one sales line is required.", "error_category": "validation_error", "rolled_back": True})
    try:
        so_id = create_sales_order_record(req.customer_id, req.warehouse_id, req.lines)
        return {"success": True, "message": f"Sales order {so_id} created.", "rolled_back": False, "sales_order_id": so_id}
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"success": False, "message": str(exc), "error_category": "validation_error", "rolled_back": True})
    except Exception as exc:
        return action_error(exc)


@app.post("/api/scenarios/insufficient-stock")
def insufficient_stock_scenario(req: InsufficientStockRequest):
    """Create an oversized order and attempt shipment in ONE transaction.

    The temporary order, its line, the delivery and the stock deduction all
    live in the same transaction: committed together only if shipment
    succeeds, otherwise rolled back together — a failed scenario leaves no
    SO-DEMO-* order, no delivery, no movement and unchanged stock.
    """
    customer_id = req.customer_id or _first_customer_id()
    conn = connect()
    before = None
    so_id = None
    so_number = None
    try:
        with conn.cursor() as cur:
            cur.execute("BEGIN")
            before = stock_snapshots(cur, req.warehouse_id, [req.product_id])
            so_id, so_number = _insert_sales_order(
                cur, customer_id, req.warehouse_id,
                [SalesLineIn(product_id=req.product_id, quantity=req.quantity)],
            )
            result = _ship_in_transaction(cur, so_id)
            conn.commit()
            return {
                "success": True,
                "message": "Unexpectedly shipped: stock was sufficient for the requested quantity.",
                "rolled_back": False,
                "sales_order_id": so_id,
                "so_number": so_number,
                "delivery_id": result["delivery_id"],
                "delivery_number": result["delivery_number"],
                "before": result["before"], "after": result["after"],
            }
    except Exception as exc:
        conn.rollback()
        category, status, message = categorize(exc)
        if so_id is not None and category == "database_error":
            # Shipment-phase failures of this scenario are stock failures.
            category, status = "insufficient_stock", 409
        after = _stock_after(req.warehouse_id, [req.product_id])
        prefix = (
            "Shipment failed as expected and was rolled back; the temporary "
            "order was not persisted. "
            if so_id is not None else ""
        )
        return JSONResponse(status_code=status, content={
            "success": False,
            "message": f"{prefix}{message}",
            "error_category": category,
            "rolled_back": True,
            "sales_order_id": None,
            "attempted_so_number": so_number,
            "quantity": req.quantity,
            "before": before,
            "after": after,
        })
    finally:
        conn.close()


def _first_customer_id() -> int:
    row = fetch_one("SELECT customer_id FROM customer ORDER BY customer_id LIMIT 1")
    if not row:
        raise ValueError("No customers exist")
    return int(row["customer_id"])


def _stock_after(warehouse_id: int, product_ids: list[int]) -> dict[str, dict[str, Any]]:
    conn = connect()
    try:
        with conn.cursor() as cur:
            return stock_snapshots(cur, warehouse_id, product_ids)
    finally:
        conn.close()


def _attempt_competing_ship(label: str, customer_id: int, warehouse_id: int,
                            product_id: int, quantity: float) -> dict[str, Any]:
    """One competing order in ONE transaction on its own connection.

    The temporary order is inserted and shipped in the same transaction, so
    a loser (insufficient stock once the winner's row locks release) rolls
    back its order too and leaves no persisted SO-DEMO-* row; a winner
    commits order + delivery + deduction together. Stock correctness stays
    with ship_sales_order's FOR UPDATE locks and availability check.
    """
    conn = connect()
    before = None
    so_id = None
    so_number = None
    try:
        with conn.cursor() as cur:
            cur.execute("BEGIN")
            before = stock_snapshots(cur, warehouse_id, [product_id])
            so_id, so_number = _insert_sales_order(
                cur, customer_id, warehouse_id,
                [SalesLineIn(product_id=product_id, quantity=quantity)],
            )
            result = _ship_in_transaction(cur, so_id)
            conn.commit()
            return {"label": label, "success": True, "rolled_back": False,
                    "message": f"{label} shipped successfully.",
                    "sales_order_id": so_id, "so_number": so_number,
                    "delivery_id": result["delivery_id"],
                    "delivery_number": result["delivery_number"],
                    "quantity": quantity,
                    "before": result["before"], "after": result["after"]}
    except Exception as exc:
        conn.rollback()
        category, _, message = categorize(exc)
        after = _stock_after(warehouse_id, [product_id])
        return {"label": label, "success": False, "rolled_back": True,
                "message": message, "error_category": category,
                "sales_order_id": None, "attempted_so_number": so_number,
                "quantity": quantity, "before": before, "after": after}
    finally:
        conn.close()


@app.post("/api/scenarios/concurrency")
def concurrency_scenario(req: ConcurrencyRequest):
    customer_a = req.customer_a_id or _first_customer_id()
    customer_b = req.customer_b_id or _first_customer_id()

    def job_a():
        return _attempt_competing_ship("Order A", customer_a, req.warehouse_id, req.product_id, req.order_a_quantity)

    def job_b():
        return _attempt_competing_ship("Order B", customer_b, req.warehouse_id, req.product_id, req.order_b_quantity)

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(job_a)
        fut_b = pool.submit(job_b)
        result_a = fut_a.result()
        result_b = fut_b.result()

    final = _stock_after(req.warehouse_id, [req.product_id])
    successes = sum(1 for r in (result_a, result_b) if r["success"])
    return {
        "success": successes > 0,
        "message": f"Concurrency run complete: {successes} of 2 orders shipped. Final available stock: {final[str(req.product_id)]['available']}.",
        "rolled_back": successes < 2,
        "results": [result_a, result_b],
        "final_available_quantity": final[str(req.product_id)]["available"],
        "product_id": req.product_id,
        "warehouse_id": req.warehouse_id,
    }


@app.get("/")
def root():
    return {"service": "FURNI-BASE ERP API", "health": "/health", "docs": "/docs"}
