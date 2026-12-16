/**
 * API client for the FURNI-BASE backend.
 *
 * The browser only talks to the backend API (never to PostgreSQL). All stock,
 * BOM, locking, and rollback behaviour lives in the database procedures; this
 * client only sends requests and normalizes success/error envelopes so the UI
 * can show loading, success, failure, and rollback states consistently.
 */
import type {
  ActionResult,
  AuditRow,
  BomRequirement,
  ConcurrencyResult,
  Customer,
  DashboardSummary,
  Health,
  InventoryRow,
  Movement,
  Product,
  ProductionOrder,
  PurchaseOrder,
  SalesOrder,
  Warehouse,
} from './types';

const BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '');

export const apiBaseLabel = BASE || 'same origin (dev proxy)';

export class ApiError extends Error {
  status?: number;
  category: string;
  rolledBack?: boolean;
  /** Full response body when the backend returned one (keeps before/after). */
  result?: ActionResult;

  constructor(message: string, opts: { status?: number; category?: string; rolledBack?: boolean; result?: ActionResult } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = opts.status;
    this.category = opts.category ?? 'network_error';
    this.rolledBack = opts.rolledBack;
    this.result = opts.result;
  }
}

function parseBody(text: string): unknown {
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function bodyMessage(body: unknown): string | undefined {
  if (body && typeof body === 'object') {
    const b = body as Record<string, unknown>;
    if (typeof b.message === 'string') return b.message;
    if (typeof b.detail === 'string') return b.detail;
    if (Array.isArray(b.detail)) {
      return b.detail
        .map((d) => (d && typeof d === 'object' ? String((d as Record<string, unknown>).msg ?? JSON.stringify(d)) : String(d)))
        .join('; ');
    }
  }
  return undefined;
}

const CATEGORY_ALIASES: Record<string, string> = {
  invalid_input: 'validation_error',
  db_error: 'database_error',
};

function normalizeCategory(category?: string): string | undefined {
  if (!category) return undefined;
  return CATEGORY_ALIASES[category] ?? category;
}

/**
 * Normalize a response body into the canonical flat action envelope
 * ({success, message, error_category, rolled_back, before, after, ...}).
 *
 * The canonical backend (app/backend/main.py) already returns this flat shape.
 * The alternate backend documented in app/backend/API_CONTRACT.md wraps fields
 * as {success, message, data: {...}, error: {category, rolled_back}}; those are
 * flattened here so the UI consumes exactly one canonical shape. Bodies that
 * are not action envelopes (plain lists/objects) return undefined.
 */
function normalizeEnvelope(body: unknown): ActionResult | undefined {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return undefined;
  const b = body as Record<string, unknown>;
  if (!('success' in b)) return undefined;
  const err = b.error && typeof b.error === 'object' && !Array.isArray(b.error)
    ? (b.error as Record<string, unknown>)
    : undefined;
  const dataObj = b.data && typeof b.data === 'object' && !Array.isArray(b.data)
    ? (b.data as Record<string, unknown>)
    : undefined;
  if (!err && !dataObj) {
    const flat = b as unknown as ActionResult;
    return { ...flat, error_category: normalizeCategory(flat.error_category) };
  }
  return {
    ...(dataObj ?? {}),
    success: Boolean(b.success),
    message:
      typeof b.message === 'string'
        ? b.message
        : typeof err?.message === 'string'
          ? err.message
          : '',
    error_category: normalizeCategory(typeof err?.category === 'string' ? err.category : undefined),
    rolled_back:
      typeof err?.rolled_back === 'boolean'
        ? err.rolled_back
        : typeof dataObj?.rolled_back === 'boolean'
          ? (dataObj.rolled_back as boolean)
          : undefined,
  } as ActionResult;
}

/** Unwrap list payloads tolerant to {data|items|results: [...]} envelopes. */
function unwrapList<T>(body: unknown): T[] {
  if (Array.isArray(body)) return body as T[];
  if (body && typeof body === 'object') {
    const b = body as Record<string, unknown>;
    for (const key of ['data', 'items', 'results', 'rows']) {
      if (Array.isArray(b[key])) return b[key] as T[];
    }
  }
  return [];
}

async function request<T>(path: string, init: RequestInit = {}, timeoutMs = 20000): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      ...init,
      signal: controller.signal,
      headers: { 'Content-Type': 'application/json', ...(init.headers ?? {}) },
    });
  } catch (err) {
    const aborted = err instanceof DOMException && err.name === 'AbortError';
    throw new ApiError(
      aborted
        ? `Request timed out: ${path}`
        : `Cannot reach the backend API at "${BASE || 'same origin'}". Is the backend running? (${path})`,
      { category: 'network_error' },
    );
  } finally {
    clearTimeout(timer);
  }

  const body = parseBody(await response.text());
  const envelope = normalizeEnvelope(body);

  if (!response.ok || envelope?.success === false) {
    const message = bodyMessage(body) ?? `Request failed (${response.status}): ${path}`;
    const statusFallback =
      response.status === 404
        ? 'not_found'
        : response.status === 400 || response.status === 422
          ? 'validation_error'
          : 'database_error';
    throw new ApiError(message, {
      status: response.status,
      category: envelope?.error_category ?? statusFallback,
      rolledBack: envelope?.rolled_back,
      result: envelope,
    });
  }
  return (envelope ?? body) as T;
}

const get = <T>(path: string) => request<T>(path, { method: 'GET' });
const post = <T>(path: string, payload: unknown) =>
  request<T>(path, { method: 'POST', body: JSON.stringify(payload) });

export const api = {
  async health(): Promise<Health> {
    try {
      const h = await get<Health & { database_connected?: boolean }>('/health');
      if (typeof h.database === 'string') return h;
      return { status: h.status ?? 'ok', database: h.database_connected ? 'connected' : 'disconnected' };
    } catch (err) {
      // Alternate backend exposes /api/health with database_connected instead.
      if (err instanceof ApiError && err.status === 404) {
        try {
          const h2 = await get<{ status?: string; database?: string; database_connected?: boolean }>('/api/health');
          return {
            status: h2.status ?? 'ok',
            database: h2.database ?? (h2.database_connected ? 'connected' : 'disconnected'),
          };
        } catch {
          return { status: 'error', database: 'disconnected', message: err.message };
        }
      }
      if (err instanceof ApiError) return { status: 'error', database: 'disconnected', message: err.message };
      return { status: 'error', database: 'disconnected', message: 'Backend unreachable' };
    }
  },

  async dashboard(): Promise<DashboardSummary> {
    return get<DashboardSummary>('/api/dashboard');
  },
  async products(): Promise<Product[]> {
    return unwrapList<Product>(await get<unknown>('/api/products'));
  },
  async bomRequirements(productId: number, quantity: number): Promise<BomRequirement[]> {
    return unwrapList<BomRequirement>(
      await get<unknown>(`/api/products/${productId}/bom-requirements?quantity=${encodeURIComponent(String(quantity))}`),
    );
  },
  async inventory(params: { warehouseId?: number; productType?: string } = {}): Promise<InventoryRow[]> {
    const qs = new URLSearchParams();
    if (params.warehouseId) qs.set('warehouse_id', String(params.warehouseId));
    if (params.productType) qs.set('product_type', params.productType);
    const suffix = qs.toString() ? `?${qs}` : '';
    return unwrapList<InventoryRow>(await get<unknown>(`/api/inventory${suffix}`));
  },
  async warehouses(): Promise<Warehouse[]> {
    return unwrapList<Warehouse>(await get<unknown>('/api/warehouses'));
  },
  async customers(): Promise<Customer[]> {
    return unwrapList<Customer>(await get<unknown>('/api/customers'));
  },
  async salesOrders(): Promise<SalesOrder[]> {
    const orders = unwrapList<SalesOrder>(await get<unknown>('/api/sales-orders'));
    return orders.map((o) => ({ ...o, lines: o.lines ?? [] }));
  },
  async purchaseOrders(): Promise<PurchaseOrder[]> {
    const orders = unwrapList<PurchaseOrder>(await get<unknown>('/api/purchase-orders'));
    return orders.map((o) => ({ ...o, lines: o.lines ?? [] }));
  },
  async productionOrders(): Promise<ProductionOrder[]> {
    return unwrapList<ProductionOrder>(await get<unknown>('/api/production-orders'));
  },
  async movements(limit = 100, movementType?: string): Promise<Movement[]> {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (movementType) qs.set('movement_type', movementType);
    return unwrapList<Movement>(await get<unknown>(`/api/inventory-movements?${qs}`));
  },
  async audit(limit = 100, tableName?: string): Promise<AuditRow[]> {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (tableName) qs.set('table_name', tableName);
    return unwrapList<AuditRow>(await get<unknown>(`/api/audit-log?${qs}`));
  },

  // --- Actions (PostgreSQL procedures are the source of truth) ---

  shipSalesOrder(salesOrderId: number): Promise<ActionResult> {
    return post<ActionResult>('/api/actions/ship-sales-order', { sales_order_id: salesOrderId });
  },
  receivePurchaseOrder(
    purchaseOrderId: number,
    items: { purchase_order_line_id: number; quantity: number }[],
    receivedBy = 'warehouse-user',
  ): Promise<ActionResult> {
    return post<ActionResult>('/api/actions/receive-purchase-order', {
      purchase_order_id: purchaseOrderId,
      received_by: receivedBy,
      items,
    });
  },
  issueProductionMaterials(productionOrderId: number): Promise<ActionResult> {
    return post<ActionResult>('/api/actions/issue-production-materials', {
      production_order_id: productionOrderId,
    });
  },
  completeProduction(productionOrderId: number, quantity: number): Promise<ActionResult> {
    return post<ActionResult>('/api/actions/complete-production', {
      production_order_id: productionOrderId,
      quantity,
    });
  },
  createSalesOrder(payload: {
    customer_id: number;
    warehouse_id: number;
    lines: { product_id: number; quantity: number }[];
  }): Promise<ActionResult> {
    return post<ActionResult>('/api/sales-orders', payload);
  },
  insufficientStockScenario(payload: { product_id: number; warehouse_id: number; quantity: number; customer_id?: number }): Promise<ActionResult> {
    return post<ActionResult>('/api/scenarios/insufficient-stock', payload);
  },
  concurrencyScenario(payload: {
    product_id: number;
    warehouse_id: number;
    order_a_quantity: number;
    order_b_quantity: number;
    customer_a_id?: number;
    customer_b_id?: number;
  }): Promise<ConcurrencyResult> {
    return post<ConcurrencyResult>('/api/scenarios/concurrency', payload);
  },
};
