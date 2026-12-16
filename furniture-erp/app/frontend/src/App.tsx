import { useCallback, useEffect, useState } from 'react';
import { api, apiBaseLabel } from './api';
import type { Health } from './types';
import type { SimulatorData } from './sections/shared';
import Dashboard from './sections/Dashboard';
import SalesSim from './sections/SalesSim';
import ProcurementSim from './sections/ProcurementSim';
import ProductionSim from './sections/ProductionSim';
import ConcurrencySim from './sections/ConcurrencySim';
import AuditMovements from './sections/AuditMovements';
import { Spinner } from './ui';

type Tab = 'dashboard' | 'sales' | 'procurement' | 'production' | 'concurrency' | 'audit';

const TABS: { id: Tab; label: string; step: string }[] = [
  { id: 'dashboard', label: 'Dashboard', step: '1' },
  { id: 'sales', label: 'Sales simulator', step: '2–3' },
  { id: 'procurement', label: 'Procurement', step: '4' },
  { id: 'production', label: 'Production & BOM', step: '5–6' },
  { id: 'concurrency', label: 'Concurrency', step: '7' },
  { id: 'audit', label: 'Audit & movements', step: '8' },
];

const EMPTY: SimulatorData = {
  dashboard: null,
  products: [],
  inventory: [],
  warehouses: [],
  customers: [],
  salesOrders: [],
  purchaseOrders: [],
  productionOrders: [],
  movements: [],
  audit: [],
};

export default function App() {
  const [tab, setTab] = useState<Tab>('dashboard');
  const [data, setData] = useState<SimulatorData>(EMPTY);
  const [health, setHealth] = useState<Health | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);

  const loadAll = useCallback(async (announce = false) => {
    if (announce) setRefreshing(true);
    const [healthRes, dashboardRes, productsRes, inventoryRes, warehousesRes, customersRes, salesRes, purchaseRes, productionRes, movementsRes, auditRes] =
      await Promise.allSettled([
        api.health(),
        api.dashboard(),
        api.products(),
        api.inventory(),
        api.warehouses(),
        api.customers(),
        api.salesOrders(),
        api.purchaseOrders(),
        api.productionOrders(),
        api.movements(25),
        api.audit(25),
      ]);

    const pick = <T,>(res: PromiseSettledResult<T>, fallback: T): T => (res.status === 'fulfilled' ? res.value : fallback);

    setHealth(pick(healthRes, { status: 'error', database: 'disconnected' }));
    setData({
      dashboard: pick(dashboardRes, null),
      products: pick(productsRes, []),
      inventory: pick(inventoryRes, []),
      warehouses: pick(warehousesRes, []),
      customers: pick(customersRes, []),
      salesOrders: pick(salesRes, []),
      purchaseOrders: pick(purchaseRes, []),
      productionOrders: pick(productionRes, []),
      movements: pick(movementsRes, []),
      audit: pick(auditRes, []),
    });

    const failures = [
      dashboardRes, productsRes, inventoryRes, salesRes, purchaseRes, productionRes,
    ].filter((r) => r.status === 'rejected');
    const dbDown = healthRes.status === 'fulfilled' && healthRes.value.database !== 'connected';
    if (dbDown || failures.length >= 4) {
      setLoadError(
        `Backend data could not be loaded (API: ${apiBaseLabel}). Start the backend API, then press “Refresh data”. ` +
          'Screens will show empty states instead of fabricated values.',
      );
    } else {
      setLoadError(null);
    }
    setUpdatedAt(new Date());
    setLoading(false);
    setRefreshing(false);
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const dbConnected = health?.database === 'connected';

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <div className="brand-name">FURNI-BASE ERP</div>
          <div className="brand-sub">Database simulator — PostgreSQL</div>
        </div>
        <div className="topbar-right">
          <span className={`health-pill ${health === null ? 'health-unknown' : dbConnected ? 'health-ok' : 'health-bad'}`}>
            {health === null ? 'Checking backend…' : dbConnected ? 'Backend connected' : 'Backend unreachable'}
          </span>
          <button type="button" className="btn-refresh" onClick={() => void loadAll(true)} disabled={refreshing}>
            {refreshing ? <Spinner label="Refreshing…" /> : 'Refresh data'}
          </button>
        </div>
      </header>

      <nav className="tabs" aria-label="Simulator sections">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`tab ${tab === t.id ? 'tab-active' : ''}`}
            aria-current={tab === t.id ? 'page' : undefined}
            onClick={() => setTab(t.id)}
          >
            <span className="tab-step">{t.step}</span>
            {t.label}
          </button>
        ))}
        {updatedAt ? <span className="tabs-updated">Updated {updatedAt.toLocaleTimeString()}</span> : null}
      </nav>

      <main className="main">
        {loading ? (
          <div className="loading-box">
            <Spinner label="Loading live database state from the API…" />
          </div>
        ) : (
          <>
            {loadError ? (
              <div className="banner banner-error" role="alert">
                <strong>Backend connection problem.</strong> {loadError}
                {health?.message ? <div className="banner-detail">{health.message}</div> : null}
              </div>
            ) : null}

            {tab === 'dashboard' && <Dashboard data={data} refresh={() => loadAll(true)} />}
            {tab === 'sales' && <SalesSim data={data} refresh={() => loadAll(true)} />}
            {tab === 'procurement' && <ProcurementSim data={data} refresh={() => loadAll(true)} />}
            {tab === 'production' && <ProductionSim data={data} refresh={() => loadAll(true)} />}
            {tab === 'concurrency' && <ConcurrencySim data={data} refresh={() => loadAll(true)} />}
            {tab === 'audit' && <AuditMovements data={data} refresh={() => loadAll(true)} />}
          </>
        )}
      </main>

      <footer className="footer">
        FURNI-BASE ERP simulator · React frontend → backend API → PostgreSQL.
      </footer>
    </div>
  );
}
