import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  AlertTriangle, CalendarClock, CheckCircle2, ClipboardList, FlaskConical, Package, RefreshCw, Search, Server, Sparkles,
} from 'lucide-react'
import {
  AlertBanner, Badge, Button, DataTable, EmptyState, Field, INPUT_CLASS, MiniStat, Modal, PageHeader,
  PageLoader, ProgressBar, SegmentedTabs, Spinner, StatusBadge,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { cx, fmtDate, fmtDateTime, fmtNum, fmtPct } from '../lib/format'

const FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'open', label: 'Open' },
  { value: 'delayed', label: 'Delayed' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'not_started', label: 'Not Started' },
  { value: 'on_hold', label: 'On Hold' },
  { value: 'completed', label: 'Completed' },
]

function MaterialCard({ material }) {
  const mat = material || {}
  if (!mat || Object.keys(mat).length === 0) {
    return <div className="rounded-xl border border-dashed border-slate-200 p-4 text-xs text-slate-400">No material availability data is available for this order.</div>
  }
  const confirmed = !!mat.confirmed
  const status = mat.status || (confirmed ? 'Unknown' : 'Unconfirmed')
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
      <div className="flex items-center justify-between gap-2 mb-3">
        <div className="text-xs font-bold text-navy-950 flex items-center gap-2"><Package className="w-4 h-4 text-brand-600" /> Material availability</div>
        <Badge tone={confirmed ? (String(status).toLowerCase() === 'shortage' ? 'red' : String(status).toLowerCase() === 'tight' ? 'amber' : 'green') : 'slate'}>
          {confirmed ? status : 'Unconfirmed'}
        </Badge>
      </div>
      {confirmed ? (
        <div className="grid grid-cols-3 gap-2">
          <MiniStat label="Required" value={fmtNum(mat.required_qty ?? 0)} />
          <MiniStat label="Available" value={fmtNum(mat.available_qty ?? 0)} />
          <MiniStat label="Shortage" value={fmtNum(mat.shortage_qty ?? 0)} tone={(mat.shortage_qty || 0) > 0 ? 'red' : 'green'} />
        </div>
      ) : (
        <p className="text-xs text-slate-500 leading-relaxed">{mat.message || 'Material availability could not be confirmed from the source data. Treat any shortage as unconfirmed.'}</p>
      )}
      {mat.source ? <div className="mt-2 text-[11px] text-slate-400">Source: {mat.source}</div> : null}
      {confirmed && (mat.shortage_qty || 0) > 0 ? (
        <div className="mt-3 text-[11px] text-red-600 flex items-start gap-1.5"><AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" /> Confirmed shortage. Confirm the supply date before releasing more work.</div>
      ) : null}
    </div>
  )
}

function OrderDetailModal({ orderNumber, token, onClose, onAskAgent }) {
  const [detail, setDetail] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    if (!orderNumber) return undefined
    setLoading(true)
    setError('')
    setDetail(null)
    apiFetch(token, `/api/orders/${encodeURIComponent(orderNumber)}`)
      .then((res) => { if (alive) setDetail(res) })
      .catch((e) => { if (alive) setError(e.message) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [orderNumber, token])

  const ops = detail?.operations || []

  return (
    <Modal open={!!orderNumber} onClose={onClose} size="xl" title={detail ? `Order ${detail.order_number}` : `Order ${orderNumber}`}
      subtitle={detail?.description || 'Loading order details…'}
      footer={detail ? (
        <>
          <Button variant="secondary" onClick={onClose}>Close</Button>
          <Button icon={Sparkles} onClick={() => onAskAgent(detail.order_number)}>Ask the agent about this order</Button>
        </>
      ) : <Button variant="secondary" onClick={onClose}>Close</Button>}
    >
      {loading ? <div className="flex justify-center py-14"><Spinner className="w-6 h-6 text-navy-600" /></div> : null}
      {error ? <AlertBanner tone="red" title="Could not load the order">{error}</AlertBanner> : null}
      {detail ? (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={detail.status} />
            {detail.delayed_days > 0 ? <Badge tone="red">Overdue by {detail.delayed_days} day{detail.delayed_days === 1 ? '' : 's'}</Badge> : null}
            {detail.at_risk && detail.delayed_days === 0 ? <Badge tone="amber">Due within risk window</Badge> : null}
            <Badge tone={detail.source === 'sap_demo' ? 'violet' : 'blue'}>{detail.source === 'sap_demo' ? 'SAP demo data' : `Source: ${detail.source}`}</Badge>
            <span className="text-[11px] text-slate-400">Priority score {fmtNum(detail.priority_score, 1)}</span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
            <MiniStat label="Planned" value={fmtNum(detail.planned_quantity)} tone="navy" />
            <MiniStat label="Actual" value={fmtNum(detail.actual_quantity)} tone="green" />
            <MiniStat label="Pending" value={fmtNum(detail.pending_quantity)} tone="amber" />
            <MiniStat label="Achievement" value={fmtPct(detail.achievement_pct ?? 0)} />
            <MiniStat label="Variance" value={`${detail.variance >= 0 ? '+' : ''}${fmtNum(detail.variance)}`} tone={detail.variance >= 0 ? 'green' : 'red'} />
          </div>

          <div>
            <div className="flex items-center justify-between text-[11px] text-slate-500 mb-1.5">
              <span className="font-semibold uppercase tracking-wide text-[10px]">Completion</span>
              <span className="tabular font-semibold text-navy-900">{fmtPct(detail.achievement_pct ?? 0)}</span>
            </div>
            <ProgressBar value={detail.achievement_pct ?? 0} tone={(detail.achievement_pct || 0) >= 100 ? 'bg-emerald-500' : detail.delayed_days > 0 ? 'bg-red-500' : 'bg-brand-500'} trackClassName="h-2" />
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-4 gap-y-3 rounded-xl border border-slate-200 bg-white p-4">
            {[
              ['Material', detail.material_number],
              ['Production line', detail.production_line || '—'],
              ['Work center', detail.work_center || '—'],
              ['Plant', detail.plant || '—'],
              ['Start date', fmtDate(detail.start_date)],
              ['Due date', fmtDate(detail.due_date)],
              ['Source status', detail.raw_status || '—'],
              ['Base classification', detail.base_status || '—'],
            ].map(([label, val]) => (
              <div key={label}>
                <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{label}</div>
                <div className="text-[13px] font-medium text-slate-800 mt-0.5 break-words">{val}</div>
              </div>
            ))}
          </div>

          {(detail.data_issues || []).length > 0 ? (
            <AlertBanner tone="amber" title="Data needs review">
              <ul className="list-disc pl-4 space-y-0.5">
                {detail.data_issues.map((issue, i) => <li key={i}>{issue}</li>)}
              </ul>
            </AlertBanner>
          ) : null}

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div className="lg:col-span-2">
              <div className="text-xs font-bold text-navy-950 mb-2">Operations ({ops.length})</div>
              {ops.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-5 text-center text-xs text-slate-400">No operations are recorded for this order.</div>
              ) : (
                <div className="overflow-auto rounded-xl border border-slate-200">
                  <table className="w-full text-left text-xs border-collapse min-w-[520px]">
                    <thead className="bg-slate-50">
                      <tr>
                        {['Op', 'Description', 'Work center', 'Status', 'Planned', 'Actual', 'Progress'].map((h) => (
                          <th key={h} className={cx('px-3 py-2 text-[10px] font-bold uppercase tracking-wide text-slate-500 border-b border-slate-200', ['Planned', 'Actual'].includes(h) && 'text-right')}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {ops.map((op) => (
                        <tr key={op.id}>
                          <td className="px-3 py-2.5 font-semibold text-navy-950 whitespace-nowrap">{op.operation_number}</td>
                          <td className="px-3 py-2.5 text-slate-700">{op.description}</td>
                          <td className="px-3 py-2.5 text-slate-500 whitespace-nowrap">{op.work_center || '—'}</td>
                          <td className="px-3 py-2.5"><StatusBadge status={op.status} /></td>
                          <td className="px-3 py-2.5 text-right tabular">{fmtNum(op.planned_qty)}</td>
                          <td className="px-3 py-2.5 text-right tabular">{fmtNum(op.actual_qty)}</td>
                          <td className="px-3 py-2.5 w-28">
                            <div className="flex items-center gap-2">
                              <ProgressBar value={op.progress_pct} className="w-14" tone={op.status === 'Completed' ? 'bg-emerald-500' : 'bg-brand-500'} />
                              <span className="tabular text-[11px] text-slate-500">{fmtPct(op.progress_pct ?? 0, 0)}</span>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div className="space-y-4">
              <MaterialCard material={detail.material} />
              <div className="rounded-xl border border-slate-200 p-4">
                <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400 mb-1">Remarks</div>
                <div className="text-xs text-slate-600 leading-relaxed whitespace-pre-line">{detail.remarks || 'No remarks on this order.'}</div>
                <div className="mt-3 pt-3 border-t border-slate-100 text-[11px] text-slate-400 space-y-1">
                  <div>Source reference: {detail.source_ref || '—'}</div>
                  <div>Data version: {detail.data_version ?? '—'}</div>
                  <div>Last updated: {fmtDateTime(detail.updated_at)}</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </Modal>
  )
}

export default function SapOrders() {
  const { token, notify, refreshCore, sapStatus } = useApp()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const orderParam = params.get('order')

  const [orders, setOrders] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [debounced, setDebounced] = useState('')
  const [filter, setFilter] = useState('all')
  const [sort, setSort] = useState('priority')
  const [busy, setBusy] = useState('')

  useEffect(() => {
    const t = setTimeout(() => setDebounced(search.trim()), 260)
    return () => clearTimeout(t)
  }, [search])

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const q = new URLSearchParams()
      if (filter !== 'all') q.set('status', filter)
      if (debounced) q.set('search', debounced)
      q.set('sort', sort)
      const res = await apiFetch(token, `/api/orders?${q.toString()}`)
      setOrders(res.items || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [token, filter, debounced, sort])

  useEffect(() => { load() }, [load])

  const syncSap = async () => {
    setBusy('sync')
    try {
      const res = await apiFetch(token, '/api/sap/sync', { method: 'POST' })
      notify(res.message || 'Synchronisation complete.', res.demo ? 'info' : 'success')
      await load()
      refreshCore?.()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const testConnection = async () => {
    setBusy('test')
    try {
      const res = await apiFetch(token, '/api/sap/test', { method: 'POST' })
      if (res.connected) notify(`Connection check passed: ${res.message || res.adapter}`, res.mode === 'demo' ? 'info' : 'success')
      else notify(res.message || 'SAP connection check failed.', 'error')
      refreshCore?.()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const stats = useMemo(() => ({
    total: orders.length,
    delayed: orders.filter((o) => (o.delayed_days || 0) > 0).length,
    atRisk: orders.filter((o) => o.at_risk).length,
    pending: orders.reduce((a, o) => a + (o.status === 'Completed' ? 0 : Number(o.pending_quantity) || 0), 0),
  }), [orders])

  const openOrder = (no) => {
    const next = new URLSearchParams(params)
    next.set('order', no)
    setParams(next, { replace: true })
  }
  const closeOrder = () => {
    const next = new URLSearchParams(params)
    next.delete('order')
    setParams(next, { replace: true })
  }
  const askAgent = (no) => {
    navigate(`/chat?q=${encodeURIComponent(`Show details of order ${no}`)}`)
  }

  const demo = sapStatus?.mode === 'demo'
  const connected = sapStatus?.connected

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="SAP integration"
        title="SAP Orders"
        subtitle="Production orders from the planner cache, classified with configurable rules. Live SAP data appears here after a sync."
        actions={(
          <>
            <Button variant="secondary" icon={Server} onClick={testConnection} loading={busy === 'test'} disabled={!!busy}>Test connection</Button>
            <Button variant="primary" icon={ClipboardList} onClick={syncSap} loading={busy === 'sync'} disabled={!!busy}>{demo ? 'Refresh demo orders' : 'Sync SAP orders'}</Button>
          </>
        )}
      />

      {sapStatus && (demo ? (
        <AlertBanner tone="violet" icon={FlaskConical} title="SAP Demo Mode — synthetic sample data">
          The orders below are clearly labelled demo records. No live SAP system is connected and no write is sent anywhere.
        </AlertBanner>
      ) : !connected ? (
        <AlertBanner tone="amber" title="SAP Live Mode is not configured">
          {sapStatus.message || 'Required SAP settings are missing.'} Orders shown are the local planner cache only. Add the settings in <span className="font-semibold">Settings &amp; Integrations</span> to connect.
        </AlertBanner>
      ) : (
        <AlertBanner tone="green" title={`Connected to SAP via ${sapStatus.adapter_label || sapStatus.adapter}`} icon={CheckCircle2}>
          Live reads and writes go through the configured adapter. Every write still needs your approval.
        </AlertBanner>
      ))}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MiniStat label="Orders shown" value={fmtNum(stats.total)} tone="navy" hint="Matches current filter" />
        <MiniStat label="Delayed" value={fmtNum(stats.delayed)} tone="red" hint="Past due date, not complete" />
        <MiniStat label="At risk" value={fmtNum(stats.atRisk)} tone="amber" hint="Due inside the risk window" />
        <MiniStat label="Pending quantity" value={fmtNum(stats.pending)} tone="navy" hint="Open orders only" />
      </div>

      <div className="rounded-2xl border border-slate-200/80 bg-white shadow-card overflow-hidden">
        <div className="p-4 border-b border-slate-100 flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full sm:w-64">
              <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
              <input
                className={`${INPUT_CLASS} pl-9 py-2`}
                placeholder="Search order, material, description…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <select className={`${INPUT_CLASS} py-2 w-auto`} value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort orders">
              <option value="priority">Sort: Priority</option>
              <option value="due_date">Sort: Due date</option>
              <option value="pending_quantity">Sort: Pending quantity</option>
              <option value="delayed_days">Sort: Delay days</option>
              <option value="achievement_pct">Sort: Achievement</option>
              <option value="order_number">Sort: Order number</option>
            </select>
          </div>
          <SegmentedTabs options={FILTERS} value={filter} onChange={setFilter} />
        </div>

        {error ? <div className="p-4"><AlertBanner tone="red" title="Could not load orders" action={<Button size="sm" variant="secondary" onClick={load}>Retry</Button>}>{error}</AlertBanner></div> : null}

        <div className="p-4">
          {loading ? <PageLoader label="Loading orders…" /> : orders.length === 0 ? (
            <EmptyState
              icon={ClipboardList}
              title="No orders match"
              text={search || filter !== 'all' ? 'Try a different search or status filter.' : 'No production orders are in the planner yet. Sync SAP or refresh demo data.'}
              action={<Button variant="secondary" icon={RefreshCw} onClick={() => { setSearch(''); setFilter('all') }}>Clear filters</Button>}
            />
          ) : (
            <DataTable
              rowKey="order_number"
              rows={orders}
              onRowClick={(row) => openOrder(row.order_number)}
              columns={[
                {
                  key: 'order_number', label: 'Order',
                  render: (r) => (
                    <div>
                      <div className="font-bold text-navy-950">{r.order_number}</div>
                      <div className="text-[11px] text-slate-400 mt-0.5">{r.material_number}</div>
                    </div>
                  ),
                },
                {
                  key: 'description', label: 'Description', className: 'max-w-[240px]',
                  render: (r) => <span className="block truncate text-slate-700" title={r.description}>{r.description}</span>,
                },
                { key: 'production_line', label: 'Line', render: (r) => <span className="whitespace-nowrap">{r.production_line || '—'}</span> },
                {
                  key: 'due_date', label: 'Due date',
                  render: (r) => (
                    <div className="whitespace-nowrap">
                      <span className={cx(r.delayed_days > 0 ? 'text-red-600 font-semibold' : 'text-slate-700')}>{fmtDate(r.due_date, { day: '2-digit', month: 'short' })}</span>
                      {r.delayed_days > 0 ? <div className="text-[10.5px] text-red-500">+{r.delayed_days} day{r.delayed_days === 1 ? '' : 's'} late</div> : r.at_risk ? <div className="text-[10.5px] text-amber-600">At risk</div> : null}
                    </div>
                  ),
                },
                { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                { key: 'planned_quantity', label: 'Planned', align: 'right', render: (r) => fmtNum(r.planned_quantity) },
                { key: 'actual_quantity', label: 'Actual', align: 'right', render: (r) => fmtNum(r.actual_quantity) },
                { key: 'pending_quantity', label: 'Pending', align: 'right', render: (r) => <span className="font-semibold text-navy-950">{fmtNum(r.pending_quantity)}</span> },
                {
                  key: 'achievement_pct', label: 'Achievement', align: 'right',
                  render: (r) => (
                    <div className="flex items-center justify-end gap-2 min-w-[100px]">
                      <ProgressBar value={r.achievement_pct} className="w-14" tone={(r.achievement_pct || 0) >= 100 ? 'bg-emerald-500' : r.delayed_days > 0 ? 'bg-red-500' : 'bg-brand-500'} />
                      <span className="w-11 text-right font-medium tabular">{fmtPct(r.achievement_pct ?? 0, 0)}</span>
                    </div>
                  ),
                },
              ]}
            />
          )}
        </div>
        {!loading && orders.length > 0 ? (
          <div className="px-4 py-2.5 border-t border-slate-100 text-[11px] text-slate-400">
            Showing {orders.length} order{orders.length === 1 ? '' : 's'} · Click a row to see quantities, operations and material availability.
          </div>
        ) : null}
      </div>

      <OrderDetailModal orderNumber={orderParam} token={token} onClose={closeOrder} onAskAgent={askAgent} />
    </div>
  )
}
