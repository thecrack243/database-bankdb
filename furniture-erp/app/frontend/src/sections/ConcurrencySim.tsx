import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import {
  Panel,
  Spinner,
  EmptyState,
  StockDeltaTable,
  categoryLabel,
  fmtQty,
  outcomeFromError,
  type ActionOutcome,
} from '../ui';
import type { CompetitorResult, ConcurrencyResult } from '../types';
import type { SectionProps } from './shared';
import { availableOf } from './shared';

/** One-line persisted-vs-rolled-back detail for a competing order. */
function competitorDetail(r: CompetitorResult): string {
  const parts: string[] = [`Qty ${fmtQty(r.quantity ?? 0)}`];
  if (r.success) {
    if (typeof r.sales_order_id === 'number') {
      parts.push(`order #${r.sales_order_id}${r.so_number ? ` (${r.so_number})` : ''} persisted`);
    }
    if (r.delivery_number) parts.push(`delivery ${r.delivery_number}`);
    else if (typeof r.delivery_id === 'number') parts.push(`delivery #${r.delivery_id}`);
  } else if (r.rolled_back === true && r.sales_order_id === null) {
    parts.push(
      r.attempted_so_number
        ? `temporary order ${r.attempted_so_number} rolled back — not saved, no delivery`
        : 'temporary order rolled back — not saved, no delivery',
    );
  } else if (r.rolled_back === true) {
    parts.push('rolled back by the database — no delivery');
  }
  return parts.join(' · ');
}

export default function ConcurrencySim({ data, refresh }: SectionProps) {
  const finishedGoods = useMemo(() => data.products.filter((p) => p.product_type === 'FINISHED_GOOD'), [data.products]);

  const [productId, setProductId] = useState<number | ''>('');
  const [warehouseId, setWarehouseId] = useState<number | ''>('');
  const [customerA, setCustomerA] = useState<number | ''>('');
  const [customerB, setCustomerB] = useState<number | ''>('');
  const [qtyA, setQtyA] = useState('4');
  const [qtyB, setQtyB] = useState('4');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ConcurrencyResult | null>(null);
  const [errorOutcome, setErrorOutcome] = useState<ActionOutcome>({ kind: 'idle' });

  useEffect(() => {
    if (productId === '' && finishedGoods.length) setProductId(finishedGoods[0].product_id);
    if (warehouseId === '' && data.warehouses.length) setWarehouseId(data.warehouses[0].warehouse_id);
    if (customerA === '' && data.customers.length) setCustomerA(data.customers[0].customer_id);
    if (customerB === '' && data.customers.length) {
      setCustomerB(data.customers.length > 1 ? data.customers[1].customer_id : data.customers[0].customer_id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.warehouses, data.customers, finishedGoods]);

  const available =
    productId && warehouseId ? availableOf(data.inventory, Number(warehouseId), Number(productId)) : null;

  async function handleRun() {
    if (!productId || !warehouseId) return;
    const a = Number(qtyA);
    const b = Number(qtyB);
    if (!Number.isFinite(a) || a <= 0 || !Number.isFinite(b) || b <= 0) {
      setErrorOutcome({
        kind: 'error',
        result: { success: false, message: 'Both quantities must be greater than zero.', error_category: 'validation_error' },
      });
      setResult(null);
      return;
    }
    setBusy(true);
    setResult(null);
    setErrorOutcome({ kind: 'idle' });
    try {
      const res = await api.concurrencyScenario({
        product_id: Number(productId),
        warehouse_id: Number(warehouseId),
        order_a_quantity: a,
        order_b_quantity: b,
        customer_a_id: customerA ? Number(customerA) : undefined,
        customer_b_id: customerB ? Number(customerB) : undefined,
      });
      setResult(res);
    } catch (err) {
      setErrorOutcome(outcomeFromError(err));
    } finally {
      setBusy(false);
      await refresh();
    }
  }

  return (
    <div className="stack">
      <Panel
        step="7"
        title="Concurrent orders competing for common stock"
        hint="Submits two customer orders at the same time, each created and shipped in its own single database transaction. Row locks and the stock check inside ship_sales_order decide the winner: the loser's whole transaction — temporary order included — rolls back, so no orphan order remains and inventory can never go negative."
      >
        <div className="form-grid form-grid-wide">
          <label className="field">
            Product
            <select aria-label="Concurrency product" value={productId} onChange={(e) => setProductId(Number(e.target.value))}>
              {finishedGoods.map((p) => (
                <option key={p.product_id} value={p.product_id}>
                  {p.sku} — {p.product_name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Warehouse
            <select aria-label="Concurrency warehouse" value={warehouseId} onChange={(e) => setWarehouseId(Number(e.target.value))}>
              {data.warehouses.map((w) => (
                <option key={w.warehouse_id} value={w.warehouse_id}>
                  {w.warehouse_code} — {w.warehouse_name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Customer A
            <select aria-label="Customer A" value={customerA} onChange={(e) => setCustomerA(Number(e.target.value))}>
              {data.customers.map((c) => (
                <option key={c.customer_id} value={c.customer_id}>
                  {c.customer_name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Customer B
            <select aria-label="Customer B" value={customerB} onChange={(e) => setCustomerB(Number(e.target.value))}>
              {data.customers.map((c) => (
                <option key={c.customer_id} value={c.customer_id}>
                  {c.customer_name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Order A quantity
            <input aria-label="Order A quantity" type="number" min="0" step="any" value={qtyA} onChange={(e) => setQtyA(e.target.value)} />
          </label>
          <label className="field">
            Order B quantity
            <input aria-label="Order B quantity" type="number" min="0" step="any" value={qtyB} onChange={(e) => setQtyB(e.target.value)} />
          </label>
        </div>

        <p className="hint-inline">
          {available !== null ? (
            <>
              Available now: <span className="strong">{fmtQty(available)}</span>. For a clear race, make A + B exceed available stock
              (defaults 4 + 4 work while at least 5 are available).
            </>
          ) : (
            'No inventory row for the selected product/warehouse.'
          )}
        </p>

        <div className="action-row">
          <button type="button" className="btn-primary" disabled={busy || !productId || !warehouseId} onClick={handleRun}>
            {busy ? <Spinner label="Running both orders concurrently…" /> : 'Run concurrent orders'}
          </button>
        </div>

        {errorOutcome.kind === 'error' ? (
          <div className="result result-err" role="alert">
            <strong>Concurrency run failed</strong>
            <p className="result-msg">{errorOutcome.result.message}</p>
          </div>
        ) : null}

        {result ? (
          <>
            <div className={`result ${result.success ? 'result-ok' : 'result-err'}`} role="status">
              <div className="result-head">
                <strong>Run outcome</strong>
                {typeof result.final_available_quantity === 'number' ? (
                  <span className="badge badge-info">Final available: {fmtQty(result.final_available_quantity)}</span>
                ) : null}
                {(() => {
                  const rolledBackCount = result.results.filter((x) => !x.success && x.rolled_back === true).length;
                  if (rolledBackCount === 0) return null;
                  return (
                    <span className="badge badge-warn">
                      {rolledBackCount >= 2 ? 'Both orders rolled back' : 'Losing order rolled back'}
                    </span>
                  );
                })()}
              </div>
              <p className="result-msg">{result.message}</p>
            </div>
            <div className="grid-2">
              {result.results.map((r) => (
                <div key={r.label} className={`competitor competitor-${r.success ? 'win' : 'lose'}`}>
                  <div className="result-head">
                    <strong>{r.label}</strong>
                    <span className={`badge ${r.success ? 'badge-good' : 'badge-bad'}`}>
                      {r.success ? 'SHIPPED' : 'FAILED'}
                    </span>
                    {r.error_category ? <span className="badge badge-neutral">{categoryLabel(r.error_category)}</span> : null}
                    {typeof r.rolled_back === 'boolean' ? (
                      <span className={`badge ${r.rolled_back ? 'badge-warn' : 'badge-good'}`}>
                        {r.rolled_back
                          ? r.sales_order_id === null
                            ? 'Rolled back — order not saved'
                            : 'Rolled back'
                          : 'Committed'}
                      </span>
                    ) : null}
                  </div>
                  <p className="result-msg">{r.message}</p>
                  <p className="hint-inline">
                    {competitorDetail(r)}
                  </p>
                  {r.before || r.after ? <StockDeltaTable products={data.products} result={r} /> : null}
                  {!r.success && r.rolled_back === true && r.sales_order_id === null ? (
                    <p className="hint-inline">
                      This competitor&apos;s temporary order is absent from the refreshed sales-order list — only committed
                      orders persist.
                    </p>
                  ) : null}
                </div>
              ))}
            </div>
          </>
        ) : (
          !busy && <EmptyState>No run yet. Choose quantities that overlap on scarce stock, then run both orders.</EmptyState>
        )}
      </Panel>
    </div>
  );
}
