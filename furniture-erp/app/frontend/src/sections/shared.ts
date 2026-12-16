import type {
  AuditRow,
  Customer,
  DashboardSummary,
  InventoryRow,
  Movement,
  Product,
  ProductionOrder,
  PurchaseOrder,
  SalesOrder,
  Warehouse,
} from '../types';

export interface SimulatorData {
  dashboard: DashboardSummary | null;
  products: Product[];
  inventory: InventoryRow[];
  warehouses: Warehouse[];
  customers: Customer[];
  salesOrders: SalesOrder[];
  purchaseOrders: PurchaseOrder[];
  productionOrders: ProductionOrder[];
  movements: Movement[];
  audit: AuditRow[];
}

export interface SectionProps {
  data: SimulatorData;
  refresh: () => Promise<void>;
}

/** Available stock for a product in a warehouse, from live inventory data. */
export function availableOf(inventory: InventoryRow[], warehouseId: number, productId: number): number | null {
  const row = inventory.find((r) => r.warehouse_id === warehouseId && r.product_id === productId);
  if (!row) return null;
  const n = Number(row.available_quantity);
  return Number.isFinite(n) ? n : null;
}
