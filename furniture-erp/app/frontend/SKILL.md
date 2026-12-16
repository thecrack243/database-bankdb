---
name: furni-base-frontend
description: Build the FURNI-BASE React simulation interface inside app/frontend.
---

# Frontend Instructions

## Required first step

Read the complete assignment guide in `../../guidelines/` before coding. Then inspect `../../database/`, `../../database-md/`, `../SKILL.md`, and the backend API contract before implementing screens.

## Product identity

Use the name `FURNI-BASE` or `FURNI-BASE ERP`. Do not create or import a logo. Do not use placeholder branding that could be mistaken for the project identity.

## Goal

Build a concise React interface that demonstrates database behavior through simulations. The interface should feel like an ERP control panel but remain focused on scenarios that can be shown in ten minutes.

## Required areas

- Dashboard: inventory, active production, orders, and recent movements.
- Sales simulator: successful shipment and insufficient-stock failure.
- Production simulator: issue materials, complete production, and show BOM requirements.
- Procurement simulator: receive a purchase order and show stock increase.
- Concurrency simulator: submit two competing orders and show both outcomes.
- Audit and movements: show the database records created by each action.

## Frontend rules

- Use API calls only; never connect directly to PostgreSQL.
- Keep database procedures as the source of truth.
- Show loading, success, failure, rollback, and concurrency states clearly.
- Refresh affected data after each successful operation.
- Display useful identifiers, quantities, statuses, and error messages.
- Avoid fake results or hardcoded inventory values.
- Keep forms simple enough for a live presentation.
- Use accessible labels, readable tables, and clear action buttons.
- Do not build unnecessary CRUD pages or a full accounting/HR ERP.

## Deliverables

- Working frontend under `app/frontend`.
- Reusable API client layer.
- Screens/components organized by scenario.
- A short local run instruction in the frontend README.
- A list of required backend endpoints and expected response shapes.
