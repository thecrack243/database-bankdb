# FURNI-BASE ERP — Backend API (reference implementation)

Small FastAPI service between the React simulator (`../frontend`) and
PostgreSQL. It validates input, opens one transaction per action, calls the
existing procedures in `../../database/03_procedures.sql`, and returns
before/after stock plus a categorized error. **No business rules are
reimplemented here**: availability checks, BOM recursion, locking, and
rollback stay in the database.

## Setup & run

Prerequisites: PostgreSQL with the `furniture_erp` database loaded
(`../../database/00`–`05`), Python 3.10+.

```bash
cd app/backend
python -m venv .venv
.venv\Scripts\activate        # Windows; source .venv/bin/activate on Linux/macOS
pip install -r requirements.txt
set DATABASE_URL=postgresql://postgres:<password>@127.0.0.1:5432/furniture_erp
uvicorn main:app --reload --port 8000
```

Then start the frontend (`../frontend`, `npm run dev`, http://localhost:5173).
CORS is restricted to the local Vite origins (5173/4173).

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | built from `PG*` vars below | Full PostgreSQL connection string. Never commit a real password; prefer least-privilege users (`../../database/08_security.sql`). |
| `PGHOST` / `PGPORT` / `PGUSER` / `PGPASSWORD` / `PGDATABASE` | `127.0.0.1` / `5432` / `postgres` / *(empty)* / `furniture_erp` | Used only when `DATABASE_URL` is unset. |

## Endpoints

Reads: `GET /health`, `/api/dashboard`, `/api/products`,
`/api/products/{id}/bom-requirements?quantity=`, `/api/inventory`,
`/api/warehouses`, `/api/customers`, `/api/suppliers`, `/api/purchase-orders`,
`/api/sales-orders`, `/api/production-orders`, `/api/inventory-movements`,
`/api/audit-log`. Exact request/response shapes are documented in
`../frontend/README.md` (API contract section) — that document is the shared
contract for both agents.

Actions (one transaction each; rollback on any exception):

- `POST /api/actions/ship-sales-order` → `ship_sales_order`
- `POST /api/actions/receive-purchase-order` → `receive_purchase_order`
- `POST /api/actions/issue-production-materials` → `issue_materials_for_production`
- `POST /api/actions/complete-production` → `complete_production`
- `POST /api/sales-orders` → creates a demo sales order (line trigger confirms it)
- `POST /api/scenarios/insufficient-stock` → creates an oversized order and
  attempts shipment **in the same transaction**; expected result is 409
  `insufficient_stock` with `rolled_back: true`, unchanged stock, and no
  persisted `SO-DEMO-*` order (the temporary order rolls back with the
  shipment; the response reports `sales_order_id: null` plus
  `attempted_so_number`)
- `POST /api/scenarios/concurrency` → creates two competing orders and calls
  `ship_sales_order` for both from parallel connections/transactions; each
  order is inserted and shipped in its own single transaction, so a loser
  leaves no persisted demo order either; returns per-order outcomes plus
  the final available quantity

Error envelope: `{success: false, message, error_category, rolled_back: true}`
with `error_category` one of `insufficient_stock` (409),
`serialization_failure` (409), `validation_error` (400), `not_found` (404),
`database_error` (500). Error messages are trimmed to the first PostgreSQL
error line (no stack traces or query text are exposed).

There is intentionally **no** endpoint that creates, drops, resets, or reseeds
the database.

## Note: `complete_production` cast fix

`database/03_procedures.sql` originally assigned a `CASE ... THEN 'COMPLETED'`
text expression to the `order_status` enum column, which PostgreSQL rejects
("column status is of type order_status but expression is of type text"), so
production completion could never succeed. A minimal fix adds an
`::order_status` cast around the CASE — no logic change. Applied identically
in the script file and the live database procedure.
