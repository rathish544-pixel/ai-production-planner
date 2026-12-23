import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Factory, RefreshCw, Search, AlertTriangle, ListChecks, Sparkles } from 'lucide-react'
import {
  AlertBanner, Badge, Button, DataTable, EmptyState, INPUT_CLASS, KpiCard, PageHeader, PageLoader, ProgressBar, SegmentedTabs, StatusBadge,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { cx, fmtNum, fmtPct } from '../lib/format'

export default function Operations() {
  const { token, notify } = useApp()
  const navigate = useNavigate()
  const [ops, setOps] = useState([])
  const [overview, setOverview] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('all')

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      const [opsRes, overviewRes] = await Promise.all([
        apiFetch(token, '/api/operations'),
        apiFetch(token, '/api/planning/overview'),
      ])
      setOps(opsRes.items || [])
      setOverview(overviewRes)
    } catch (e) {
      setError(e.message)
    } finally {
      if (!silent) setLoading(false)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  const statusOptions = useMemo(() => {
    const counts = {}
    ops.forEach((o) => { counts[o.status] = (counts[o.status] || 0) + 1 })
    const order = ['In Progress', 'Pending', 'Not Started', 'On Hold', 'Completed']
    const keys = Object.keys(counts).sort((a, b) => {
      const ia = order.indexOf(a); const ib = order.indexOf(b)
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
    })
    return [{ value: 'all', label: 'All', count: ops.length }, ...keys.map((k) => ({ value: k, label: k, count: counts[k] }))]
  }, [ops])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return ops.filter((o) => {
      if (status !== 'all' && o.status !== status) return false
      if (!q) return true
      return `${o.order_number} ${o.operation_number} ${o.description || ''} ${o.work_center || ''} ${o.production_line || ''}`.toLowerCase().includes(q)
    })
  }, [ops, search, status])

  const stats = useMemo(() => ({
    total: ops.length,
    completed: ops.filter((o) => o.status === 'Completed').length,
    open: ops.filter((o) => o.status !== 'Completed').length,
    onHold: ops.filter((o) => o.status === 'On Hold').length,
    pendingQty: ops.reduce((a, o) => a + (Number(o.pending_qty) || 0), 0),
  }), [ops])

  const bottlenecks = (overview?.bottlenecks || []).slice(0, 3)

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Operations"
        title="Operation Tracking"
        subtitle="Operation-wise production status for every order, with confirmed open-work counts and clearly separated possible causes."
        actions={(
          <>
            <Button variant="secondary" icon={RefreshCw} onClick={() => load(true)} disabled={loading}>Refresh</Button>
            <Button variant="primary" icon={Sparkles} onClick={() => navigate('/chat?q=' + encodeURIComponent('Find the next pending operation for each open order.'))}>Ask the agent</Button>
          </>
        )}
      />

      {error ? <AlertBanner tone="red" title="Could not load operations" action={<Button size="sm" variant="secondary" onClick={() => load()}>Retry</Button>}>{error}</AlertBanner> : null}

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <KpiCard label="Total operations" value={fmtNum(stats.total)} sub="Across all production orders" icon={ListChecks} tone="navy" />
        <KpiCard label="Open operations" value={fmtNum(stats.open)} sub={`${fmtNum(stats.pendingQty)} quantity still pending`} icon={Factory} tone="amber" />
        <KpiCard label="Completed operations" value={fmtNum(stats.completed)} sub="Status confirmed from source" icon={Factory} tone="green" />
        <KpiCard label="On hold" value={fmtNum(stats.onHold)} sub="Blocked operations to review" icon={AlertTriangle} tone="red" />
      </div>

      {bottlenecks.length > 0 ? (
        <div>
          <div className="flex items-center justify-between gap-2 mb-2.5">
            <div>
              <h2 className="font-display text-base font-bold text-navy-950">Bottleneck watch</h2>
              <p className="text-xs text-slate-500 mt-0.5">Ranked by open operations. The counts are confirmed; the possible causes are hypotheses to check, not facts.</p>
            </div>
            <button type="button" onClick={() => navigate('/planning')} className="text-xs font-semibold text-brand-700 hover:underline shrink-0">Full analysis</button>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
            {bottlenecks.map((b, i) => (
              <div key={b.operation} className="rounded-2xl border border-slate-200/80 bg-white shadow-card p-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-[10px] font-bold uppercase tracking-wide text-slate-400">Rank {i + 1} · {b.operation_number}</div>
                    <div className="font-display text-sm font-bold text-navy-950 mt-0.5 leading-snug">{b.description || b.operation}</div>
                    <div className="text-[11px] text-slate-500 mt-0.5">Work center {b.work_center || '—'}</div>
                  </div>
                  <Badge tone={b.open_ops >= 3 ? 'red' : 'amber'}>{b.open_ops} open</Badge>
                </div>
                <div className="mt-3 rounded-lg bg-slate-50 border border-slate-200/70 px-3 py-2 text-xs text-slate-700">
                  <span className="font-semibold text-navy-950">Confirmed: </span>{b.confirmed_issue}
                </div>
                <div className="mt-2.5 flex items-start gap-1.5 text-[11.5px] text-slate-500 leading-relaxed">
                  <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0 text-amber-500" />
                  <span><span className="font-semibold text-slate-600">Possible cause (unconfirmed): </span>{b.possible_cause}</span>
                </div>
                <div className="mt-3 flex items-center gap-4 text-[11px] text-slate-500">
                  <span>Pending qty <span className="font-semibold text-navy-900 tabular">{fmtNum(b.pending_qty)}</span></span>
                  <span>Share of open ops <span className="font-semibold text-navy-900 tabular">{fmtPct(b.share_of_open_ops_pct ?? 0, 0)}</span></span>
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <div className="rounded-2xl border border-slate-200/80 bg-white shadow-card overflow-hidden">
        <div className="p-4 border-b border-slate-100 flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
          <div className="relative w-full sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
            <input
              className={`${INPUT_CLASS} pl-9 py-2`}
              placeholder="Search order, operation, work center…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <SegmentedTabs options={statusOptions} value={status} onChange={setStatus} />
        </div>
        <div className="p-4">
          {loading ? <PageLoader label="Loading operations…" /> : ops.length === 0 ? (
            <EmptyState icon={Factory} title="No operations yet" text="Operations appear after a SAP sync or demo data refresh." />
          ) : filtered.length === 0 ? (
            <EmptyState icon={Search} title="No operations match" text="Try another search term or status filter." action={<Button variant="secondary" onClick={() => { setSearch(''); setStatus('all') }}>Clear filters</Button>} />
          ) : (
            <DataTable
              rowKey={(r) => r.id}
              rows={filtered}
              onRowClick={(r) => navigate(`/sap-orders?order=${r.order_number}`)}
              columns={[
                { key: 'order_number', label: 'Order', render: (r) => <span className="font-bold text-navy-950 whitespace-nowrap">{r.order_number}</span> },
                { key: 'operation_number', label: 'Op', render: (r) => <span className="font-mono text-[11.5px] text-slate-500">{r.operation_number}</span> },
                {
                  key: 'description', label: 'Operation description', className: 'min-w-[190px] max-w-[280px]',
                  render: (r) => <span className="block truncate text-slate-700" title={r.description}>{r.description}</span>,
                },
                { key: 'work_center', label: 'Work center', render: (r) => <span className="whitespace-nowrap text-slate-600">{r.work_center || '—'}</span> },
                { key: 'production_line', label: 'Line', render: (r) => <span className="whitespace-nowrap text-slate-600">{r.production_line || '—'}</span> },
                { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                { key: 'planned_qty', label: 'Planned', align: 'right', render: (r) => fmtNum(r.planned_qty) },
                { key: 'actual_qty', label: 'Actual', align: 'right', render: (r) => fmtNum(r.actual_qty) },
                { key: 'pending_qty', label: 'Pending', align: 'right', render: (r) => <span className="font-semibold text-navy-950">{fmtNum(r.pending_qty)}</span> },
                {
                  key: 'progress_pct', label: 'Progress', align: 'right',
                  render: (r) => (
                    <div className="flex items-center justify-end gap-2 min-w-[96px]">
                      <ProgressBar value={r.progress_pct} className="w-14" tone={r.status === 'Completed' ? 'bg-emerald-500' : r.status === 'On Hold' ? 'bg-amber-500' : 'bg-brand-500'} />
                      <span className="w-10 text-right tabular font-medium">{fmtPct(r.progress_pct ?? 0, 0)}</span>
                    </div>
                  ),
                },
              ]}
            />
          )}
        </div>
        {!loading && filtered.length > 0 ? (
          <div className="px-4 py-2.5 border-t border-slate-100 text-[11px] text-slate-400">
            Showing {filtered.length} of {ops.length} operations · Click a row to open its production order.
          </div>
        ) : null}
      </div>
    </div>
  )
}
