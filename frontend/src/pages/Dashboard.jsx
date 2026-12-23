import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import {
  Activity, AlertTriangle, CheckCircle2, ClipboardList, Clock, FlaskConical, Gauge, Package, RefreshCw,
  Server, ShieldCheck, Sparkles, Target, TrendingUp,
} from 'lucide-react'
import { AXIS_TICK, CHART, ChartCard, ChartEmpty, ChartTooltip, GRID_PROPS, LegendList, STATUS_COLORS } from '../components/Charts'
import {
  AlertBanner, Badge, Button, DataTable, EmptyState, KpiCard, MiniStat, PageHeader, PageLoader, ProgressBar, SectionCard, StatusBadge,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { cx, fmtDate, fmtNum, fmtPct, fmtShortDate, timeAgo } from '../lib/format'

function StatusStripItem({ icon: Icon, label, value, sub, tone = 'slate', onClick }) {
  const tones = {
    green: 'bg-emerald-50 text-emerald-600', violet: 'bg-violet-50 text-violet-600', amber: 'bg-amber-50 text-amber-600',
    red: 'bg-red-50 text-red-600', blue: 'bg-sky-50 text-sky-600', slate: 'bg-slate-100 text-slate-500',
  }
  const Comp = onClick ? 'button' : 'div'
  return (
    <Comp
      type={onClick ? 'button' : undefined}
      onClick={onClick}
      className={cx('flex items-center gap-3 rounded-2xl border border-slate-200/80 bg-white px-4 py-3.5 text-left shadow-card transition-colors', onClick && 'hover:border-slate-300 hover:bg-slate-50/50')}
    >
      <div className={cx('flex h-9 w-9 shrink-0 items-center justify-center rounded-xl', tones[tone] || tones.slate)}>
        <Icon className="w-[18px] h-[18px]" />
      </div>
      <div className="min-w-0">
        <div className="text-[10.5px] font-semibold uppercase tracking-[0.08em] text-slate-500">{label}</div>
        <div className="mt-0.5 text-[13px] font-bold text-navy-950 truncate flex items-center gap-1.5">{value}</div>
        {sub ? <div className="text-[11px] text-slate-400 truncate leading-snug mt-0.5">{sub}</div> : null}
      </div>
    </Comp>
  )
}

export default function Dashboard() {
  const { token, notify, refreshCore } = useApp()
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [syncing, setSyncing] = useState(false)

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      const res = await apiFetch(token, '/api/dashboard')
      setData(res)
    } catch (e) {
      setError(e.message)
    } finally {
      if (!silent) setLoading(false)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  const syncSap = async () => {
    setSyncing(true)
    try {
      const res = await apiFetch(token, '/api/sap/sync', { method: 'POST' })
      notify(res.message || 'Synchronisation complete.', res.demo ? 'info' : 'success')
      await load(true)
      refreshCore?.()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setSyncing(false)
    }
  }

  if (loading) return <PageLoader label="Loading production dashboard…" />
  if (error && !data) {
    return (
      <div>
        <PageHeader title="Production Command Center" subtitle="Production overview" />
        <AlertBanner tone="red" title="Could not load the dashboard" action={<Button size="sm" variant="secondary" icon={RefreshCw} onClick={() => load()}>Retry</Button>}>
          {error}
        </AlertBanner>
      </div>
    )
  }

  const k = data.kpis || {}
  const charts = data.charts || {}
  const sap = data.sap || {}
  const isDemo = data.data_mode === 'demo'
  const priority = data.priority_orders || []
  const lineData = charts.planned_vs_actual || []
  const statusData = charts.status_distribution || []
  const trend = charts.daily_trend || []
  const pendingData = charts.pending_analysis || []
  const opPerf = (charts.operation_performance || []).slice(0, 6).map((o) => ({
    ...o, short: o.description?.length > 22 ? `${o.description.slice(0, 21)}…` : (o.description || o.operation),
  }))

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Overview"
        title="Production Command Center"
        subtitle="A live view of orders, output and approvals — calculated from your planner data, not fixed sample figures."
        actions={(
          <>
            <Button variant="secondary" icon={RefreshCw} onClick={() => load(true)} disabled={syncing}>Refresh</Button>
            <Button variant="primary" icon={syncing ? RefreshCw : Sparkles} loading={syncing} onClick={syncSap}>
              {isDemo ? 'Refresh demo data' : 'Sync SAP'}
            </Button>
            <Link to="/chat">
              <Button variant="secondary" icon={Sparkles}>Ask the agent</Button>
            </Link>
          </>
        )}
      >
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {isDemo ? (
            <Badge tone="violet" dot><FlaskConical className="w-3 h-3" /> SAP Demo Mode · synthetic data</Badge>
          ) : (
            <Badge tone={sap.connected ? 'green' : 'red'} dot>{sap.connected ? 'SAP Live Mode' : 'SAP Live Mode not connected'}</Badge>
          )}
          <span className="text-[11px] text-slate-400">Figures as of {fmtDate(data.report_date)}</span>
          {data.data_quality_issues > 0 ? (
            <button type="button" onClick={() => navigate('/planning')} className="text-[11px] font-medium text-amber-700 hover:underline">
              {data.data_quality_issues} data quality item{data.data_quality_issues === 1 ? '' : 's'} to review
            </button>
          ) : null}
        </div>
      </PageHeader>

      {!isDemo && !sap.connected ? (
        <AlertBanner tone="amber" title="SAP Live Mode is not connected" action={<Link to="/settings"><Button size="sm" variant="secondary">Integration settings</Button></Link>}>
          {sap.message || 'Live SAP configuration is missing.'} Dashboard figures come from the local planner cache only. No demo data was substituted.
        </AlertBanner>
      ) : null}

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <StatusStripItem
          icon={Server}
          tone={isDemo ? 'violet' : sap.connected ? 'green' : 'red'}
          label="SAP connection"
          value={isDemo ? 'Demo mode' : sap.connected ? 'Live connected' : 'Not configured'}
          sub={sap.adapter_label || sap.adapter || 'Adapter not set'}
          onClick={() => navigate('/settings')}
        />
        <StatusStripItem
          icon={Clock}
          tone="blue"
          label="Last data sync"
          value={data.last_data_sync ? timeAgo(data.last_data_sync) : 'Never'}
          sub={data.last_data_sync ? fmtDate(data.last_data_sync) : 'Use Sync to load orders'}
        />
        <StatusStripItem
          icon={ShieldCheck}
          tone={data.awaiting_approval > 0 ? 'amber' : 'green'}
          label="Orders awaiting approval"
          value={`${data.awaiting_approval} pending proposal${data.awaiting_approval === 1 ? '' : 's'}`}
          sub={data.awaiting_approval > 0 ? 'Review in Approval Center' : 'Nothing waiting for a decision'}
          onClick={() => navigate('/approvals')}
        />
        <StatusStripItem
          icon={Package}
          tone={data.material_shortages_confirmed > 0 ? 'red' : 'green'}
          label="Confirmed material shortages"
          value={`${data.material_shortages_confirmed} order${data.material_shortages_confirmed === 1 ? '' : 's'} short`}
          sub={data.material_shortages_confirmed > 0 ? 'Confirmed by available material data' : 'None confirmed in available data'}
        />
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <KpiCard label="Planned quantity" value={fmtNum(k.planned_quantity ?? 0)} sub={`${fmtNum(k.total_orders ?? 0)} production orders in scope`} icon={ClipboardList} tone="navy" />
        <KpiCard label="Actual quantity" value={fmtNum(k.actual_quantity ?? 0)} sub={`Variance ${Number(k.variance || 0) >= 0 ? '+' : ''}${fmtNum(k.variance ?? 0)} against plan`} icon={Activity} tone="teal" />
        <KpiCard label="Pending quantity" value={fmtNum(k.pending_quantity ?? 0)} sub={`${fmtNum(k.pending_orders ?? 0)} orders still open`} icon={Package} tone="amber" />
        <KpiCard label="Production achievement" value={fmtPct(k.achievement_pct ?? 0)} sub="Actual quantity ÷ planned quantity × 100" icon={Gauge} tone="green" progress={k.achievement_pct ?? 0} />
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <div className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-card">
          <div className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">Total orders</div>
          <div className="mt-1 font-display text-xl font-extrabold text-navy-950 tabular">{fmtNum(k.total_orders ?? 0)}</div>
        </div>
        <div className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-card">
          <div className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">Completed</div>
          <div className="mt-1 font-display text-xl font-extrabold text-emerald-700 tabular">{fmtNum(k.completed_orders ?? 0)}</div>
        </div>
        <div className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-card">
          <div className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">Pending orders</div>
          <div className="mt-1 font-display text-xl font-extrabold text-amber-700 tabular">{fmtNum(k.pending_orders ?? 0)}</div>
        </div>
        <div className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-card">
          <div className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">In progress</div>
          <div className="mt-1 font-display text-xl font-extrabold text-sky-700 tabular">{fmtNum(k.in_progress_orders ?? 0)}</div>
        </div>
        <div className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-card col-span-2 lg:col-span-1">
          <div className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">Delayed · At risk</div>
          <div className="mt-1 font-display text-xl font-extrabold text-red-600 tabular">{fmtNum(k.delayed_orders ?? 0)} <span className="text-sm font-bold text-amber-600">· {fmtNum(k.at_risk_orders ?? 0)}</span></div>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <ChartCard className="xl:col-span-8" title="Planned vs actual by production line" subtitle="Total order quantities grouped by line." height={290}>
          {lineData.length === 0 ? <ChartEmpty /> : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={lineData} margin={{ top: 10, right: 16, left: -6, bottom: 4 }} barGap={4}>
                <CartesianGrid {...GRID_PROPS} />
                <XAxis dataKey="line" tick={AXIS_TICK} axisLine={false} tickLine={false} />
                <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} tickFormatter={(v) => fmtNum(v)} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(148,163,184,0.08)' }} />
                <Legend wrapperStyle={{ fontSize: 12, paddingTop: 8 }} iconType="circle" iconSize={8} />
                <Bar dataKey="planned" name="Planned" fill={CHART.navySoft} radius={[5, 5, 0, 0]} maxBarSize={26} />
                <Bar dataKey="actual" name="Actual" fill={CHART.teal} radius={[5, 5, 0, 0]} maxBarSize={26} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-4" title="Order status distribution" subtitle="Classified from actual vs planned quantity, source status and due date." height={290}>
          {statusData.every((s) => !s.count) ? <ChartEmpty /> : (
            <div className="flex h-full flex-col sm:flex-row xl:flex-col items-center gap-2">
              <div className="h-[170px] w-full max-w-[240px] relative">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={statusData.filter((s) => s.count > 0)} dataKey="count" nameKey="status" innerRadius={52} outerRadius={76} paddingAngle={2} strokeWidth={0}>
                      {statusData.filter((s) => s.count > 0).map((s) => <Cell key={s.status} fill={STATUS_COLORS[s.status] || CHART.slate} />)}
                    </Pie>
                    <Tooltip content={<ChartTooltip />} />
                  </PieChart>
                </ResponsiveContainer>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <div className="font-display text-2xl font-extrabold text-navy-950 tabular leading-none">{fmtNum(k.total_orders ?? 0)}</div>
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400 mt-1">orders</div>
                </div>
              </div>
              <div className="w-full flex-1 px-3">
                <LegendList data={statusData} colors={STATUS_COLORS} labelKey="status" valueKey="count" />
              </div>
            </div>
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-7" title="Daily production trend" subtitle="Recorded output against daily planned output, last 14 days." height={270}>
          {trend.length === 0 ? <ChartEmpty /> : (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={trend} margin={{ top: 10, right: 16, left: -6, bottom: 4 }}>
                <defs>
                  <linearGradient id="dashActual" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={CHART.teal} stopOpacity={0.28} />
                    <stop offset="100%" stopColor={CHART.teal} stopOpacity={0.02} />
                  </linearGradient>
                  <linearGradient id="dashPlanned" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={CHART.navySoft} stopOpacity={0.16} />
                    <stop offset="100%" stopColor={CHART.navySoft} stopOpacity={0.01} />
                  </linearGradient>
                </defs>
                <CartesianGrid {...GRID_PROPS} />
                <XAxis dataKey="date" tick={AXIS_TICK} tickFormatter={fmtShortDate} axisLine={false} tickLine={false} minTickGap={22} />
                <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} tickFormatter={(v) => fmtNum(v)} />
                <Tooltip content={<ChartTooltip labelFormatter={(l) => fmtDate(l, { weekday: 'short', day: '2-digit', month: 'short' })} />} />
                <Legend wrapperStyle={{ fontSize: 12, paddingTop: 8 }} iconType="circle" iconSize={8} />
                <Area type="monotone" dataKey="planned" name="Planned output" stroke={CHART.navySoft} strokeWidth={2} fill="url(#dashPlanned)" dot={false} />
                <Area type="monotone" dataKey="actual" name="Actual output" stroke={CHART.teal} strokeWidth={2.5} fill="url(#dashActual)" dot={false} activeDot={{ r: 4 }} />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-5" title="Pending order analysis" subtitle="Pending quantity grouped by how close the due date is." height={270}>
          {pendingData.every((p) => !p.pending_qty && !p.orders) ? <ChartEmpty /> : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={pendingData} margin={{ top: 10, right: 16, left: -6, bottom: 4 }}>
                <CartesianGrid {...GRID_PROPS} />
                <XAxis dataKey="bucket" tick={{ ...AXIS_TICK, fontSize: 10 }} axisLine={false} tickLine={false} interval={0} />
                <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} tickFormatter={(v) => fmtNum(v)} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(148,163,184,0.08)' }} />
                <Bar dataKey="pending_qty" name="Pending qty" radius={[5, 5, 0, 0]} maxBarSize={38}>
                  {pendingData.map((p, i) => (
                    <Cell key={p.bucket} fill={p.bucket === 'Overdue' ? CHART.red : p.bucket === 'Due today' ? CHART.amber : p.bucket === 'Next 3 days' ? '#fbbf24' : p.bucket === 'No due date' ? CHART.slate : CHART.navySoft} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-7" title="Today's priority orders" subtitle="Open orders ranked by due date, delay and completion gap." height={330}
          action={<Link to="/planning" className="text-xs font-semibold text-brand-700 hover:underline">Full plan</Link>}
        >
          {priority.length === 0 ? (
            <EmptyState icon={CheckCircle2} title="No open priority orders" text="Every order in the current data is complete." className="py-8" />
          ) : (
            <DataTable
              compact
              className="border-0 -mx-1"
              rowKey="order_number"
              rows={priority}
              onRowClick={(row) => navigate(`/sap-orders?order=${row.order_number}`)}
              columns={[
                { key: 'order_number', label: 'Order', render: (r) => <span className="font-bold text-navy-950">{r.order_number}</span> },
                { key: 'description', label: 'Description', render: (r) => <span className="block max-w-[190px] truncate text-slate-600" title={r.description}>{r.description}</span> },
                { key: 'production_line', label: 'Line' },
                { key: 'due_date', label: 'Due', render: (r) => <span className={cx(r.delayed_days > 0 && 'text-red-600 font-semibold')}>{fmtDate(r.due_date, { day: '2-digit', month: 'short' })}</span> },
                { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                { key: 'pending_quantity', label: 'Pending', align: 'right', render: (r) => fmtNum(r.pending_quantity) },
                {
                  key: 'achievement', label: 'Ach. %', align: 'right',
                  render: (r) => (
                    <div className="flex items-center justify-end gap-2">
                      <ProgressBar value={r.achievement_pct} className="w-12" tone={(r.achievement_pct || 0) >= 100 ? 'bg-emerald-500' : 'bg-brand-500'} />
                      <span className="w-11 text-right font-semibold">{fmtPct(r.achievement_pct || 0, 0)}</span>
                    </div>
                  ),
                },
              ]}
            />
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-5" title="Operation-wise open work" subtitle="Open operations per operation step. Counts are confirmed from data." height={330}
          action={<Link to="/operations" className="text-xs font-semibold text-brand-700 hover:underline">Details</Link>}
        >
          {opPerf.length === 0 ? <ChartEmpty text="No operations recorded." /> : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={opPerf} layout="vertical" margin={{ top: 4, right: 26, left: 8, bottom: 4 }}>
                <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" horizontal={false} />
                <XAxis type="number" tick={AXIS_TICK} axisLine={false} tickLine={false} allowDecimals={false} />
                <YAxis type="category" dataKey="short" tick={{ ...AXIS_TICK, fontSize: 10.5 }} width={128} axisLine={false} tickLine={false} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(148,163,184,0.08)' }} />
                <Bar dataKey="open_ops" name="Open operations" fill={CHART.navySoft} radius={[0, 5, 5, 0]} maxBarSize={15}>
                  {opPerf.map((o, i) => <Cell key={i} fill={i === 0 ? CHART.amber : i === 1 ? '#fbbf24' : CHART.navySoft} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>
      </div>
    </div>
  )
}
