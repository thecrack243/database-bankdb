"""HTTP routes. Paths and payloads are documented in API_CONTRACT.md."""
from __future__ import annotations

import decimal
import logging
from typing import Optional

import psycopg2
from fastapi import APIRouter, Query

from . import queries, services
from .db import get_connection, ping_database
from .envelope import (
    CATEGORY_DB_ERROR,
    CATEGORY_INVALID,
    ApiError,
    api_error_from_db,
    ok,
)
from .schemas import (
    CompleteProductionRequest,
    ConcurrentOrdersRequest,
    InsufficientStockSimulationRequest,
    ReceivePurchaseOrderRequest,
)

log = logging.getLogger("furni-base-backend")
router = APIRouter(prefix="/api", tags=["furni-base"])


def _invalid(message: str) -> ApiError:
    return ApiError(CATEGORY_INVALID, message, 422, rolled_back=False)


def _read(fn, message: str):
    """Run a read function on one connection; roll back the read tx."""
    try:
        with get_connection() as conn:
            cur = conn.cursor()
            try:
                data = fn(cur)
            finally:
                cur.close()
            conn.rollback()
    except ApiError:
        raise
    except psycopg2.Error as exc:
        raise api_error_from_db(exc) from None
    return ok(message, data)


def _check_enum(value, allowed, field):
    if value is not None and value not in allowed:
        raise _invalid(
            f"Invalid {field} '{value}'. Allowed values: {', '.join(sorted(allowed))}."
        )
    return value


# --------------------------------------------------------------------- health
@router.get("/health")
def health():
    try:
        connected = ping_database()
    except Exception as exc:  # never leak connection details
        log.warning("health check database ping failed: %s", exc.__class__.__name__)
        raise ApiError(
            CATEGORY_DB_ERROR,
            "Database unavailable. Check DATABASE_URL and that PostgreSQL is running.",
            503,
            rolled_back=False,
        ) from None
    return ok(
        "FURNI-BASE backend is running and PostgreSQL is reachable.",
        {"status": "ok", "database_connected": connected},
    )


# ----------------------------------------------------------------- dashboard
@router.get("/dashboard/summary")
def dashboard_summary():
    return _read(queries.dashboard, "Dashboard summary from the current database state.")


# ------------------------------------------------------------------ products
@router.get("/products")
def list_products(
    product_type: Optional[str] = Query(default=None),
    active: Optional[bool] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    _check_enum(product_type, queries.PRODUCT_TYPES, "product_type")
    return _read(
        lambda cur: queries.list_products(cur, product_type, active, limit, offset),
        "Products.",
    )


@router.get("/products/{product_id}/bom-requirements")
def bom_requirements(
    product_id: int,
    quantity: decimal.Decimal = Query(default=decimal.Decimal("1"), gt=0),
):
    def run(cur):
        product = queries.get_product(cur, product_id)
        if product is None:
            raise ApiError(
                "not_found", f"Product {product_id} does not exist.", 404, rolled_back=False
            )
        requirements = queries.bom_requirements(cur, product_id, quantity)
        return {
            "product_id": product_id,
            "sku": product["sku"],
            "product_name": product["product_name"],
            "product_type": str(product["product_type"]),
            "quantity": quantity,
            "requirements": requirements,
        }

    return _read(run, "Recursive BOM requirements (erp.get_bom_requirements).")


@router.get("/products/{product_id}/bom")
def product_bom(product_id: int):
    def run(cur):
        product = queries.get_product(cur, product_id)
        if product is None:
            raise ApiError(
                "not_found", f"Product {product_id} does not exist.", 404, rolled_back=False
            )
        return {
            "product_id": product_id,
            "sku": product["sku"],
            "product_name": product["product_name"],
            "direct_components": queries.direct_bom(cur, product_id),
        }

    return _read(run, "Direct (one-level) bill of material.")


@router.get("/products/{product_id}")
def product_detail(product_id: int):
    def run(cur):
        product = queries.get_product(cur, product_id)
        if product is None:
            raise ApiError(
                "not_found", f"Product {product_id} does not exist.", 404, rolled_back=False
            )
        product["product_type"] = str(product["product_type"])
        product["direct_bom"] = queries.direct_bom(cur, product_id)
        return product

    return _read(run, "Product detail.")


# ----------------------------------------------------------------- inventory
@router.get("/inventory")
def inventory(
    warehouse_id: Optional[int] = Query(default=None, gt=0),
    product_id: Optional[int] = Query(default=None, gt=0),
    product_type: Optional[str] = Query(default=None),
    low_stock: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    _check_enum(product_type, queries.PRODUCT_TYPES, "product_type")
    return _read(
        lambda cur: queries.list_inventory(
            cur, warehouse_id, product_id, product_type, low_stock, limit, offset
        ),
        "Inventory with available quantity from erp.get_available_stock.",
    )


@router.get("/warehouses")
def warehouses():
    return _read(queries.list_warehouses, "Warehouses.")


# -------------------------------------------------------------- purchase orders
@router.get("/purchase-orders")
def purchase_orders(
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    _check_enum(status, queries.PURCHASE_STATUSES, "status")
    return _read(
        lambda cur: queries.list_purchase_orders(cur, status, limit, offset),
        "Purchase orders.",
    )


@router.get("/purchase-orders/{purchase_order_id}")
def purchase_order_detail(purchase_order_id: int):
    def run(cur):
        po = queries.get_purchase_order(cur, purchase_order_id)
        if po is None:
            raise ApiError(
                "not_found",
                f"Purchase order {purchase_order_id} does not exist.",
                404,
                rolled_back=False,
            )
        return po

    return _read(run, "Purchase order detail with lines.")


@router.post("/purchase-orders/{purchase_order_id}/receive")
def receive_purchase_order(purchase_order_id: int, body: ReceivePurchaseOrderRequest):
    return ok(
        "Purchase order received; inventory updated by erp.receive_purchase_order.",
        services.receive_purchase_order_tx(
            purchase_order_id, body.received_by, body.items
        ),
    )


# ---------------------------------------------------------------- sales orders
@router.get("/sales-orders")
def sales_orders(
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    _check_enum(status, queries.SALES_STATUSES, "status")
    return _read(
        lambda cur: queries.list_sales_orders(cur, status, limit, offset),
        "Sales orders with totals from erp.calculate_sales_order_total.",
    )


@router.get("/sales-orders/{sales_order_id}")
def sales_order_detail(sales_order_id: int):
    def run(cur):
        so = queries.get_sales_order(cur, sales_order_id)
        if so is None:
            raise ApiError(
                "not_found",
                f"Sales order {sales_order_id} does not exist.",
                404,
                rolled_back=False,
            )
        return so

    return _read(run, "Sales order detail with lines.")


@router.post("/sales-orders/{sales_order_id}/ship")
def ship_sales_order(sales_order_id: int):
    return ok(
        "Sales order shipped; stock deducted and delivery created by erp.ship_sales_order.",
        services.ship_sales_order_tx(sales_order_id),
    )


# ------------------------------------------------------------ production orders
@router.get("/production-orders")
def production_orders(
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    _check_enum(status, queries.PRODUCTION_STATUSES, "status")
    return _read(
        lambda cur: queries.list_production_orders(cur, status, limit, offset),
        "Production orders.",
    )


@router.get("/production-orders/{production_order_id}")
def production_order_detail(production_order_id: int):
    def run(cur):
        po = queries.get_production_order(cur, production_order_id)
        if po is None:
            raise ApiError(
                "not_found",
                f"Production order {production_order_id} does not exist.",
                404,
                rolled_back=False,
            )
        return po

    return _read(run, "Production order detail with issues, outputs and BOM requirements.")


@router.post("/production-orders/{production_order_id}/issue-materials")
def issue_materials(production_order_id: int):
    return ok(
        "Materials issued by erp.issue_materials_for_production using the recursive BOM.",
        services.issue_materials_tx(production_order_id),
    )


@router.post("/production-orders/{production_order_id}/complete")
def complete_production(production_order_id: int, body: CompleteProductionRequest):
    return ok(
        "Production completed; finished goods added by erp.complete_production.",
        services.complete_production_tx(production_order_id, body.quantity),
    )


# ------------------------------------------------------------ movements & audit
@router.get("/inventory-movements")
def inventory_movements(
    warehouse_id: Optional[int] = Query(default=None, gt=0),
    product_id: Optional[int] = Query(default=None, gt=0),
    movement_type: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    _check_enum(movement_type, queries.MOVEMENT_TYPES, "movement_type")
    return _read(
        lambda cur: queries.list_movements(
            cur, warehouse_id, product_id, movement_type, limit, offset
        ),
        "Inventory movements, newest first.",
    )


@router.get("/audit-log")
def audit_log(
    table_name: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    return _read(
        lambda cur: queries.list_audit(cur, table_name, limit, offset),
        "Audit history, newest first.",
    )


# ---------------------------------------------------------------- simulations
@router.post("/simulations/insufficient-stock")
def simulate_insufficient(body: InsufficientStockSimulationRequest):
    result = services.simulate_insufficient_stock_tx(
        body.warehouse_id, body.product_id, body.quantity
    )
    return ok(
        "Insufficient-stock simulation ran and was rolled back; no inventory was changed.",
        result,
    )


@router.post("/simulations/concurrent-orders")
def simulate_concurrent(body: ConcurrentOrdersRequest):
    results = services.simulate_concurrent_orders(body.sales_order_ids)
    succeeded = sum(1 for r in results if r["success"])
    return ok(
        f"Concurrent simulation finished: {succeeded} of {len(results)} orders shipped. "
        "Each order ran in its own transaction; failures rolled back alone.",
        {"results": results, "succeeded": succeeded, "failed": len(results) - succeeded},
    )
