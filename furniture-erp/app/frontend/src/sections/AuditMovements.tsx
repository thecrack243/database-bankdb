import { useEffect, useState } from 'react';
import { api } from '../api';
import { Panel, StatusBadge, TypeBadge, EmptyState, Spinner, fmtQty, fmtTime, num } from '../ui';
import type { AuditRow, Movement } from '../types';
import type { SectionProps } from './shared';

const MOVEMENT_TYPES = ['', 'PURCHASE_RECEIPT', 'PRODUCTION_ISSUE', 'PRODUCTION_OUTPUT', 'SALES_SHIPMENT', 'ADJUSTMENT'];
const AUDIT_TABLES = ['', 'inventory', 'production_order', 'sales_order'];

export default function AuditMovements({ refresh }: SectionProps) {
  const [movementType, setMovementType] = useState('');
  const [auditTable, setAuditTable] = useState('');
  const [limit, setLimit] = useState('100');
  const [movements, setMovements] = useState<Movement[]>([]);
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setBusy(true);
    setError(null);
    try {
      const [m, a] = await Promise.all([
        api.movements(Number(limit), movementType || undefined),
        api.audit(Number(limit), auditTable || undefined),
      ]);
      setMovements(m);
      setAudit(a);
      setLoaded(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  // Load fresh records whenever the tab is opened (the component remounts on
  // tab switch; global refreshes after actions on other tabs are picked up here).
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="stack">
      <Panel
        step="8"
        title="Audit & inventory-movement inspection"
        hint="Every scenario action leaves evidence: inventory_movement rows from the procedures and audit_log rows from triggers. Use the filters to trace exactly what each button changed."
        actions={
          <div className="filter-row">
            <label>
              Movement type{' '}
              <select aria-label="Filter movements by type" value={movementType} onChange={(e) => setMovementType(e.target.value)}>
                {MOVEMENT_TYPES.map((t) => (
                  <option key={t || 'all'} value={t}>
                    {t || 'All types'}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Audit table{' '}
              <select aria-label="Filter audit by table" value={auditTable} onChange={(e) => setAuditTable(e.target.value)}>
                {AUDIT_TABLES.map((t) => (
                  <option key={t || 'all'} value={t}>
                    {t || 'All tables'}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Limit{' '}
              <select aria-label="Row limit" value={limit} onChange={(e) => setLimit(e.target.value)}>
                <option value="25">25</option>
                <option value="50">50</option>
                <option value="100">100</option>
                <option value="250">250</option>
              </select>
            </label>
            <button type="button" className="btn-secondary" onClick={load} disabled={busy}>
              {busy ? <Spinner label="Loading…" /> : 'Load records'}
            </button>
            <button
              type="button"
              className="btn-ghost"
              onClick={() => {
                void refresh();
                void load();
              }}
              disabled={busy}
            >
              Refresh all data
            </button>
          </div>
        }
      >
        {error ? (
          <div className="result result-err" role="alert">
            <strong>Could not load records</strong>
            <p className="result-msg">{error}</p>
          </div>
        ) : null}
        {!loaded && !error ? <EmptyState>Loading records… use the filters, then “Load records” to re-query.</EmptyState> : null}
      </Panel>

      {loaded ? (
        <div className="grid-2">
          <Panel title={`Inventory movements (${movements.length})`}>
            {movements.length === 0 ? (
              <EmptyState>No movements match the filter.</EmptyState>
            ) : (
              <div className="table-wrap tall">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Time</th>
                      <th scope="col">Product</th>
                      <th scope="col">Type</th>
                      <th scope="col" className="num-th">Qty</th>
                      <th scope="col">Reference</th>
                      <th scope="col">Notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {movements.map((m) => (
                      <tr key={m.movement_id}>
                        <td className="nowrap">{fmtTime(m.movement_time)}</td>
                        <td className="mono">{m.sku}</td>
                        <td><TypeBadge type={m.movement_type} /></td>
                        <td className={`num strong ${num(m.quantity) < 0 ? 'neg' : 'pos'}`}>{fmtQty(m.quantity)}</td>
                        <td className="mono nowrap">
                          {m.reference_table ?? '—'}
                          {m.reference_id ? ` #${m.reference_id}` : ''}
                        </td>
                        <td className="notes">{m.notes ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <Panel title={`Audit log (${audit.length})`}>
            {audit.length === 0 ? (
              <EmptyState>No audit rows match the filter.</EmptyState>
            ) : (
              <div className="table-wrap tall">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Time</th>
                      <th scope="col">Table</th>
                      <th scope="col">Operation</th>
                      <th scope="col">Row ID</th>
                      <th scope="col">Changed by</th>
                    </tr>
                  </thead>
                  <tbody>
                    {audit.map((a) => (
                      <tr key={a.audit_id}>
                        <td className="nowrap">{fmtTime(a.changed_at)}</td>
                        <td className="mono">{a.table_name}</td>
                        <td><StatusBadge status={a.operation} /></td>
                        <td className="mono">{a.row_identifier ?? '—'}</td>
                        <td>{a.changed_by ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </div>
      ) : null}
    </div>
  );
}
