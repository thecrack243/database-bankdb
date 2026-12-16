import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import {
  Panel,
  ResultPanel,
  Spinner,
  StatusBadge,
  EmptyState,
  fmtMoney,
  fmtQty,
  num,
  outcomeFromError,
  type ActionOutcome,
} from '../ui';
import type { SectionProps } from './shared';
import { availableOf } from './shared';

export default function SalesSim({ data, refresh }: SectionProps) {
  const finishedGoods = useMemo(() => data.products.filter((p) => p.product_type === 'FINISHED_GOOD'), [data.products]);
  const shippable = data.salesOrders.filter((o) => o.status !== 'DELIVERED' && o.status !== 'CANCELLED');

  const [selectedId, setSelectedId] = useState<number | ''>('');
  const [createCustomer, setCreateCustomer] = useState<number | ''>('');
  const [createWarehouse, setCreateWarehouse] = useState<number | ''>('');
  const [createProduct, setCreateProduct] = useState<number | ''>('');
  const [createQty, setCreateQty] = useState('1');
  const [failProduct, setFailProduct] = useState<number | ''>('');
  const [failWarehouse, setFailWarehouse] = useState<number | ''>('');
  const [failQty, setFailQty] = useState('999');
  const [failCustomer, setFailCustomer] = useState<number | ''>('');

  const [busy, setBusy] = useState<string | null>(null);
  const [shipOutcome, setShipOutcome] = useState<ActionOutcome>({ kind: 'idle' });
  const [createOutcome, setCreateOutcome] = useState<ActionOutcome>({ kind: 'idle' });
  const [failOutcome, setFailOutcome] = useState<ActionOutcome>({ kind: 'idle' });

  useEffect(() => {
    if (selectedId === '' && shippable.length > 0) setSelectedId(shippable[0].sales_order_id);
    if (selectedId !== '' && !data.salesOrders.some((o) => o.sales_order_id === selectedId) && shippable.length > 0) {
      setSelectedId(shippable[0].sales_order_id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.salesOrders]);

  useEffect(() => {
    if (createCustomer === '' && data.customers.length) setCreateCustomer(data.customers[0].customer_id);
    if (createWarehouse === '' && data.warehouses.length) setCreateWarehouse(data.warehouses[0].warehouse_id);
    if (createProduct === '' && finishedGoods.length) setCreateProduct(finishedGoods[0].product_id);
    if (failProduct === '' && finishedGoods.length) setFailProduct(finishedGoods[0].product_id);
    if (failWarehouse === '' && data.warehouses.length) setFailWarehouse(data.warehouses[0].warehouse_id);
    if (failCustomer === '' && data.customers.length) setFailCustomer(data.customers[0].customer_id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.customers, data.warehouses, finishedGoods]);

  const selected = data.salesOrders.find((o) => o.sales_order_id === selectedId);
  const canShip = !!selected && selected.status !== 'DELIVERED' && selected.status !== 'CANCELLED';

  async function handleShip() {
    if (!selected) return;
    setBusy('ship');
    setShipOutcome({ kind: 'idle' });
    try {
      const result = await api.shipSalesOrder(selected.sales_order_id);
      setShipOutcome({ kind: 'success', result });
    } catch (err) {
      setShipOutcome(outcomeFromError(err));
    } finally {
      setBusy(null);
      await refresh();
    }
  }

  async function handleCreateAndShip() {
    if (!createCustomer || !createWarehouse || !createProduct) return;
    const qty = Number(createQty);
    if (!Number.isFinite(qty) || qty <= 0) {
      setCreateOutcome({
        kind: 'error',
        result: { success: false, message: 'Enter a quantity greater than zero.', error_category: 'validation_error' },
      });
      return;
    }
    setBusy('create');
    setCreateOutcome({ kind: 'idle' });
    let createdId: number | undefined;
    try {
      const created = await api.createSalesOrder({
        customer_id: Number(createCustomer),
        warehouse_id: Number(createWarehouse),
        lines: [{ product_id: Number(createProduct), quantity: qty }],
      });
      createdId = Number(created.sales_order_id);
      const shipped = await api.shipSalesOrder(createdId);
      setCreateOutcome({
        kind: 'success',
        result: { ...shipped, message: `Order #${createdId} created and shipped. ${shipped.message}` },
      });
    } catch (err) {
      const base = outcomeFromError(err);
      // This panel is two separate transactions: if creation succeeded but
      // shipment failed, the order WAS persisted and remains CONFIRMED. Say so
      // explicitly instead of implying a full rollback.
      if (base.kind === 'error' && createdId !== undefined) {
        setCreateOutcome({
          kind: 'error',
          result: {
            ...base.result,
            sales_order_id: createdId,
            message:
              `Order #${createdId} was created and saved (CONFIRMED) in step 1, but its shipment in step 2 failed and rolled back — ` +
              `no delivery was created and no stock was deducted. The saved order remains in the sales-order list. ${base.result.message}`,
          },
        });
      } else {
        setCreateOutcome(base);
      }
    } finally {
      setBusy(null);
      await refresh();
    }
  }

  async function handleInsufficient() {
    if (!failProduct || !failWarehouse) return;
    const qty = Number(failQty);
    if (!Number.isFinite(qty) || qty <= 0) {
      setFailOutcome({
        kind: 'error',
        result: { success: false, message: 'Enter a quantity greater than zero.', error_category: 'validation_error' },
      });
      return;
    }
    setBusy('fail');
    setFailOutcome({ kind: 'idle' });
    try {
      const result = await api.insufficientStockScenario({
        product_id: Number(failProduct),
        warehouse_id: Number(failWarehouse),
        quantity: qty,
        customer_id: failCustomer ? Number(failCustomer) : undefined,
      });
      setFailOutcome({ kind: 'success', result });
    } catch (err) {
      setFailOutcome(outcomeFromError(err));
    } finally {
      setBusy(null);
      await refresh();
    }
  }

  const failAvailable =
    failProduct && failWarehouse ? availableOf(data.inventory, Number(failWarehouse), Number(failProduct)) : null;

  return (
    <div className="stack">
      <div className="grid-2">
        <Panel
          step="2"
          title="Ship an existing sales order"
          hint="Calls ship_sales_order: checks finished-goods availability, creates a delivery, deducts stock, marks the order DELIVERED — all in one transaction."
        >
          <label className="field">
            Sales order
            <select
              aria-label="Sales order to ship"
              value={selectedId}
              onChange={(e) => {
                setSelectedId(e.target.value ? Number(e.target.value) : '');
                setShipOutcome({ kind: 'idle' });
              }}
            >
              <option value="">Select an order…</option>
              {data.salesOrders.map((o) => (
                <option key={o.sales_order_id} value={o.sales_order_id}>
                  {o.so_number} — {o.customer_name ?? `Customer #${o.customer_id}`} — {o.status}
                </option>
              ))}
            </select>
          </label>

          {selected ? (
            <>
              <div className="meta-row">
                <StatusBadge status={selected.status} />
                <span>{selected.so_number}</span>
                <span>Warehouse {selected.warehouse_code ?? selected.warehouse_id}</span>
                <span className="strong">Total {fmtMoney(selected.total)}</span>
              </div>
              <table className="mini-table">
                <thead>
                  <tr>
                    <th scope="col">Product</th>
                    <th scope="col" className="num-th">Qty</th>
                    <th scope="col" className="num-th">Unit price</th>
                    <th scope="col" className="num-th">Line total</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.lines.map((l) => (
                    <tr key={l.sales_order_line_id}>
                      <td>
                        <span className="mono">{l.sku}</span> {l.product_name}
                      </td>
                      <td className="num">{fmtQty(l.quantity)}</td>
                      <td className="num">{fmtMoney(l.unit_price)}</td>
                      <td className="num">{fmtMoney(l.line_total ?? num(l.quantity) * num(l.unit_price))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : (
            <EmptyState>No sales orders loaded. Check the backend connection / Refresh.</EmptyState>
          )}

          <div className="action-row">
            <button type="button" className="btn-primary" disabled={!canShip || busy !== null} onClick={handleShip}>
              {busy === 'ship' ? <Spinner label="Shipping…" /> : 'Ship order'}
            </button>
            {selected && !canShip ? (
              <span className="hint-inline">This order is {selected.status} and cannot be shipped again.</span>
            ) : null}
          </div>
          <ResultPanel outcome={shipOutcome} products={data.products} successTitle="Shipment result" errorTitle="Shipment failed" />
        </Panel>

        <Panel
          step="2b"
          title="Create a demo order & ship it"
          hint="Two steps: (1) create and save a sales order, (2) ship it. If shipment fails, the saved order remains CONFIRMED in the list above — it is not deleted. For a fully atomic create+ship rollback (temporary order included), use the oversized-shipment panel below."
        >
          <div className="form-grid">
            <label className="field">
              Customer
              <select aria-label="Demo order customer" value={createCustomer} onChange={(e) => setCreateCustomer(Number(e.target.value))}>
                {data.customers.map((c) => (
                  <option key={c.customer_id} value={c.customer_id}>
                    {c.customer_code ? `${c.customer_code} — ` : ''}
                    {c.customer_name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Warehouse
              <select aria-label="Demo order warehouse" value={createWarehouse} onChange={(e) => setCreateWarehouse(Number(e.target.value))}>
                {data.warehouses.map((w) => (
                  <option key={w.warehouse_id} value={w.warehouse_id}>
                    {w.warehouse_code} — {w.warehouse_name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Finished good
              <select aria-label="Demo order product" value={createProduct} onChange={(e) => setCreateProduct(Number(e.target.value))}>
                {finishedGoods.map((p) => (
                  <option key={p.product_id} value={p.product_id}>
                    {p.sku} — {p.product_name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Quantity
              <input aria-label="Demo order quantity" type="number" min="0" step="any" value={createQty} onChange={(e) => setCreateQty(e.target.value)} />
            </label>
          </div>
          <div className="action-row">
            <button type="button" className="btn-primary" disabled={busy !== null || !createCustomer || !createProduct} onClick={handleCreateAndShip}>
              {busy === 'create' ? <Spinner label="Creating & shipping…" /> : 'Create & ship order'}
            </button>
          </div>
          <ResultPanel outcome={createOutcome} products={data.products} successTitle="Order shipped" errorTitle="Order failed" />
        </Panel>
      </div>

      <Panel
        step="3"
        title="Insufficient finished-goods stock (expect rollback)"
        hint="Creates an oversized order and attempts shipment in one transaction. The procedure raises an exception, so PostgreSQL rolls back the whole transaction — including the temporary order itself: no persisted order, no delivery, no stock deduction or movement. Before/after values below prove stock is unchanged."
      >
        <div className="form-grid form-grid-wide">
          <label className="field">
            Customer
            <select aria-label="Insufficient-stock test customer" value={failCustomer} onChange={(e) => setFailCustomer(Number(e.target.value))}>
              {data.customers.map((c) => (
                <option key={c.customer_id} value={c.customer_id}>
                  {c.customer_name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Warehouse
            <select aria-label="Insufficient-stock test warehouse" value={failWarehouse} onChange={(e) => setFailWarehouse(Number(e.target.value))}>
              {data.warehouses.map((w) => (
                <option key={w.warehouse_id} value={w.warehouse_id}>
                  {w.warehouse_code} — {w.warehouse_name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Finished good
            <select aria-label="Insufficient-stock test product" value={failProduct} onChange={(e) => setFailProduct(Number(e.target.value))}>
              {finishedGoods.map((p) => (
                <option key={p.product_id} value={p.product_id}>
                  {p.sku} — {p.product_name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Attempted quantity
            <input aria-label="Insufficient-stock attempted quantity" type="number" min="0" step="any" value={failQty} onChange={(e) => setFailQty(e.target.value)} />
          </label>
        </div>
        {failAvailable !== null ? (
          <p className="hint-inline">
            Currently available for the selected product/warehouse: <span className="strong">{fmtQty(failAvailable)}</span>. Any larger
            quantity must fail inside the database procedure.
          </p>
        ) : null}
        <div className="action-row">
          <button type="button" className="btn-danger" disabled={busy !== null || !failProduct || !failWarehouse} onClick={handleInsufficient}>
            {busy === 'fail' ? <Spinner label="Attempting shipment…" /> : 'Attempt oversized shipment'}
          </button>
        </div>
        <ResultPanel outcome={failOutcome} products={data.products} successTitle="Unexpected success" errorTitle="Failed as expected" />
      </Panel>
    </div>
  );
}
