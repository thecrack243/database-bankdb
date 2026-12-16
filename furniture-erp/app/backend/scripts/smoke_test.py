#!/usr/bin/env python3
"""End-to-end smoke test for the FURNI-BASE backend (standard library only).

IMPORTANT: run this against a THROWAWAY clone of the database, never the
demo database you present from - the successful scenarios commit changes
(receive, issue, complete, ship). See README.md "Testing" for the exact
clone commands. The script assumes the seeded demo objects:

  purchase order 2 (line 3 = Grey Upholstery Fabric, ordered 100)
  production order 2 (Grey Dining Chair, planned 8, not yet issued)
  sales orders 1 and 2 (both CONFIRMED, warehouses/products as seeded)

Usage:
  set BASE_URL=http://127.0.0.1:8000   (or export)
  python scripts/smoke_test.py
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
FAILURES = []


def call(method, path, body=None):
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def check(name, condition, extra=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name} {extra if not condition else ''}")
    if not condition:
        FAILURES.append(name)
    return condition


def approx(a, b, tol=1e-6):
    return abs(float(a) - float(b)) <= tol


def inventory_row(warehouse_id, product_id):
    _, body = call("GET", f"/api/inventory?warehouse_id={warehouse_id}&product_id={product_id}")
    rows = body["data"]
    return rows[0] if rows else None


def movement_ids(product_id):
    _, body = call("GET", f"/api/inventory-movements?product_id={product_id}&limit=500")
    return {m["movement_id"] for m in body["data"]}


def main():
    # ---- reads -------------------------------------------------------------
    s, b = call("GET", "/api/health")
    check("health", s == 200 and b["success"] and b["data"]["database_connected"], f"{s} {b}")

    s, b = call("GET", "/api/dashboard/summary")
    check("dashboard summary", s == 200 and b["data"]["products"]["total"] == 11, f"{s}")
    check("dashboard no negative stock",
          b["data"]["inventory"]["negative_stock_rows"] == 0, f"{b['data']['inventory']}")

    s, b = call("GET", "/api/products/9/bom-requirements?quantity=10")
    req = {r["material_sku"]: float(r["required_quantity"]) for r in b["data"]["requirements"]}
    check("recursive BOM x10 oak table",
          approx(req.get("MAT-WOOD-OAK", 0), 12.6)
          and approx(req.get("MAT-SCREW-M8", 0), 80)
          and approx(req.get("MAT-METAL-LEG", 0), 40.8), f"{req}")

    s, b = call("GET", "/api/products?product_type=FINISHED_GOOD")
    check("finished-goods list", s == 200 and len(b["data"]) == 3, f"{s} {b.get('data')}")

    s, b = call("GET", "/api/sales-orders/1")
    check("sales order 1 total via function", s == 200 and approx(b["data"]["total"], 2598), f"{b}")

    s, b = call("GET", "/api/products/999999/bom-requirements")
    check("missing product -> 404 not_found",
          s == 404 and b["error"]["category"] == "not_found", f"{s} {b}")

    # fabric = product 3, warehouse 1 (seeded 500 before this test)
    fabric_before = inventory_row(1, 3)["quantity_on_hand"]

    # ---- receive purchase order, then an over-receipt that must roll back --
    s, b = call("POST", "/api/purchase-orders/2/receive",
                {"received_by": "smoke-test", "items": [{"purchase_order_line_id": 3, "quantity": 10}]})
    check("receive PO2 +10 fabric", s == 200 and b["success"], f"{s} {b}")
    check("fabric increased by 10", approx(inventory_row(1, 3)["quantity_on_hand"], float(fabric_before) + 10))
    check("PO2 partially received", b["data"]["after"]["purchase_order"]["status"] == "PARTIALLY_RECEIVED")

    s, b = call("POST", "/api/purchase-orders/2/receive",
                {"received_by": "smoke-test", "items": [{"purchase_order_line_id": 3, "quantity": 9999}]})
    check("over-receipt rejected", s == 422 and b["error"]["category"] == "invalid_input"
          and b["error"]["rolled_back"] is True, f"{s} {b}")
    check("over-receipt rolled back (fabric unchanged)",
          approx(inventory_row(1, 3)["quantity_on_hand"], float(fabric_before) + 10))

    # ---- production issue + completion (order 2, planned 8 chairs) ---------
    _, bom = call("GET", "/api/products/10/bom-requirements?quantity=8")
    bom_req = {r["material_id"]: float(r["required_quantity"]) for r in bom["data"]["requirements"]}

    s, b = call("POST", "/api/production-orders/2/issue-materials")
    check("issue materials PROD2", s == 200 and b["success"], f"{s} {b}")
    if s == 200:
        for row in b["data"]["after"]["inventory"]:
            need = bom_req[row["product_id"]]
            check(f"issue deducted product {row['product_id']} by BOM qty",
                  approx(float(row["quantity_on_hand"]) + need,
                         float([x for x in b["data"]["before"]["inventory"]
                                if x["product_id"] == row["product_id"]][0]["quantity_on_hand"])))

    s, b = call("POST", "/api/production-orders/2/issue-materials")
    check("re-issue rejected (already issued)",
          s == 409 and b["error"]["category"] == "invalid_input", f"{s} {b}")

    s, b = call("POST", "/api/production-orders/2/complete", {"quantity": 2})
    chair_wh1 = inventory_row(1, 10)["quantity_on_hand"]
    check("complete PROD2 +2 chairs", s == 200 and approx(chair_wh1, 2), f"{s} {b}")

    s, b = call("POST", "/api/production-orders/2/complete", {"quantity": 999})
    check("over-completion rejected + rolled back",
          s == 422 and approx(inventory_row(1, 10)["quantity_on_hand"], 2), f"{s} {b}")

    # ---- concurrent shipment of both seeded sales orders -------------------
    table_before = inventory_row(2, 9)["quantity_on_hand"]   # FG-OAK-TABLE in WH-FIN
    chair_before = inventory_row(2, 10)["quantity_on_hand"]  # FG-GREY-CHAIR in WH-FIN
    s, b = call("POST", "/api/simulations/concurrent-orders", {"sales_order_ids": [1, 2]})
    check("concurrent simulation runs", s == 200 and b["data"]["succeeded"] == 2, f"{s} {b}")
    check("concurrent: tables deducted once", approx(inventory_row(2, 9)["quantity_on_hand"], float(table_before) - 2))
    check("concurrent: chairs deducted once", approx(inventory_row(2, 10)["quantity_on_hand"], float(chair_before) - 3))
    _, inv = call("GET", "/api/inventory?limit=500")
    check("no negative inventory after concurrency",
          all(float(r["quantity_on_hand"]) >= 0 for r in inv["data"]))

    s, b = call("POST", "/api/sales-orders/1/ship")
    check("re-ship delivered order rejected", s == 409, f"{s} {b}")

    # ---- insufficient-stock simulation always rolls back -------------------
    ids_before = movement_ids(9)
    s, b = call("POST", "/api/simulations/insufficient-stock",
                {"warehouse_id": 2, "product_id": 9, "quantity": 99999})
    check("insufficient stock -> 409 insufficient_stock",
          s == 409 and b["error"]["category"] == "insufficient_stock"
          and b["error"]["rolled_back"] is True, f"{s} {b}")
    if b.get("data"):
        check("insufficient sim before == after",
              b["data"]["before"]["inventory"] == b["data"]["after"]["inventory"])
    check("insufficient sim created no movement", movement_ids(9) == ids_before)

    s, b = call("POST", "/api/simulations/insufficient-stock",
                {"warehouse_id": 2, "product_id": 9, "quantity": 1})
    check("sufficient qty simulation rolls back cleanly",
          s == 200 and b["data"]["outcome"] == "would_succeed" and b["data"]["committed"] is False,
          f"{s} {b}")
    check("sufficient sim left stock unchanged",
          approx(inventory_row(2, 9)["quantity_on_hand"], float(table_before) - 2))

    # ---- validation at the boundary ----------------------------------------
    s, b = call("POST", "/api/production-orders/2/complete", {"quantity": 0})
    check("quantity 0 -> 422 invalid_input", s == 422 and b["error"]["category"] == "invalid_input", f"{s} {b}")
    s, b = call("POST", "/api/simulations/concurrent-orders", {"sales_order_ids": [1]})
    check("single concurrent order -> 422", s == 422, f"{s} {b}")
    s, b = call("POST", "/api/purchase-orders/2/receive", {"received_by": "x", "items": []})
    check("empty receipt items -> 422", s == 422, f"{s} {b}")

    # ---- history reads -------------------------------------------------------
    s, b = call("GET", "/api/inventory-movements?limit=500")
    check("movements visible", s == 200 and len(b["data"]) > 0)
    s, b = call("GET", "/api/audit-log?limit=500")
    check("audit history visible", s == 200 and len(b["data"]) > 0)

    print()
    if FAILURES:
        print(f"SMOKE TEST FAILED: {len(FAILURES)} check(s): {FAILURES}")
        return 1
    print("SMOKE TEST PASSED: all checks succeeded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
