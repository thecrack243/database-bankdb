"""Transactional actions.

Each action runs in ONE explicit PostgreSQL transaction on its own pooled
connection: snapshot before -> lock the order row (FOR UPDATE) and validate
state -> CALL the existing erp procedure -> snapshot after -> COMMIT.
Any exception rolls the whole transaction back and is returned as a
categorised ApiError; no partial change is ever committed.

The procedures themselves also lock inventory rows in a stable order and
raise on insufficient stock (database/03_procedures.sql). This module does
not re-implement that logic; the pre-checks below only reject requests that
the procedures would otherwise mishandle (for example shipping an already
delivered order, or issuing materials twice for one production order).
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import psycopg2

from .db import get_connection
from .envelope import (
    CATEGORY_INVALID,
    CATEGORY_NOT_FOUND,
    ApiError,
    api_error_from_db,
    to_jsonable,
)


def _snapshot_inventory(cur, pairs):
    """pairs: list of (warehouse_id, product_id). Always one row per pair,
    with quantity 0 when no inventory row exists yet."""
    rows = []
    for warehouse_id, product_id in pairs:
        cur.execute(
            "SELECT w.warehouse_id, w.warehouse_code, p.product_id, p.sku, p.product_name, "
            "COALESCE(i.quantity_on_hand,0) AS quantity_on_hand, "
            "COALESCE(i.quantity_reserved,0) AS quantity_reserved, "
            "COALESCE(erp.get_available_stock(%s,%s),0) AS quantity_available, "
            "COALESCE(i.reorder_level,0) AS reorder_level "
            "FROM erp.warehouse w CROSS JOIN erp.product p "
            "LEFT JOIN erp.inventory i ON i.warehouse_id = w.warehouse_id AND i.product_id = p.product_id "
            "WHERE w.warehouse_id = %s AND p.product_id = %s",
            (warehouse_id, product_id, warehouse_id, product_id),
        )
        row = cur.fetchone()
        if row:
            rows.append(dict(row))
    return rows


def _fetch_one(cur, sql, params):
    cur.execute(sql, params)
    row = cur.fetchone()
    return dict(row) if row else None


def _attach_after_on_error(err: ApiError, before, pairs, cur, after_sql=None, after_params=()):
    """After a rollback, re-read the affected rows in a fresh transaction
    so the error response can show truthful before/after values."""
    try:
        after = {}
        if pairs:
            after["inventory"] = _snapshot_inventory(cur, pairs)
        if after_sql:
            after_row = _fetch_one(cur, after_sql, after_params)
            if after_row:
                after["order"] = after_row
        err.data = {"before": before, "after": after if after else None}
    except Exception:
        err.data = {"before": before, "after": None}
    err.rolled_back = True
    return err


# --------------------------------------------------------------------- ship
def ship_sales_order_tx(sales_order_id: int) -> dict:
    with get_connection() as conn:
        cur = conn.cursor()
        before = None
        pairs: list = []
        try:
            so = _fetch_one(
                cur,
                "SELECT * FROM erp.sales_order WHERE sales_order_id = %s FOR UPDATE",
                (sales_order_id,),
            )
            if so is None:
                raise ApiError(CATEGORY_NOT_FOUND, f"Sales order {sales_order_id} does not exist.", 404)
            before = {"sales_order": so}
            if so["status"] == "DELIVERED":
                raise ApiError(CATEGORY_INVALID, f"Sales order {sales_order_id} is already delivered.", 409)
            if so["status"] == "CANCELLED":
                raise ApiError(CATEGORY_INVALID, f"Sales order {sales_order_id} is cancelled.", 409)
            cur.execute(
                "SELECT * FROM erp.sales_order_line WHERE sales_order_id = %s ORDER BY product_id",
                (sales_order_id,),
            )
            lines = [dict(r) for r in cur.fetchall()]
            if not lines:
                raise ApiError(CATEGORY_INVALID, f"Sales order {sales_order_id} has no lines to ship.", 409)
            before["lines"] = lines
            pairs = [(so["warehouse_id"], ln["product_id"]) for ln in lines]
            before["inventory"] = _snapshot_inventory(cur, pairs)

            cur.execute("CALL erp.ship_sales_order(%s)", (sales_order_id,))

            after_so = _fetch_one(
                cur, "SELECT * FROM erp.sales_order WHERE sales_order_id = %s", (sales_order_id,)
            )
            delivery = _fetch_one(
                cur,
                "SELECT * FROM erp.delivery WHERE sales_order_id = %s "
                "ORDER BY delivery_id DESC LIMIT 1",
                (sales_order_id,),
            )
            after = {
                "sales_order": after_so,
                "delivery": delivery,
                "inventory": _snapshot_inventory(cur, pairs),
            }
            conn.commit()
            return {
                "affected_ids": {
                    "sales_order_id": sales_order_id,
                    "delivery_id": delivery["delivery_id"] if delivery else None,
                },
                "before": before,
                "after": after,
                "rolled_back": False,
            }
        except ApiError as err:
            conn.rollback()
            raise _attach_after_on_error(
                err, before, pairs, cur,
                "SELECT * FROM erp.sales_order WHERE sales_order_id = %s", (sales_order_id,),
            ) from None
        except psycopg2.Error as exc:
            conn.rollback()
            err = api_error_from_db(exc)
            raise _attach_after_on_error(
                err, before, pairs, cur,
                "SELECT * FROM erp.sales_order WHERE sales_order_id = %s", (sales_order_id,),
            ) from None
        finally:
            cur.close()


# ------------------------------------------------------------ issue materials
def issue_materials_tx(production_order_id: int) -> dict:
    with get_connection() as conn:
        cur = conn.cursor()
        before = None
        pairs: list = []
        try:
            po = _fetch_one(
                cur,
                "SELECT * FROM erp.production_order WHERE production_order_id = %s FOR UPDATE",
                (production_order_id,),
            )
            if po is None:
                raise ApiError(
                    CATEGORY_NOT_FOUND,
                    f"Production order {production_order_id} does not exist.",
                    404,
                )
            before = {"production_order": po}
            if po["status"] in ("COMPLETED", "CANCELLED"):
                raise ApiError(
                    CATEGORY_INVALID,
                    f"Production order {production_order_id} is {str(po['status']).lower()} and cannot issue materials.",
                    409,
                )
            cur.execute(
                "SELECT 1 FROM erp.production_material_issue WHERE production_order_id = %s LIMIT 1",
                (production_order_id,),
            )
            if cur.fetchone():
                raise ApiError(
                    CATEGORY_INVALID,
                    f"Materials were already issued for production order {production_order_id}.",
                    409,
                )
            cur.execute(
                "SELECT material_id FROM erp.get_bom_requirements(%s, %s)",
                (po["product_id"], po["planned_quantity"]),
            )
            pairs = [(po["warehouse_id"], dict(r)["material_id"]) for r in cur.fetchall()]
            before["inventory"] = _snapshot_inventory(cur, pairs)

            cur.execute("CALL erp.issue_materials_for_production(%s)", (production_order_id,))

            after_po = _fetch_one(
                cur,
                "SELECT * FROM erp.production_order WHERE production_order_id = %s",
                (production_order_id,),
            )
            cur.execute(
                "SELECT * FROM erp.production_material_issue WHERE production_order_id = %s ORDER BY issue_id",
                (production_order_id,),
            )
            issues = [dict(r) for r in cur.fetchall()]
            after = {
                "production_order": after_po,
                "material_issues": issues,
                "inventory": _snapshot_inventory(cur, pairs),
            }
            conn.commit()
            return {
                "affected_ids": {
                    "production_order_id": production_order_id,
                    "issue_ids": [i["issue_id"] for i in issues],
                },
                "before": before,
                "after": after,
                "rolled_back": False,
            }
        except ApiError as err:
            conn.rollback()
            raise _attach_after_on_error(
                err, before, pairs, cur,
                "SELECT * FROM erp.production_order WHERE production_order_id = %s",
                (production_order_id,),
            ) from None
        except psycopg2.Error as exc:
            conn.rollback()
            err = api_error_from_db(exc)
            raise _attach_after_on_error(
                err, before, pairs, cur,
                "SELECT * FROM erp.production_order WHERE production_order_id = %s",
                (production_order_id,),
            ) from None
        finally:
            cur.close()


# ------------------------------------------------------------ complete production
def complete_production_tx(production_order_id: int, quantity) -> dict:
    with get_connection() as conn:
        cur = conn.cursor()
        before = None
        pairs: list = []
        try:
            po = _fetch_one(
                cur,
                "SELECT * FROM erp.production_order WHERE production_order_id = %s FOR UPDATE",
                (production_order_id,),
            )
            if po is None:
                raise ApiError(
                    CATEGORY_NOT_FOUND,
                    f"Production order {production_order_id} does not exist.",
                    404,
                )
            pairs = [(po["warehouse_id"], po["product_id"])]
            before = {
                "production_order": po,
                "inventory": _snapshot_inventory(cur, pairs),
            }

            cur.execute(
                "CALL erp.complete_production(%s, %s)", (production_order_id, quantity)
            )

            after_po = _fetch_one(
                cur,
                "SELECT * FROM erp.production_order WHERE production_order_id = %s",
                (production_order_id,),
            )
            cur.execute(
                "SELECT * FROM erp.production_output WHERE production_order_id = %s ORDER BY output_id",
                (production_order_id,),
            )
            outputs = [dict(r) for r in cur.fetchall()]
            after = {
                "production_order": after_po,
                "outputs": outputs,
                "inventory": _snapshot_inventory(cur, pairs),
            }
            conn.commit()
            return {
                "affected_ids": {
                    "production_order_id": production_order_id,
                    "output_ids": [o["output_id"] for o in outputs],
                },
                "before": before,
                "after": after,
                "rolled_back": False,
            }
        except ApiError as err:
            conn.rollback()
            raise _attach_after_on_error(
                err, before, pairs, cur,
                "SELECT * FROM erp.production_order WHERE production_order_id = %s",
                (production_order_id,),
            ) from None
        except psycopg2.Error as exc:
            conn.rollback()
            err = api_error_from_db(exc)
            raise _attach_after_on_error(
                err, before, pairs, cur,
                "SELECT * FROM erp.production_order WHERE production_order_id = %s",
                (production_order_id,),
            ) from None
        finally:
            cur.close()


# ------------------------------------------------------------ receive purchase order
def receive_purchase_order_tx(purchase_order_id: int, received_by: str, items) -> dict:
    items_json = json.dumps(
        [
            {
                "purchase_order_line_id": it.purchase_order_line_id,
                "quantity": to_jsonable(it.quantity),
            }
            for it in items
        ]
    )
    with get_connection() as conn:
        cur = conn.cursor()
        before = None
        pairs: list = []
        try:
            po = _fetch_one(
                cur,
                "SELECT * FROM erp.purchase_order WHERE purchase_order_id = %s FOR UPDATE",
                (purchase_order_id,),
            )
            if po is None:
                raise ApiError(
                    CATEGORY_NOT_FOUND,
                    f"Purchase order {purchase_order_id} does not exist.",
                    404,
                )
            if po["status"] == "CANCELLED":
                raise ApiError(
                    CATEGORY_INVALID,
                    f"Purchase order {purchase_order_id} is cancelled.",
                    409,
                )
            cur.execute(
                "SELECT l.* FROM erp.purchase_order_line l WHERE l.purchase_order_id = %s "
                "ORDER BY l.purchase_order_line_id",
                (purchase_order_id,),
            )
            lines_before = [dict(r) for r in cur.fetchall()]
            pairs = [(po["warehouse_id"], ln["product_id"]) for ln in lines_before]
            before = {
                "purchase_order": po,
                "lines": lines_before,
                "inventory": _snapshot_inventory(cur, pairs),
            }

            cur.execute(
                "CALL erp.receive_purchase_order(%s, %s, %s::jsonb)",
                (purchase_order_id, received_by, items_json),
            )

            after_po = _fetch_one(
                cur,
                "SELECT * FROM erp.purchase_order WHERE purchase_order_id = %s",
                (purchase_order_id,),
            )
            cur.execute(
                "SELECT * FROM erp.purchase_order_line WHERE purchase_order_id = %s "
                "ORDER BY purchase_order_line_id",
                (purchase_order_id,),
            )
            lines_after = [dict(r) for r in cur.fetchall()]
            receipt = _fetch_one(
                cur,
                "SELECT * FROM erp.goods_receipt WHERE purchase_order_id = %s "
                "ORDER BY goods_receipt_id DESC LIMIT 1",
                (purchase_order_id,),
            )
            after = {
                "purchase_order": after_po,
                "lines": lines_after,
                "goods_receipt": receipt,
                "inventory": _snapshot_inventory(cur, pairs),
            }
            conn.commit()
            return {
                "affected_ids": {
                    "purchase_order_id": purchase_order_id,
                    "goods_receipt_id": receipt["goods_receipt_id"] if receipt else None,
                    "purchase_order_line_ids": [ln["purchase_order_line_id"] for ln in lines_after],
                },
                "before": before,
                "after": after,
                "rolled_back": False,
            }
        except ApiError as err:
            conn.rollback()
            raise _attach_after_on_error(
                err, before, pairs, cur,
                "SELECT * FROM erp.purchase_order WHERE purchase_order_id = %s",
                (purchase_order_id,),
            ) from None
        except psycopg2.Error as exc:
            conn.rollback()
            err = api_error_from_db(exc)
            raise _attach_after_on_error(
                err, before, pairs, cur,
                "SELECT * FROM erp.purchase_order WHERE purchase_order_id = %s",
                (purchase_order_id,),
            ) from None
        finally:
            cur.close()


# ------------------------------------------------- insufficient-stock simulation
def simulate_insufficient_stock_tx(warehouse_id: int, product_id: int, quantity) -> dict:
    """Attempt erp.adjust_inventory(-quantity) and ALWAYS roll back.

    This demonstrates the database rejecting negative stock without ever
    committing a change. If the quantity exceeds available stock the
    database raises and this function raises a categorised ApiError; if the
    quantity is available the (rolled-back) attempt reports would_succeed.
    """
    pairs = [(warehouse_id, product_id)]
    with get_connection() as conn:
        cur = conn.cursor()
        before = None
        try:
            product = _fetch_one(
                cur, "SELECT product_id FROM erp.product WHERE product_id = %s", (product_id,)
            )
            if product is None:
                raise ApiError(CATEGORY_NOT_FOUND, f"Product {product_id} does not exist.", 404)
            warehouse = _fetch_one(
                cur,
                "SELECT warehouse_id FROM erp.warehouse WHERE warehouse_id = %s",
                (warehouse_id,),
            )
            if warehouse is None:
                raise ApiError(
                    CATEGORY_NOT_FOUND, f"Warehouse {warehouse_id} does not exist.", 404
                )
            before_inv = _snapshot_inventory(cur, pairs)
            before = {"inventory": before_inv}

            cur.execute(
                "SELECT erp.adjust_inventory(%s, %s, %s, %s::erp.movement_type, %s, %s, %s)",
                (
                    warehouse_id,
                    product_id,
                    -quantity,
                    "SALES_SHIPMENT",
                    "simulation",
                    None,
                    "Insufficient-stock simulation (always rolled back)",
                ),
            )
            # Stock was sufficient: still roll back - this endpoint simulates.
            conn.rollback()
            after_inv = _snapshot_inventory(cur, pairs)
            available = before_inv[0]["quantity_available"] if before_inv else 0
            return {
                "outcome": "would_succeed",
                "committed": False,
                "attempted_quantity": quantity,
                "quantity_available_before": available,
                "affected_ids": {"warehouse_id": warehouse_id, "product_id": product_id},
                "before": before,
                "after": {"inventory": after_inv},
                "rolled_back": True,
            }
        except ApiError as err:
            conn.rollback()
            raise _attach_after_on_error(err, before, pairs, cur) from None
        except psycopg2.Error as exc:
            conn.rollback()
            err = api_error_from_db(exc)
            if err.category != "insufficient_stock":
                # adjust_inventory only fails here for insufficient stock or
                # a genuine DB problem; keep the categorised message as-is.
                pass
            _attach_after_on_error(err, before, pairs, cur)
            err.data = {
                **(err.data or {}),
                "outcome": "insufficient_stock",
                "committed": False,
                "attempted_quantity": quantity,
                "quantity_available_before": (
                    before["inventory"][0]["quantity_available"]
                    if before and before.get("inventory")
                    else None
                ),
                "affected_ids": {"warehouse_id": warehouse_id, "product_id": product_id},
            }
            err.rolled_back = True
            raise err from None
        finally:
            cur.close()


# ------------------------------------------------------- concurrent simulation
def simulate_concurrent_orders(sales_order_ids: list) -> list:
    """Ship each sales order in its own transaction, in parallel threads.

    Each thread uses its OWN pooled connection and transaction, so the
    procedures' FOR UPDATE inventory locks serialise access to shared
    stock. A failing order rolls back alone; the others are unaffected
    and inventory can never go negative.
    """

    def _one(sales_order_id: int) -> dict:
        try:
            result = ship_sales_order_tx(sales_order_id)
            return {"sales_order_id": sales_order_id, "success": True, "error": None, **result}
        except ApiError as err:
            data = err.data or {}
            return {
                "sales_order_id": sales_order_id,
                "success": False,
                "error": {"category": err.category, "message": err.message},
                "message": err.message,
                "affected_ids": {"sales_order_id": sales_order_id},
                "before": data.get("before"),
                "after": data.get("after"),
                "rolled_back": True,
            }

    with ThreadPoolExecutor(max_workers=len(sales_order_ids)) as executor:
        return list(executor.map(_one, sales_order_ids))
