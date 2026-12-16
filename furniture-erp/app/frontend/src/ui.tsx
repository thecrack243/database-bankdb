import type { ReactNode } from 'react';
import { ApiError } from './api';
import type { ActionResult, Product } from './types';

/* ---------- formatting ---------- */

export function num(v: number | string | null | undefined): number {
  if (v === null || v === undefined || v === '') return 0;
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : 0;
}

/** Compact quantity formatting: 12.600 -> "12.6", 80 -> "80". */
export function fmtQty(v: number | string | null | undefined): string {
  const n = num(v);
  return Number.isInteger(n) ? String(n) : String(Math.round(n * 1000) / 1000);
}

export function fmtMoney(v: number | string | null | undefined): string {
  return `¥${num(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function fmtTime(v: string | null | undefined): string {
  if (!v) return '—';
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString();
}

export function categoryLabel(category?: string): string {
  switch (category) {
    case 'insufficient_stock':
      return 'Insufficient stock';
    case 'serialization_failure':
      return 'Serialization failure';
    case 'validation_error':
    case 'invalid_input':
      return 'Invalid input / state';
    case 'not_found':
      return 'Not found';
    case 'network_error':
      return 'Backend unreachable';
    case 'database_error':
    case 'db_error':
      return 'Database error';
    default:
      return category ?? 'Error';
  }
}

export function productLabel(products: Product[], productId: number | string): string {
  const id = Number(productId);
  const p = products.find((x) => x.product_id === id);
  return p ? `${p.sku} — ${p.product_name}` : `Product #${productId}`;
}

/* ---------- layout primitives ---------- */

export function Panel({
  title,
  step,
  hint,
  actions,
  children,
}: {
  title: string;
  step?: string;
  hint?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="panel">
      <header className="panel-head">
        <div className="panel-title">
          {step ? <span className="step-chip">{step}</span> : null}
          <h2>{title}</h2>
        </div>
        {actions ? <div className="panel-actions">{actions}</div> : null}
      </header>
      {hint ? <p className="panel-hint">{hint}</p> : null}
      {children}
    </section>
  );
}

export function StatusBadge({ status }: { status?: string | null }) {
  const s = (status ?? '—').toUpperCase();
  const tone =
    s === 'DELIVERED' || s === 'RECEIVED' || s === 'COMPLETED'
      ? 'good'
      : s === 'CANCELLED'
        ? 'bad'
        : s === 'CONFIRMED' || s === 'ORDERED' || s === 'IN_PROGRESS' || s === 'PARTIALLY_RECEIVED'
          ? 'warn'
          : 'neutral';
  return <span className={`badge badge-${tone}`}>{s}</span>;
}

export function TypeBadge({ type }: { type?: string | null }) {
  const t = (type ?? '—').toUpperCase();
  const tone = t.includes('PURCHASE') ? 'info' : t.includes('SHIPMENT') ? 'good' : t.includes('PRODUCTION') ? 'warn' : 'neutral';
  return <span className={`badge badge-${tone}`}>{t}</span>;
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

export function Spinner({ label }: { label: string }) {
  return (
    <span className="spinner-wrap" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      {label}
    </span>
  );
}

/* ---------- action result display ---------- */

export type ActionOutcome =
  | { kind: 'success'; result: ActionResult }
  | { kind: 'error'; result: ActionResult }
  | { kind: 'idle' };

export function outcomeFromError(err: unknown): ActionOutcome {
  if (err instanceof ApiError && err.result) return { kind: 'error', result: err.result };
  if (err instanceof ApiError) {
    return {
      kind: 'error',
      result: {
        success: false,
        message: err.message,
        error_category: err.category,
        // Leave rolled_back undefined unless the backend confirmed it: the UI
        // must not claim a rollback for network/unknown failures.
        rolled_back: err.rolledBack,
      },
    };
  }
  return {
    kind: 'error',
    result: { success: false, message: String(err), error_category: 'database_error' },
  };
}

export function StockDeltaTable({
  products,
  result,
}: {
  products: Product[];
  result: ActionResult;
}) {
  const before = result.before ?? {};
  const after = result.after ?? {};
  const ids = Array.from(new Set([...Object.keys(before), ...Object.keys(after)]));
  if (ids.length === 0) return null;
  return (
    <table className="mini-table">
      <thead>
        <tr>
          <th scope="col">Product</th>
          <th scope="col">Available before</th>
          <th scope="col">Available after</th>
          <th scope="col">Change</th>
        </tr>
      </thead>
      <tbody>
        {ids.map((id) => {
          const b = before[id]?.available ?? 0;
          const a = after[id]?.available ?? 0;
          const delta = Math.round((a - b) * 1000) / 1000;
          return (
            <tr key={id}>
              <td>{productLabel(products, id)}</td>
              <td className="num">{fmtQty(b)}</td>
              <td className="num">{fmtQty(a)}</td>
              <td className={`num ${delta > 0 ? 'pos' : delta < 0 ? 'neg' : ''}`}>
                {delta > 0 ? `+${fmtQty(delta)}` : fmtQty(delta)}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function ResultPanel({
  outcome,
  products,
  successTitle = 'Done',
  errorTitle = 'Failed',
}: {
  outcome: ActionOutcome;
  products: Product[];
  successTitle?: string;
  errorTitle?: string;
}) {
  if (outcome.kind === 'idle') return null;
  const r = outcome.result;
  const ok = outcome.kind === 'success';
  // Atomic scenario failure: backend reports sales_order_id null plus the
  // attempted demo order number — that order existed only inside the
  // rolled-back transaction and was never persisted.
  const tempOrderRolledBack =
    r.rolled_back === true &&
    r.sales_order_id === null &&
    typeof r.attempted_so_number === 'string' &&
    r.attempted_so_number.length > 0;
  const rollbackBadge = tempOrderRolledBack
    ? 'Rolled back — temporary order not saved'
    : r.rolled_back === true
      ? 'Rolled back by the database'
      : r.rolled_back === false
        ? 'Committed'
        : null;
  const deliveryLabel = r.delivery_number
    ? String(r.delivery_number)
    : typeof r.delivery_id === 'number'
      ? `#${r.delivery_id}`
      : null;
  return (
    <div className={`result result-${ok ? 'ok' : 'err'}`} role={ok ? 'status' : 'alert'}>
      <div className="result-head">
        <strong>{ok ? successTitle : errorTitle}</strong>
        {!ok && r.error_category ? <span className="badge badge-bad">{categoryLabel(r.error_category)}</span> : null}
        {rollbackBadge ? (
          <span className={`badge ${r.rolled_back ? 'badge-warn' : 'badge-good'}`}>{rollbackBadge}</span>
        ) : null}
        {typeof r.status === 'string' ? <StatusBadge status={r.status} /> : null}
      </div>
      <p className="result-msg">{r.message}</p>
      {tempOrderRolledBack ? (
        <p className="result-msg">
          Attempted order <span className="mono">{String(r.attempted_so_number)}</span>
          {typeof r.quantity === 'number' ? ` (qty ${fmtQty(r.quantity)})` : ''} existed only inside the rolled-back
          transaction — it was not persisted and does not appear in the refreshed sales-order list.
        </p>
      ) : null}
      {ok && deliveryLabel ? (
        <p className="result-msg">
          Delivery <span className="mono">{deliveryLabel}</span> created
          {typeof r.sales_order_id === 'number'
            ? ` — order #${r.sales_order_id}${typeof r.so_number === 'string' && r.so_number ? ` (${r.so_number})` : ''} persisted and committed together with the stock deduction.`
            : '.'}
        </p>
      ) : null}
      <StockDeltaTable products={products} result={r} />
    </div>
  );
}
