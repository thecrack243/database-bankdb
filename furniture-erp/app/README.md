# FURNI-BASE ERP Application

This folder contains the interactive database-simulation application for the furniture ERP project.

The application name is **FURNI-BASE** or **FURNI-BASE ERP**. No logo is used or required.

## Read first

Every agent must read the assignment guide in `../guidelines/` before working. Then read:

- [`SKILL.md`](SKILL.md)
- [`frontend/SKILL.md`](frontend/SKILL.md) for frontend work
- [`backend/SKILL.md`](backend/SKILL.md) for backend work

## Agent prompts

- [`prompts/frontend-agent.md`](prompts/frontend-agent.md)
- [`prompts/backend-agent.md`](prompts/backend-agent.md)
- [`prompts/integration-agent.md`](prompts/integration-agent.md)
- [`prompts/testing-agent.md`](prompts/testing-agent.md)

## Scope

This is a focused simulator for database behavior, not a complete ERP replacement. It demonstrates sales, insufficient stock, procurement, production, recursive BOM requirements, inventory movements, audit history, rollback, and concurrent orders through a React frontend and backend API connected to PostgreSQL. It is designed for a ten-minute presentation, not full ERP coverage (no HR, payroll, or accounting screens).

## Architecture

```text
React frontend (app/frontend, Vite :5173)
  -> FastAPI backend (app/backend/main.py, uvicorn :8000)
  -> PostgreSQL database furniture_erp (schema erp)
```

- The browser never connects to PostgreSQL directly.
- All business operations call the existing PostgreSQL procedures and functions (`ship_sales_order`, `receive_purchase_order`, `issue_materials_for_production`, `complete_production`, `get_bom_requirements`, `get_available_stock`, `adjust_inventory`, `calculate_sales_order_total`). Stock checks, BOM recursion, row locking, and rollback stay in the database — neither layer above it re-implements those rules.
- Successful actions return before/after stock snapshots and the UI refreshes dashboard, inventory, movements, and audit data. Failed actions return `success: false` with an `error_category` (e.g. `insufficient_stock`, `validation_error`) and `rolled_back: true`; the UI shows the failure and never displays false success.

## Start the integrated app (verified commands)

Prerequisites: PostgreSQL running, Python 3.10+, Node.js 18+. All commands below assume you start in the repository root (`final/`).

### 1. Reset to the known seed state

The demo actions mutate the database, so re-run this before each presentation run. Run `00_create_database.sql` connected to the `postgres` database, then `01`–`05` connected to `furniture_erp` (`09_tests.sql` is an optional sanity check and expects no change):

```powershell
psql -U postgres -d postgres -v ON_ERROR_STOP=1 -f database/00_create_database.sql
foreach ($f in '01_schema.sql','02_functions.sql','03_procedures.sql','04_triggers.sql','05_seed.sql','09_tests.sql') {
  psql -U postgres -d furniture_erp -v ON_ERROR_STOP=1 -f "database/$f"
}
```

Seed state: finished goods 5 each in WH-FIN, raw materials 500 each in WH-MAIN, sales orders SO-2026-0001/0002 `CONFIRMED`, purchase orders `ORDERED`, production orders `CONFIRMED` with nothing issued or produced.

### 2. Terminal 1 — backend API

```powershell
cd app/backend
python -m venv .venv            # optional if fastapi/uvicorn/psycopg2 are already installed
.venv\Scripts\activate          # Windows; skip, or use source .venv/bin/activate on Linux/macOS
pip install -r requirements.txt # skip if already installed
$env:DATABASE_URL = "postgresql://postgres:<password>@127.0.0.1:5432/furniture_erp"
uvicorn main:app --port 8000
```

On a local PostgreSQL instance using trust authentication, the password can be omitted: `postgresql://postgres@127.0.0.1:5432/furniture_erp`. Never commit a real password — see `backend/.env.example`.

### 3. Terminal 2 — frontend

```powershell
cd app/frontend
npm install   # skip if node_modules already present
npm run dev   # http://localhost:5173
```

### 4. Verify

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health   # {"status":"ok","database":"connected"}
```

Then open http://localhost:5173 — the header should show **Backend connected**, and the Dashboard tab should list live inventory from PostgreSQL.

## How the frontend reaches the backend

| Mode | Setting | Result |
|---|---|---|
| Default (dev) | `VITE_API_BASE_URL` empty/unset | UI calls relative `/api/...`; the Vite dev server proxies to `http://127.0.0.1:8000` (`VITE_API_PROXY_TARGET`, default in `frontend/vite.config.ts`) |
| Direct | `VITE_API_BASE_URL=http://127.0.0.1:8000` (see `frontend/.env.example`) | UI calls the backend directly; backend CORS allows `http://localhost:5173`, `http://127.0.0.1:5173`, and `4173` (for `vite preview`) |

Backend connection is configured only through `DATABASE_URL` (or the `PGHOST`/`PGPORT`/`PGUSER`/`PGPASSWORD`/`PGDATABASE` fallbacks in `backend/db.py`); the backend sets `search_path TO erp, public` on every connection so the unqualified procedure/function names in `database/*.sql` resolve correctly.

**Canonical backend:** start `uvicorn main:app` from `app/backend` — this is the implementation whose endpoints the React UI is built against (contract in [`frontend/README.md`](frontend/README.md), setup in [`backend/README.md`](backend/README.md)). The `app/backend/app/` package (`uvicorn app.main:app`, documented in `backend/API_CONTRACT.md`) is an alternate envelope-style implementation with different endpoint paths; it is not the backend the UI talks to.

## Demonstration flow (UI tabs 1–8)

Run the tabs in order after the seed reset. Expected results from the verified integration run:

| Step | Tab / action | Expected database result |
|---|---|---|
| 1 | Dashboard | Tables/chairs/wardrobes: 5 available in WH-FIN; raw materials 500 in WH-MAIN; 0 movements |
| 2 | Sales — ship SO-2026-0001 | `DELIVERED`, delivery created, oak tables WH-FIN 5 → 3 |
| 3 | Sales — insufficient-stock attempt (qty 999) | 409 `insufficient_stock`, rolled back, tables unchanged at 3, no delivery, and no persisted demo order (temporary `SO-DEMO-*` order rolled back with the shipment; sales-order count unchanged) |
| 4 | Procurement — receive PO-2026-0002 (fabric +100) | PO `RECEIVED`, grey fabric WH-MAIN 500 → 600 |
| 5 | Production — BOM + issue PROD-2026-0002 (8 chairs) | Recursive BOM: pine 4.2, fabric 9.064, metal legs 32; stock deducted to 495.8 / 590.936 / 468, order `IN_PROGRESS` |
| 6 | Production — complete +8 chairs | Chairs WH-MAIN 0 → 8, order `COMPLETED` |
| 7 | Concurrency — two orders of 2 tables vs 3 available | Exactly one ships (final available 1), the loser fails `insufficient_stock` and rolls back including its temporary order — only the winner's demo order persists; stock never goes negative |
| 8 | Audit & movements | `SALES_SHIPMENT`, `PURCHASE_RECEIPT`, `PRODUCTION_ISSUE`, `PRODUCTION_OUTPUT` movements and `inventory`/`production_order`/`sales_order` audit rows from the actions above |

After the demo, repeat step 1 (seed reset) to restore the known state for the next run.

Note on the Sales tab's "Create a demo order & ship it" panel: that convenience flow is two separate transactions by design (create commits, then ship is attempted). If shipment fails there, the created order remains `CONFIRMED` and the UI says so explicitly. The atomic guarantee above applies to the scenario endpoints — the insufficient-stock panel (step 3) and the concurrency simulator (step 7) — where order creation and shipment share one transaction and a failed scenario persists no demo order.

## Troubleshooting

- **`database "furniture_erp" is being accessed by other users`** on drop: idle pgAdmin windows hold sessions. Close/refresh them, or terminate only the idle backends for this database, then retry:

  ```sql
  SELECT pg_terminate_backend(pid) FROM pg_stat_activity
  WHERE datname = 'furniture_erp' AND pid <> pg_backend_pid();
  ```

- **"Backend unreachable" in the UI**: the backend is not running on port 8000, or `DATABASE_URL` is wrong. Check `GET http://127.0.0.1:8000/health` first; the UI shows empty states, never fabricated values, when disconnected.
- **Port already in use (8000/5173)**: stop the earlier backend/frontend process, or start the backend on another port and set `VITE_API_PROXY_TARGET=http://127.0.0.1:<port>` for the frontend dev server (restart `npm run dev` after changing it).
- **Old state after a demo**: expected — actions commit. Re-run the seed reset in step 1 above.

## Further documentation

- Frontend details, API client, and endpoint shapes: [`frontend/README.md`](frontend/README.md)
- Backend setup, endpoints, and error envelope: [`backend/README.md`](backend/README.md)
- Alternate backend contract (envelope style, `app.main:app` only): [`backend/API_CONTRACT.md`](backend/API_CONTRACT.md)
- Database scripts explained: [`../database-md/README.md`](../database-md/README.md)
