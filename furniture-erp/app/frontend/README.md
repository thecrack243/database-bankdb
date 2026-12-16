# FURNI-BASE ERP — Frontend (React simulator)

React + TypeScript + Vite control panel for the FURNI-BASE database-simulation
demonstration. The browser talks **only** to the backend API; it never connects
to PostgreSQL and never duplicates database business rules. Stock checks, BOM
explosion, locking, and rollback all happen inside the PostgreSQL procedures.

Product name is `FURNI-BASE ERP` (text wordmark only — no logo is used anywhere).

## Run locally

Prerequisites: Node.js 18+, the backend API running (see `../backend/README.md`).

```bash
cd app/frontend
npm install
cp .env.example .env.local   # optional; defaults work for local dev
npm run dev                  # http://localhost:5173
```

Production build / preview:

```bash
npm run build                # type-checks (tsc) and builds to dist/
npm run preview              # http://localhost:4173
```

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `VITE_API_BASE_URL` | *(empty)* | Absolute backend base URL, e.g. `http://127.0.0.1:8000`. When empty, the app calls relative `/api/...` paths (dev proxy in development; same-origin behind a reverse proxy in production). Set this for `vite preview` against a separately running backend. |
| `VITE_API_PROXY_TARGET` | `http://127.0.0.1:8000` | Dev/preview proxy target used when `VITE_API_BASE_URL` is empty. Change if the backend listens on another port. |

## Demonstration flow (tabs, in presentation order)

1. **Dashboard** — live KPI counts, filterable inventory table (on hand /
   reserved / available), recent movements and audit entries.
2. **Sales simulator** — ship an existing sales order, or create-and-ship a
   repeatable demo order (successful shipment).
3. **Sales simulator (lower panel)** — insufficient finished-goods stock:
   oversized shipment fails, shows `insufficient_stock` + rollback, and proves
   stock is unchanged with before/after values.
4. **Procurement** — receive a purchase order (quantities pre-filled with each
   line's remaining quantity) and watch raw-material stock increase.
5. **Production & BOM** — recursive BOM requirements vs. available stock, then
   issue materials.
6. **Production & BOM (lower panel)** — complete production and watch finished
   goods increase.
7. **Concurrency** — two customer orders race for the same stock in separate
   transactions; both outcomes are shown side by side (winner ships, loser
   rolls back, stock never goes negative).
8. **Audit & movements** — filterable `inventory_movement` and `audit_log`
   tables showing exactly what each action recorded.

Every action shows loading, success/failure, error category, committed vs.
rolled-back state, and before/after available stock where the backend returns
it. Data is re-fetched after each action (`Refresh data` in the header also
reloads everything). If the backend is unreachable, screens show connection
errors and empty states — never fabricated values.

## Backend API contract used by this frontend

Base URL: `VITE_API_BASE_URL`, otherwise same-origin `/api`. The reference
implementation lives in `../backend` (see its README for setup).

### Read endpoints (JSON; lists are arrays)

| Method & path | Response |
|---|---|
| `GET /health` | `{status, database: "connected"}` (503 with `database: "disconnected"` when down) |
| `GET /api/dashboard` | `{products_count, inventory_rows, low_stock_count, open_sales_orders, open_purchase_orders, open_production_orders, movements_count, audit_count, recent_movements[], recent_audit[]}` |
| `GET /api/products` | `[{product_id, sku, product_name, product_type, unit_of_measure, standard_cost, selling_price, category_name}]` |
| `GET /api/products/{id}/bom-requirements?quantity=N` | `[{material_id, material_sku, material_name, required_quantity}]` (recursive BOM explosion) |
| `GET /api/inventory?warehouse_id=&product_type=` | `[{warehouse_id, warehouse_code, product_id, sku, product_name, product_type, quantity_on_hand, quantity_reserved, available_quantity, reorder_level, updated_at}]` |
| `GET /api/purchase-orders` | `[{purchase_order_id, po_number, status, supplier_name, warehouse_id, warehouse_code, lines: [{purchase_order_line_id, product_id, sku, product_name, ordered_quantity, received_quantity, remaining_quantity, unit_price}]}]` |
| `GET /api/sales-orders` | `[{sales_order_id, so_number, status, customer_name, warehouse_code, total, lines: [{sales_order_line_id, product_id, sku, product_name, quantity, unit_price, line_total}]}]` |
| `GET /api/production-orders` | `[{production_order_id, production_number, status, planned_quantity, produced_quantity, remaining_quantity, product_id, sku, product_name, warehouse_code, sales_order_id}]` |
| `GET /api/inventory-movements?limit=&movement_type=` | `[{movement_id, movement_time, warehouse_code, sku, movement_type, quantity, reference_table, reference_id, notes}]` |
| `GET /api/audit-log?limit=&table_name=` | `[{audit_id, table_name, operation, row_identifier, changed_at, changed_by}]` |
| `GET /api/warehouses`, `GET /api/customers`, `GET /api/suppliers` | simple lookup lists for form selects |

### Action endpoints

All actions return an envelope and run inside one database transaction:

```jsonc
// success (HTTP 200)
{ "success": true, "message": "...", "rolled_back": false,
  "status": "...", "before": {"<product_id>": {"available": 5, "on_hand": 5}},
  "after": { "...": { "available": 3, "on_hand": 3 } } }

// failure (HTTP 400/404/409/500)
{ "success": false, "message": "...", "rolled_back": true,
  "error_category": "insufficient_stock | serialization_failure | validation_error | not_found | database_error" }
```

| Method & path | Request body | Calls |
|---|---|---|
| `POST /api/actions/ship-sales-order` | `{sales_order_id}` | `ship_sales_order(id)` |
| `POST /api/actions/receive-purchase-order` | `{purchase_order_id, received_by, items: [{purchase_order_line_id, quantity}]}` | `receive_purchase_order(...)` |
| `POST /api/actions/issue-production-materials` | `{production_order_id}` | `issue_materials_for_production(id)` |
| `POST /api/actions/complete-production` | `{production_order_id, quantity}` | `complete_production(id, qty)` |
| `POST /api/sales-orders` | `{customer_id, warehouse_id, lines: [{product_id, quantity}]}` | creates order (+lines trigger confirms it) |
| `POST /api/scenarios/insufficient-stock` | `{product_id, warehouse_id, quantity, customer_id?}` | creates oversized order and attempts `ship_sales_order` in the **same transaction** → expected 409 `insufficient_stock`, `rolled_back: true`, before/after unchanged, and no persisted `SO-DEMO-*` order (`sales_order_id: null`, `attempted_so_number` reported); on unexpected success the order/delivery commit together |
| `POST /api/scenarios/concurrency` | `{product_id, warehouse_id, order_a_quantity, order_b_quantity, customer_a_id?, customer_b_id?}` | two orders created+shipped in parallel single transactions (loser rolls back including its temporary order); returns `{success, message, rolled_back, final_available_quantity, results: [{label, success, message, error_category?, rolled_back, sales_order_id?, attempted_so_number?, before?, after?}]}` |

The client (`src/api.ts`) tolerates wrapped list payloads (`data`/`items`/
`results`) and FastAPI-style error bodies, flattens the alternate nested
`{data, error:{category, rolled_back}}` envelope into the canonical flat one
above, and normalizes every failure into an `ApiError` carrying the category
and rollback flag for display. The UI only claims a rollback when the backend
confirms `rolled_back: true`; on atomic scenario failures it additionally shows
`attempted_so_number` as a temporary order that was not saved.

## Project layout

```text
src/
  main.tsx            entry point
  App.tsx             shell: header (health + refresh), tabs, data loading
  api.ts              typed API client (only network layer)
  types.ts            response types matching the contract above
  ui.tsx              panels, badges, result banners, formatting helpers
  sections/
    Dashboard.tsx     KPIs, inventory, recent movements/audit
    SalesSim.tsx      shipment + demo order + insufficient-stock scenario
    ProcurementSim.tsx purchase-order receipt form
    ProductionSim.tsx BOM requirements, issue, completion
    ConcurrencySim.tsx two-order race + per-order outcomes
    AuditMovements.tsx movements/audit inspection with filters
  styles.css          compact ERP theme (no images, no logo assets)
```
