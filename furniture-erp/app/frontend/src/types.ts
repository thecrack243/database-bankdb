/** API response shapes for the FURNI-BASE backend (see README.md contract). */

export interface Product {
  product_id: number;
  sku: string;
  product_name: string;
  product_type: 'RAW_MATERIAL' | 'SUBASSEMBLY' | 'FINISHED_GOOD' | string;
  unit_of_measure?: string;
  standard_cost?: number | string;
  selling_price?: number | string | null;
  category_name?: string | null;
}

export interface Warehouse {
  warehouse_id: number;
  warehouse_code: string;
  warehouse_name?: string;
}

export interface Customer {
  customer_id: number;
  customer_code?: string;
  customer_name: string;
}

export interface InventoryRow {
  warehouse_id: number;
  warehouse_code: string;
  product_id: number;
  sku: string;
  product_name: string;
  product_type: string;
  quantity_on_hand: number | string;
  quantity_reserved: number | string;
  available_quantity: number | string;
  reorder_level: number | string;
  updated_at?: string;
}

export interface SalesLine {
  sales_order_line_id: number;
  sales_order_id: number;
  product_id: number;
  sku?: string;
  product_name?: string;
  quantity: number | string;
  unit_price: number | string;
  line_total?: number | string;
}

export interface SalesOrder {
  sales_order_id: number;
  so_number: string;
  status: string;
  customer_id: number;
  customer_name?: string;
  warehouse_id: number;
  warehouse_code?: string;
  order_date?: string;
  total?: number | string;
  lines: SalesLine[];
}

export interface PurchaseLine {
  purchase_order_line_id: number;
  purchase_order_id: number;
  product_id: number;
  sku?: string;
  product_name?: string;
  ordered_quantity: number | string;
  received_quantity: number | string;
  remaining_quantity?: number | string;
  unit_price: number | string;
}

export interface PurchaseOrder {
  purchase_order_id: number;
  po_number: string;
  status: string;
  supplier_id?: number;
  supplier_name?: string;
  warehouse_id: number;
  warehouse_code?: string;
  order_date?: string;
  lines: PurchaseLine[];
}

export interface ProductionOrder {
  production_order_id: number;
  production_number: string;
  status: string;
  planned_quantity: number | string;
  produced_quantity: number | string;
  remaining_quantity?: number | string;
  product_id: number;
  sku?: string;
  product_name?: string;
  warehouse_id: number;
  warehouse_code?: string;
  sales_order_id?: number | null;
}

export interface BomRequirement {
  material_id: number;
  material_sku: string;
  material_name: string;
  required_quantity: number | string;
}

export interface Movement {
  movement_id: number;
  movement_time: string;
  warehouse_code?: string;
  sku?: string;
  product_name?: string;
  movement_type: string;
  quantity: number | string;
  reference_table?: string | null;
  reference_id?: number | null;
  notes?: string | null;
}

export interface AuditRow {
  audit_id: number;
  table_name: string;
  operation: string;
  row_identifier?: string | null;
  changed_at: string;
  changed_by?: string;
}

export interface DashboardSummary {
  products_count?: number;
  inventory_rows?: number;
  low_stock_count?: number;
  open_sales_orders?: number;
  open_purchase_orders?: number;
  open_production_orders?: number;
  movements_count?: number;
  audit_count?: number;
  recent_movements?: Movement[];
  recent_audit?: AuditRow[];
}

export interface StockSnap {
  available: number;
  on_hand: number;
}

/** Envelope returned by every backend action endpoint. */
export interface ActionResult {
  success: boolean;
  message: string;
  error_category?: string;
  rolled_back?: boolean;
  /** Null on a failed atomic scenario: the temporary order was rolled back and
   *  never persisted (see attempted_so_number). */
  sales_order_id?: number | null;
  so_number?: string | null;
  attempted_so_number?: string | null;
  quantity?: number;
  purchase_order_id?: number;
  production_order_id?: number;
  status?: string;
  delivery_id?: number | null;
  delivery_number?: string | null;
  produced_quantity?: number;
  planned_quantity?: number;
  before?: Record<string, StockSnap>;
  after?: Record<string, StockSnap>;
  [key: string]: unknown;
}

export interface CompetitorResult {
  label: string;
  success: boolean;
  message: string;
  error_category?: string;
  rolled_back?: boolean;
  /** Null for a losing competitor: its temporary order rolled back unsaved. */
  sales_order_id?: number | null;
  so_number?: string | null;
  attempted_so_number?: string | null;
  delivery_id?: number | null;
  delivery_number?: string | null;
  quantity?: number;
  before?: Record<string, StockSnap>;
  after?: Record<string, StockSnap>;
  [key: string]: unknown;
}

export interface ConcurrencyResult extends ActionResult {
  results: CompetitorResult[];
  final_available_quantity?: number;
  product_id?: number;
  warehouse_id?: number;
}

export interface Health {
  status: string;
  database: string;
  message?: string;
}
