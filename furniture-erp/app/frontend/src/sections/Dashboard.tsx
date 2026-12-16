import { useMemo, useState } from 'react';
import { Panel, StatusBadge, TypeBadge, EmptyState, fmtQty, fmtTime, num } from '../ui';
import type { SectionProps } from './shared';

function Kpi({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="kpi">
      <div className="kpi-value">{value}</div>
      <div className="kpi-label">{label}</div>
      {sub ? <div className="kpi-sub">{sub}</div> : null}
    </div>
  );
}

export default function Dashboard({ data }: SectionProps) {
  const d = data.dashboard;
  const [warehouseFilter, setWarehouseFilter] = useState<string>('all');
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [search, setSearch] = useState('');

  const lowStock = useMemo(
    () => data.inventory.filter((r) => num(r.quantity_on_hand) <= num(r.reorder_level)).length,
    [data.inventory],
  );
  const openSales = d?.open_sales_orders ?? data.salesOrders.filter((o) => !['DELIVERED', 'CANCELLED'].includes(o.status)).length;
  const openPOs = d?.open_purchase_orders ?? data.purchaseOrders.filter((o) => !['RECEIVED', 'CANCELLED'].includes(o.status)).length;
  const openProd = d?.open_production_orders ?? data.productionOrders.filter((o) => !['COMPLETED', 'CANCELLED'].includes(o.status)).length;

  const recentMovements = (d?.recent_movements?.length ? d.recent_movements : data.movements).slice(0, 8);
  const recentAudit = (d?.recent_audit?.length ? d.recent_audit : data.audit).slice(0, 8);

  const visibleInventory = useMemo(() => {
    const q = search.trim().toLowerCase();
    return data.inventory.filter(
      (r) =>
        (warehouseFilter === 'all' || String(r.warehouse_id) === warehouseFilter) &&
        (typeFilter === 'all' || r.product_type === typeFilter) &&
        (!q || `${r.sku} ${r.product_name}`.toLowerCase().includes(q)),
    );
  }, [data.inventory, warehouseFilter, typeFilter, search]);

  return (
    <div className="stack">
      <div className="kpi-grid" aria-label="Database summary">
        <Kpi label="Products" value={d?.products_count ?? data.products.length} sub={`${data.inventory.length} inventory rows`} />
        <Kpi label="Low-stock rows" value={d?.low_stock_count ?? lowStock} sub="on hand ≤ reorder level" />
        <Kpi label="Open sales orders" value={openSales} />
        <Kpi label="Open purchase orders" value={openPOs} />
        <Kpi label="Active production" value={openProd} />
        <Kpi label="Movements / audit rows" value={d ? `${d.movements_count ?? '—'} / ${d.audit_count ?? '—'}` : `${data.movements.length} / ${data.audit.length}`} sub="recorded by triggers & procedures" />
      </div>

      <Panel
        step="1"
        title="Live inventory"
        hint="Read from PostgreSQL through the API. Available = on hand − reserved (database function get_availazble_stock)."
        actions={
          <div className="filter-row">
            <label>
              Warehouse{' '}
              <select aria-label="Filter by warehouse" value={warehouseFilter} onChange={(e) => setWarehouseFilter(e.target.value)}>
                <option value="all">All warehouses</option>
                {data.warehouses.map((w) => (
                  <option key={w.warehouse_id} value={w.warehouse_id}>
                    {w.warehouse_code}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Type{' '}
              <select aria-label="Filter by product type" value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
                <option value="all">All types</option>
                <option value="RAW_MATERIAL">Raw material</option>
                <option value="SUBASSEMBLY">Subassembly</option>
                <option value="FINISHED_GOOD">Finished good</option>
              </select>
            </label>
            <label>
              Search{' '}
              <input
                aria-label="Search inventory"
                type="search"
                placeholder="SKU or name…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
          </div>
        }
      >
        {visibleInventory.length === 0 ? (
          <EmptyState>No inventory rows match. If the backend is unreachable, use “Refresh data” in the header.</EmptyState>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Warehouse</th>
                  <th scope="col">SKU</th>
                  <th scope="col">Product</th>
                  <th scope="col">Type</th>
                  <th scope="col" className="num-th">On hand</th>
                  <th scope="col" className="num-th">Reserved</th>
                  <th scope="col" className="num-th">Available</th>
                  <th scope="col" className="num-th">Reorder</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {visibleInventory.map((r) => {
                  const low = num(r.quantity_on_hand) <= num(r.reorder_level);
                  return (
                    <tr key={`${r.warehouse_id}-${r.product_id}`}>
                      <td>{r.warehouse_code}</td>
                      <td className="mono">{r.sku}</td>
                      <td>{r.product_name}</td>
                      <td>{r.product_type.replace(/_/g, ' ')}</td>
                      <td className="num">{fmtQty(r.quantity_on_hand)}</td>
                      <td className="num">{fmtQty(r.quantity_reserved)}</td>
                      <td className="num strong">{fmtQty(r.available_quantity)}</td>
                      <td className="num">{fmtQty(r.reorder_level)}</td>
                      <td>{low ? <span className="badge badge-warn">LOW STOCK</span> : <span className="badge badge-good">OK</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <div className="grid-2">
        <Panel title="Recent inventory movements" hint="Written by adjust_inventory inside each procedure transaction.">
          {recentMovements.length === 0 ? (
            <EmptyState>No movements yet — run any scenario action first.</EmptyState>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Time</th>
                    <th scope="col">Product</th>
                    <th scope="col">Type</th>
                    <th scope="col" className="num-th">Qty</th>
                  </tr>
                </thead>
                <tbody>
                  {recentMovements.map((m) => (
                    <tr key={m.movement_id}>
                      <td className="nowrap">{fmtTime(m.movement_time)}</td>
                      <td className="mono">{m.sku}</td>
                      <td><TypeBadge type={m.movement_type} /></td>
                      <td className={`num ${num(m.quantity) < 0 ? 'neg' : 'pos'}`}>{fmtQty(m.quantity)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel title="Recent audit entries" hint="Written by audit triggers on inventory, production, and sales orders.">
          {recentAudit.length === 0 ? (
            <EmptyState>No audit rows yet — run any scenario action first.</EmptyState>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Time</th>
                    <th scope="col">Table</th>
                    <th scope="col">Operation</th>
                    <th scope="col">Row</th>
                  </tr>
                </thead>
                <tbody>
                  {recentAudit.map((a) => (
                    <tr key={a.audit_id}>
                      <td className="nowrap">{fmtTime(a.changed_at)}</td>
                      <td className="mono">{a.table_name}</td>
                      <td><StatusBadge status={a.operation} /></td>
                      <td className="mono">{a.row_identifier ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}
