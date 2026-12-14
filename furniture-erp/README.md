# Furniture ERP PostgreSQL Database

This project implements the database layer for an integrated ERP system for a small furniture manufacturer. It covers products, raw materials, suppliers, procurement, inventory, multi-level bills of material, production, sales, delivery, payments, audit history, security, and transaction processing.

The current scope is the database only. Presentation slides and project reports are outside this implementation.

## Entity relationship diagram

```mermaid
erDiagram
    CATEGORY ||--o{ PRODUCT : classifies
    PRODUCT ||--o{ BILL_OF_MATERIAL : parent_product
    PRODUCT ||--o{ BILL_OF_MATERIAL : component_product
    WAREHOUSE ||--o{ INVENTORY : stores
    PRODUCT ||--o{ INVENTORY : stocked_as
    WAREHOUSE ||--o{ INVENTORY_MOVEMENT : records
    PRODUCT ||--o{ INVENTORY_MOVEMENT : moves

    SUPPLIER ||--o{ PURCHASE_ORDER : receives_orders
    WAREHOUSE ||--o{ PURCHASE_ORDER : delivers_to
    PURCHASE_ORDER ||--|{ PURCHASE_ORDER_LINE : contains
    PRODUCT ||--o{ PURCHASE_ORDER_LINE : ordered_product
    PURCHASE_ORDER ||--o{ GOODS_RECEIPT : generates
    GOODS_RECEIPT ||--|{ GOODS_RECEIPT_LINE : contains
    PURCHASE_ORDER_LINE ||--o{ GOODS_RECEIPT_LINE : received_against

    CUSTOMER ||--o{ SALES_ORDER : places
    WAREHOUSE ||--o{ SALES_ORDER : fulfills
    SALES_ORDER ||--|{ SALES_ORDER_LINE : contains
    PRODUCT ||--o{ SALES_ORDER_LINE : sold_product
    SALES_ORDER ||--o{ PAYMENT : receives
    SALES_ORDER ||--o{ DELIVERY : fulfilled_by

    PRODUCT ||--o{ PRODUCTION_ORDER : produces
    WAREHOUSE ||--o{ PRODUCTION_ORDER : located_at
    SALES_ORDER ||--o{ PRODUCTION_ORDER : creates_demand
    PRODUCTION_ORDER ||--o{ PRODUCTION_MATERIAL_ISSUE : consumes
    PRODUCT ||--o{ PRODUCTION_MATERIAL_ISSUE : issued_material
    PRODUCTION_ORDER ||--o{ PRODUCTION_OUTPUT : produces
    PRODUCT ||--o{ PRODUCTION_OUTPUT : finished_product

```

## Requirements

- PostgreSQL 14 or later
- `psql` command-line client or another PostgreSQL client

## Installation

Run `00_create_database.sql` as a PostgreSQL administrator, then connect to `furniture_erp` and run the remaining files in this order:

```text
01_schema.sql
02_functions.sql
03_procedures.sql
04_triggers.sql
05_seed.sql
06_queries.sql       -- reference queries; optional during installation
07_demo_transactions.sql -- demonstrations; run after installation
08_security.sql      -- optional; run as an administrator
09_tests.sql
```

Example:

```bash
psql -U postgres -f database/00_create_database.sql
psql -U postgres -d furniture_erp -f database/01_schema.sql
psql -U postgres -d furniture_erp -f database/02_functions.sql
psql -U postgres -d furniture_erp -f database/03_procedures.sql
psql -U postgres -d furniture_erp -f database/04_triggers.sql
psql -U postgres -d furniture_erp -f database/05_seed.sql
psql -U postgres -d furniture_erp -f database/09_tests.sql
```

`00_create_database.sql` intentionally drops and recreates the development database. Do not run it against a database containing data that must be preserved.

## Important database features

### Functions

- `get_available_stock(warehouse_id, product_id)` returns available stock after reservations.
- `get_bom_requirements(product_id, quantity)` recursively explodes a multi-level BOM and aggregates raw-material requirements.
- `calculate_sales_order_total(sales_order_id)` calculates a sales-order total.
- `adjust_inventory(...)` locks the inventory row, rejects negative stock, updates inventory, and records a movement.

### Stored procedures

- `receive_purchase_order(...)` receives purchase-order lines atomically and updates inventory.
- `issue_materials_for_production(production_order_id)` locks required inventory rows in product order, checks availability, consumes materials, and changes production status.
- `complete_production(production_order_id, quantity)` records finished output and adds it to inventory.
- `ship_sales_order(sales_order_id)` checks finished-goods availability, creates a delivery, deducts stock, and marks the order delivered.

### Triggers

- Validate BOM parent and component product types.
- Automatically confirm a draft sales order when it receives a line.
- Recalculate purchase-order receipt status after line quantities change.
- Record inventory, production-order, and sales-order changes in `audit_log`.

### Recursion

`get_bom_requirements` uses a PostgreSQL recursive CTE. It supports subassemblies such as:

```text
Oak Dining Table
└── Table Top Assembly
    ├── Oak Wood Board
    └── M8 Furniture Screw
```

The function includes scrap percentages, aggregates repeated raw materials, limits recursion depth to 50, and prevents cycles by tracking the visited product path.

## Transaction and concurrency design

The production, receiving, and shipping procedures are intended to be called inside a transaction. The procedures use row locks and raise exceptions for insufficient stock or invalid quantities. PostgreSQL automatically rolls back the current transaction when an exception is not caught by the caller.

`07_demo_transactions.sql` contains examples for successful commits, rollback, recursive BOM calculation, and a serializable-isolation concurrency test. For a real concurrent test, execute the commented block in two separate sessions at the same time.

## Security

`08_security.sql` creates `erp_readonly` and `erp_operator` roles, removes public table access, and grants least-privilege access. Application code should use parameterized queries. Passwords and login users are intentionally not stored in this repository.

## Validation

Run:

```bash
psql -U postgres -d furniture_erp -f database/09_tests.sql
```

The test script checks seeded data, recursive BOM expansion, inventory availability, and expected insufficient-stock failure handling.
