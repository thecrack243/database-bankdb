# FURNI-BASE Backend API Contract (for the frontend agent)

Base URL (local): `http://127.0.0.1:8000`
Interactive docs: `http://127.0.0.1:8000/docs` (Swagger UI, generated from the same routes)

All business operations call the existing PostgreSQL procedures/functions in
schema `erp` (`CALL erp.ship_sales_order(...)`, `erp.get_bom_requirements(...)`,
etc.). The frontend must not compute inventory/BOM logic itself; it displays
what the API returns and re-fetches after each action.

## Response envelope (every endpoint, success and error)

```json
{
  "success": true,
  "message": "Human-readable outcome",
  "data": { },
  "error": null
}
```

`data` is `null` on errors without extra context. On action errors `data`
contains `before`/`after` snapshots (see below) when available.

### Error shape and categories

```json
{
  "success": false,
  "message": "Insufficient finished stock for product 10",
  "data": { "before": { "...": "..." }, "after": { "...": "..." } },
  "error": {
    "category": "insufficient_stock",
    "message": "Insufficient finished stock for product 10",
    "rolled_back": true
  }
}
```

| `error.category` | HTTP | Meaning |
|---|---|---|
| `insufficient_stock` | 409 | A procedure/function raised "Insufficient ...". Nothing was committed (`rolled_back: true`). |
| `invalid_input` | 422 | Validation failed (bad/missing quantity, empty items, bad enum) **or** the database rejected the values (e.g. receipt/completion exceeds the ordered/planned quantity). |
| `invalid_input` | 409 | Current state conflicts: already delivered, already issued, closed/cancelled order. `rolled_back: true`. |
| `serialization_failure` | 409 | SQLSTATE 40001/40P01. Transaction rolled back; retrying the whole request is safe. |
| `not_found` | 404 | Order/product/warehouse id does not exist, or unknown route. |
| `db_error` | 500 / 503 | Unexpected failure / database unreachable. No internals or credentials are exposed. |

Validation errors additionally carry `error.detail`: a list of
`{"field": "items.0.quantity", "message": "..."}`.

### Numbers

Quantities/prices are JSON numbers (integers when integral, otherwise
decimals such as `487.4`). Dates are `YYYY-MM-DD`, timestamps ISO-8601.

## Read endpoints (GET, no body)

| Path | Query parameters | `data` |
|---|---|---|
| `/api/health` | – | `{"status":"ok","database_connected":true}` |
| `/api/dashboard/summary` | – | `{products:{total,finished_goods,raw_materials,subassemblies}, inventory:{inventory_rows,low_stock_rows,negative_stock_rows}, purchase_orders_by_status:{}, sales_orders_by_status:{}, production_orders_by_status:{}, warehouses:[], recent_inventory_movements:[…10], recent_audit_log:[…10]}` |
| `/api/products` | `product_type` (RAW_MATERIAL\|SUBASSEMBLY\|FINISHED_GOOD), `active` (true/false), `limit` (1–500, dflt 100), `offset` | List: product fields + `category_name`, `total_quantity_on_hand`, `total_quantity_available` (via `erp.get_available_stock`) |
| `/api/products/{id}` | – | Product + `direct_bom` (one level) |
| `/api/products/{id}/bom` | – | `{product_id, sku, product_name, direct_components:[{component_sku, component_name, component_type, quantity_required, scrap_percent}]}` |
| `/api/products/{id}/bom-requirements` | `quantity` (>0, dflt 1) | `{product_id, sku, product_name, product_type, quantity, requirements:[{material_id, material_sku, material_name, required_quantity}]}` — recursive explosion via `erp.get_bom_requirements` |
| `/api/inventory` | `warehouse_id`, `product_id`, `product_type`, `low_stock` (true), `limit`, `offset` | Rows: `warehouse_code/name`, `sku`, `product_name`, `product_type`, `quantity_on_hand`, `quantity_reserved`, `quantity_available` (via `erp.get_available_stock`), `reorder_level`, `is_low_stock`, `updated_at` |
| `/api/warehouses` | – | `[{warehouse_id, warehouse_code, warehouse_name, location, active}]` |
| `/api/purchase-orders` | `status`, `limit`, `offset` | Headers + `supplier_name`, `warehouse_code`, `total_ordered`, `total_received` |
| `/api/purchase-orders/{id}` | – | Header + nested `lines[]` (incl. `sku`, `product_name`, `ordered_quantity`, `received_quantity`, `unit_price`) |
| `/api/sales-orders` | `status`, `limit`, `offset` | Headers + `customer_name`, `warehouse_code`, `total` (via `erp.calculate_sales_order_total`) |
| `/api/sales-orders/{id}` | – | Header + `total` + nested `lines[]` |
| `/api/production-orders` | `status`, `limit`, `offset` | Headers + product/warehouse names, `planned_quantity`, `produced_quantity` |
| `/api/production-orders/{id}` | – | Header + `material_issues[]`, `outputs[]`, `bom_requirements[]` (for the planned quantity) |
| `/api/inventory-movements` | `warehouse_id`, `product_id`, `movement_type` (PURCHASE_RECEIPT\|PRODUCTION_ISSUE\|PRODUCTION_OUTPUT\|SALES_SHIPMENT\|ADJUSTMENT), `limit`, `offset` | Newest first: `sku`, `movement_type`, `quantity`, `reference_table/id`, `movement_time`, `notes` |
| `/api/audit-log` | `table_name`, `limit`, `offset` | Newest first: `table_name`, `operation`, `row_identifier`, `changed_at`, `changed_by`, `old_data`, `new_data` |

Seeded demo ids: sales orders 1–2, purchase orders 1–2 (lines 1–3),
production orders 1–2, warehouses 1 (WH-MAIN) / 2 (WH-FIN), products 1–11
(9 = FG-OAK-TABLE, 10 = FG-GREY-CHAIR).

## Action endpoints (POST)

Action `data` always contains `affected_ids`, `before`, `after`,
`rolled_back:false` on success. `before`/`after` include the order row(s)
and the affected inventory rows (`quantity_on_hand` / `quantity_available`),
so the UI can show the exact change without a second fetch (still re-fetch
the dashboard/movements/audit views after an action).

### 1. Receive purchase order — `POST /api/purchase-orders/{id}/receive`

```json
{ "received_by": "warehouse-user",
  "items": [ { "purchase_order_line_id": 3, "quantity": 10 } ] }
```
→ `200`, `data.affected_ids = {purchase_order_id, goods_receipt_id, purchase_order_line_ids}`,
`after.purchase_order.status` becomes `PARTIALLY_RECEIVED` or `RECEIVED`.
Calls `erp.receive_purchase_order`. Over-receipt → `422 invalid_input`, fully rolled back.

### 2. Issue production materials — `POST /api/production-orders/{id}/issue-materials`

No body. Calls `erp.issue_materials_for_production` (recursive BOM, row locks).
`409 invalid_input` if materials were already issued or the order is closed;
`409 insufficient_stock` if any raw material is short (nothing deducted).
Note: in the current demo database production order **1** already had its
materials issued, so this correctly returns 409 for order 1 — use order 2
for the success demo.

### 3. Complete production — `POST /api/production-orders/{id}/complete`

```json
{ "quantity": 2 }
```
→ `200`; finished-goods inventory increases via `erp.complete_production`.
Quantity above the remaining planned quantity → `422 invalid_input`, rolled back.
`quantity <= 0` → `422`.

### 4. Ship sales order — `POST /api/sales-orders/{id}/ship`

No body. Calls `erp.ship_sales_order`: creates the delivery, deducts stock,
marks the order `DELIVERED`. Already-delivered/cancelled → `409 invalid_input`.
Insufficient finished stock → `409 insufficient_stock`, rolled back, no delivery created.

### 5. Simulate insufficient stock — `POST /api/simulations/insufficient-stock`

```json
{ "warehouse_id": 2, "product_id": 9, "quantity": 99999 }
```
Attempts `erp.adjust_inventory(-quantity, …)` and **always rolls back** — this
endpoint never commits a change.
- quantity > available → `409`, `error.category = "insufficient_stock"`,
  `data.before.inventory == data.after.inventory`, no movement row is created.
- quantity ≤ available → `200`, `data.outcome = "would_succeed"`,
  `data.committed = false`, `data.quantity_available_before` shows the stock
  that made it "succeed". Use a quantity larger than available to demo the failure.

### 6. Simulate concurrent orders — `POST /api/simulations/concurrent-orders`

```json
{ "sales_order_ids": [1, 2] }
```
2–10 distinct ids. Each order ships in its **own transaction in parallel**
(`erp.ship_sales_order` locks inventory rows `FOR UPDATE`), so shared stock is
serialised by PostgreSQL and can never go negative. Always `200` if the
simulation ran; inspect per-order results:

```json
{ "success": true, "message": "Concurrent simulation finished: 2 of 2 orders shipped. …",
  "data": { "succeeded": 2, "failed": 0,
    "results": [ { "sales_order_id": 1, "success": true, "affected_ids": {"delivery_id": 7},
                   "before": {}, "after": {}, "rolled_back": false },
                 { "sales_order_id": 2, "success": false,
                   "error": {"category": "insufficient_stock", "message": "…"},
                   "rolled_back": true } ] },
  "error": null }
```

## Frontend usage notes

- After any successful action, re-fetch `/api/dashboard/summary`,
  `/api/inventory`, `/api/inventory-movements` and `/api/audit-log` to show
  the committed database state (triggers write the audit rows).
- Show failure states from `error.category` + `error.rolled_back`:
  emphasise "rolled back — no partial changes" for `insufficient_stock`.
- For the concurrency screen, render every entry of `data.results` with its
  own success/category, plus the final inventory check
  (`negative_stock_rows` in the dashboard stays 0).
- CORS is enabled for `http://localhost:5173`, `http://127.0.0.1:5173`,
  `http://localhost:3000`, `http://127.0.0.1:3000` by default
  (override with the `CORS_ORIGINS` env var).
- There is intentionally **no** reset/reseed/delete endpoint.
