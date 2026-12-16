---
name: furni-base-backend
description: Build the FURNI-BASE simulation API inside app/backend.
---

# Backend Instructions

## Required first step

Read the complete assignment guide in `../../guidelines/` before coding. Then inspect `../../database/`, `../../database-md/`, and `../SKILL.md`. Treat the existing PostgreSQL scripts as the authoritative data model and business logic.

## Goal

Provide a small backend API between the React simulator and PostgreSQL. The backend exposes safe, parameterized operations for the demonstration scenarios.

## Required capabilities

- Health check and database connectivity check.
- Dashboard summaries.
- Product, BOM, inventory, production, purchase-order, and sales-order reads.
- Recursive BOM requirement lookup.
- Successful sale/shipment.
- Insufficient-stock sale with a clear failure response.
- Purchase-order receipt.
- Production material issue.
- Production completion.
- Inventory movements and audit-log reads.
- Two-order concurrency simulation using separate database transactions or concurrent backend tasks.

## Database rules

- Do not duplicate the database business logic in application code.
- Call existing PostgreSQL functions and procedures where available.
- Use parameterized queries only.
- Use explicit transactions for multi-step API actions.
- Roll back on exceptions and return a useful error without exposing secrets or stack traces.
- Preserve PostgreSQL locking and isolation behavior.
- Do not silently create, drop, reset, or reseed the database from an API request.

## API design

Document the endpoint list and request/response examples for the frontend agent. Responses should consistently identify:

- `success`
- `message`
- affected record identifiers
- relevant before/after values when useful
- database error category, such as insufficient stock or serialization failure

## Security and configuration

- Read the database URL from environment configuration.
- Never commit passwords or credentials.
- Configure CORS only for the local frontend origin needed by the project.
- Use a least-privilege database user where possible.
- Validate IDs, quantities, and JSON input at the API boundary.

## Deliverables

- Working backend under `app/backend`.
- Database connection module.
- Scenario endpoints and read endpoints.
- API documentation for the frontend agent.
- Seed/setup assumptions and local run instructions.
