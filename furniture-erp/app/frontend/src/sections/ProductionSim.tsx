import { useEffect, useState } from 'react';
import { api, ApiError } from '../api';
import {
  Panel,
  ResultPanel,
  Spinner,
  StatusBadge,
  EmptyState,
  fmtQty,
  num,
  outcomeFromError,
  type ActionOutcome,
} from '../ui';
import type { BomRequirement } from '../types';
import type { SectionProps } from './shared';
import { availableOf } from './shared';

export default function ProductionSim({ data, refresh }: SectionProps) {
  const [selectedId, setSelectedId] = useState<number | ''>('');
  const [bom, setBom] = useState<BomRequirement[]>([]);
  const [bomError, setBomError] = useState<string | null>(null);
  const [bomLoading, setBomLoading] = useState(false);
  const [completeQty, setCompleteQty] = useState('1');
  const [busy, setBusy] = useState<string | null>(null);
  const [issueOutcome, setIssueOutcome] = useState<ActionOutcome>({ kind: 'idle' });
  const [completeOutcome, setCompleteOutcome] = useState<ActionOutcome>({ kind: 'idle' });

  const selected = data.productionOrders.find((o) => o.production_order_id === selectedId);
  const remaining = selected
    ? selected.remaining_quantity !== undefined
      ? num(selected.remaining_quantity)
      : num(selected.planned_quantity) - num(selected.produced_quantity)
    : 0;
  const closed = !!selected && (selected.status === 'COMPLETED' || selected.status === 'CANCELLED');
  const alreadyIssued = !!selected && selected.status === 'IN_PROGRESS';

  useEffect(() => {
    if (selectedId === '' && data.productionOrders.length > 0) setSelectedId(data.productionOrders[0].production_order_id);
  }, [data.productionOrders, selectedId]);

  useEffect(() => {
    if (selectedId !== '') {
      const order = data.productionOrders.find((o) => o.production_order_id === selectedId);
      if (order) {
        const rem =
          order.remaining_quantity !== undefined
            ? num(order.remaining_quantity)
            : num(order.planned_quantity) - num(order.produced_quantity);
        setCompleteQty(rem > 0 ? String(rem) : '');
      }
    }
    // Only re-seed when the user picks a different order.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  // Load recursive BOM requirements whenever the selected order changes.
  useEffect(() => {
    if (!selected) {
      setBom([]);
      return;
    }
    let cancelled = false;
    setBomLoading(true);
    setBomError(null);
    api
      .bomRequirements(selected.product_id, num(selected.planned_quantity) || 1)
      .then((rows) => {
        if (!cancelled) setBom(rows);
      })
      .catch((err: unknown) => {
        if (!cancelled) setBomError(err instanceof ApiError ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setBomLoading(false);
      });
    setIssueOutcome({ kind: 'idle' });
    setCompleteOutcome({ kind: 'idle' });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  async function handleIssue() {
    if (!selected) return;
    setBusy('issue');
    setIssueOutcome({ kind: 'idle' });
    try {
      const result = await api.issueProductionMaterials(selected.production_order_id);
      setIssueOutcome({ kind: 'success', result });
    } catch (err) {
      setIssueOutcome(outcomeFromError(err));
    } finally {
      setBusy(null);
      await refresh();
    }
  }

  async function handleComplete() {
    if (!selected) return;
    const qty = Number(completeQty);
    if (!Number.isFinite(qty) || qty <= 0) {
      setCompleteOutcome({
        kind: 'error',
        result: { success: false, message: 'Enter a completion quantity greater than zero.', error_category: 'validation_error' },
      });
      return;
    }
    setBusy('complete');
    setCompleteOutcome({ kind: 'idle' });
    try {
      const result = await api.completeProduction(selected.production_order_id, qty);
      setCompleteOutcome({ kind: 'success', result });
    } catch (err) {
      setCompleteOutcome(outcomeFromError(err));
    } finally {
      setBusy(null);
      await refresh();
    }
  }

  return (
    <div className="stack">
      <Panel
        step="5"
        title="Production material issue (recursive BOM)"
        hint="The database explodes the multi-level BOM with a recursive CTE (get_bom_requirements), locks raw-material rows in product order, checks availability, then deducts stock and records material issues."
      >
        <label className="field field-short">
          Production order
          <select
            aria-label="Production order"
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value ? Number(e.target.value) : '')}
          >
            <option value="">Select a production order…</option>
            {data.productionOrders.map((o) => (
              <option key={o.production_order_id} value={o.production_order_id}>
                {o.production_number} — {o.product_name ?? o.sku ?? `Product #${o.product_id}`} — {o.status}
              </option>
            ))}
          </select>
        </label>

        {selected ? (
          <>
            <div className="meta-row">
              <StatusBadge status={selected.status} />
              <span className="mono">{selected.sku}</span>
              <span>{selected.product_name}</span>
              <span>Planned {fmtQty(selected.planned_quantity)}</span>
              <span>Produced {fmtQty(selected.produced_quantity)}</span>
              <span className="strong">Remaining {fmtQty(remaining)}</span>
              <span>Warehouse {selected.warehouse_code ?? selected.warehouse_id}</span>
            </div>

            {bomLoading ? (
              <Spinner label="Loading BOM requirements…" />
            ) : bomError ? (
              <EmptyState>BOM lookup failed: {bomError}</EmptyState>
            ) : bom.length === 0 ? (
              <EmptyState>No raw-material requirements for this product.</EmptyState>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Required material (recursive BOM)</th>
                      <th scope="col" className="num-th">Required</th>
                      <th scope="col" className="num-th">Available now</th>
                      <th scope="col">Coverage</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bom.map((b) => {
                      const available = availableOf(data.inventory, selected.warehouse_id, b.material_id);
                      const required = num(b.required_quantity);
                      const short = available !== null && available < required;
                      return (
                        <tr key={b.material_id}>
                          <td>
                            <span className="mono">{b.material_sku}</span> {b.material_name}
                          </td>
                          <td className="num">{fmtQty(b.required_quantity)}</td>
                          <td className="num">{available === null ? '—' : fmtQty(available)}</td>
                          <td>
                            {available === null ? (
                              <span className="badge badge-neutral">NO ROW</span>
                            ) : short ? (
                              <span className="badge badge-bad">SHORT</span>
                            ) : (
                              <span className="badge badge-good">COVERED</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            <div className="action-row">
              <button type="button" className="btn-primary" disabled={closed || alreadyIssued || busy !== null} onClick={handleIssue}>
                {busy === 'issue' ? <Spinner label="Issuing materials…" /> : 'Issue materials for production'}
              </button>
              {closed ? <span className="hint-inline">This production order is {selected.status}.</span> : null}
              {alreadyIssued ? (
                <span className="hint-inline">Materials have already been issued for this order (status IN_PROGRESS).</span>
              ) : null}
            </div>
            <ResultPanel outcome={issueOutcome} products={data.products} successTitle="Materials issued" errorTitle="Issue failed" />
          </>
        ) : (
          <EmptyState>No production orders loaded. Check the backend connection / Refresh.</EmptyState>
        )}
      </Panel>

      <Panel
        step="6"
        title="Complete production"
        hint="Calls complete_production: records finished output, adds stock to the production warehouse, and advances the order status — atomically."
      >
        {selected ? (
          <>
            <label className="field field-short">
              Completion quantity (remaining: {fmtQty(remaining)})
              <input
                aria-label="Completion quantity"
                type="number"
                min="0"
                step="any"
                value={completeQty}
                onChange={(e) => setCompleteQty(e.target.value)}
              />
            </label>
            <div className="action-row">
              <button type="button" className="btn-primary" disabled={closed || busy !== null} onClick={handleComplete}>
                {busy === 'complete' ? <Spinner label="Completing…" /> : 'Complete production'}
              </button>
              {closed ? <span className="hint-inline">This production order is {selected.status}.</span> : null}
            </div>
          </>
        ) : (
          <EmptyState>Select a production order above first.</EmptyState>
        )}
        <ResultPanel outcome={completeOutcome} products={data.products} successTitle="Production completed" errorTitle="Completion failed" />
      </Panel>
    </div>
  );
}
