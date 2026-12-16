import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { Panel, ResultPanel, Spinner, StatusBadge, EmptyState, fmtMoney, fmtQty, num, outcomeFromError, type ActionOutcome } from '../ui';
import type { SectionProps } from './shared';

export default function ProcurementSim({ data, refresh }: SectionProps) {
  const [selectedId, setSelectedId] = useState<number | ''>('');
  const [receivedBy, setReceivedBy] = useState('warehouse-user');
  const [quantities, setQuantities] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<ActionOutcome>({ kind: 'idle' });

  const selected = data.purchaseOrders.find((o) => o.purchase_order_id === selectedId);

  useEffect(() => {
    if (selected) {
      const seeded: Record<number, string> = {};
      for (const line of selected.lines) {
        const remaining = line.remaining_quantity !== undefined ? num(line.remaining_quantity) : num(line.ordered_quantity) - num(line.received_quantity);
        seeded[line.purchase_order_line_id] = String(remaining);
      }
      setQuantities(seeded);
    }
    // Note: do not clear the outcome here — this effect also runs on the
    // refresh that follows a successful receipt, and the success banner
    // must survive that refresh. Clearing happens on selection change below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, data.purchaseOrders]);

  useEffect(() => {
    setOutcome({ kind: 'idle' });
  }, [selectedId]);

  useEffect(() => {
    if (selectedId === '' && data.purchaseOrders.length > 0) setSelectedId(data.purchaseOrders[0].purchase_order_id);
  }, [data.purchaseOrders, selectedId]);

  const items = useMemo(() => {
    if (!selected) return [];
    return selected.lines
      .map((l) => ({ purchase_order_line_id: l.purchase_order_line_id, quantity: Number(quantities[l.purchase_order_line_id] ?? 0) }))
      .filter((i) => Number.isFinite(i.quantity) && i.quantity > 0);
  }, [selected, quantities]);

  const orderValue = selected
    ? selected.lines.reduce((sum, l) => sum + (num(l.ordered_quantity) - num(l.received_quantity)) * num(l.unit_price), 0)
    : 0;

  async function handleReceive() {
    if (!selected || items.length === 0) {
      setOutcome({
        kind: 'error',
        result: { success: false, message: 'Enter a quantity greater than zero on at least one line.', error_category: 'validation_error' },
      });
      return;
    }
    setBusy(true);
    setOutcome({ kind: 'idle' });
    try {
      const result = await api.receivePurchaseOrder(selected.purchase_order_id, items, receivedBy.trim() || 'warehouse-user');
      setOutcome({ kind: 'success', result });
    } catch (err) {
      setOutcome(outcomeFromError(err));
    } finally {
      setBusy(false);
      await refresh();
    }
  }

  const fullyReceived = selected?.status === 'RECEIVED';

  return (
    <Panel
      step="4"
      title="Purchase-order receipt"
      hint="Calls receive_purchase_order: creates a goods receipt, updates received quantities and PO status, and increases inventory — atomically. Quantities are pre-filled with each line's remaining quantity; edit them before receiving."
    >
      <div className="form-grid">
        <label className="field">
          Purchase order
          <select
            aria-label="Purchase order to receive"
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value ? Number(e.target.value) : '')}
          >
            <option value="">Select a purchase order…</option>
            {data.purchaseOrders.map((o) => (
              <option key={o.purchase_order_id} value={o.purchase_order_id}>
                {o.po_number} — {o.supplier_name ?? `Supplier #${o.supplier_id}`} — {o.status}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          Received by
          <input aria-label="Received by" type="text" value={receivedBy} onChange={(e) => setReceivedBy(e.target.value)} />
        </label>
      </div>

      {selected ? (
        <>
          <div className="meta-row">
            <StatusBadge status={selected.status} />
            <span>{selected.po_number}</span>
            <span>Supplier {selected.supplier_name ?? selected.supplier_id}</span>
            <span>Warehouse {selected.warehouse_code ?? selected.warehouse_id}</span>
            <span className="strong">Remaining value {fmtMoney(orderValue)}</span>
          </div>
          {selected.lines.length === 0 ? (
            <EmptyState>This purchase order has no lines.</EmptyState>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Product</th>
                    <th scope="col" className="num-th">Ordered</th>
                    <th scope="col" className="num-th">Received</th>
                    <th scope="col" className="num-th">Remaining</th>
                    <th scope="col" className="num-th">Unit price</th>
                    <th scope="col">Receive qty</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.lines.map((l) => {
                    const remaining =
                      l.remaining_quantity !== undefined ? num(l.remaining_quantity) : num(l.ordered_quantity) - num(l.received_quantity);
                    return (
                      <tr key={l.purchase_order_line_id}>
                        <td>
                          <span className="mono">{l.sku}</span> {l.product_name}
                        </td>
                        <td className="num">{fmtQty(l.ordered_quantity)}</td>
                        <td className="num">{fmtQty(l.received_quantity)}</td>
                        <td className="num strong">{fmtQty(remaining)}</td>
                        <td className="num">{fmtMoney(l.unit_price)}</td>
                        <td>
                          <input
                            aria-label={`Receive quantity for ${l.sku ?? l.product_name ?? l.purchase_order_line_id}`}
                            type="number"
                            min="0"
                            step="any"
                            className="qty-input"
                            disabled={fullyReceived || remaining <= 0}
                            value={quantities[l.purchase_order_line_id] ?? ''}
                            onChange={(e) =>
                              setQuantities((q) => ({ ...q, [l.purchase_order_line_id]: e.target.value }))
                            }
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : (
        <EmptyState>No purchase orders loaded. Check the backend connection / Refresh.</EmptyState>
      )}

      <div className="action-row">
        <button type="button" className="btn-primary" disabled={!selected || fullyReceived || busy} onClick={handleReceive}>
          {busy ? <Spinner label="Receiving…" /> : 'Receive purchase order'}
        </button>
        {fullyReceived ? <span className="hint-inline">This order is fully RECEIVED.</span> : null}
      </div>
      <ResultPanel outcome={outcome} products={data.products} successTitle="Receipt posted" errorTitle="Receipt failed" />
    </Panel>
  );
}
