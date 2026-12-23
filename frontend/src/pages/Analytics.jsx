import { useCallback, useEffect, useState } from 'react'
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { Activity, BarChart3, Gauge, Package, RefreshCw, Sparkles, TrendingUp } from 'lucide-react'
import { AXIS_TICK, CHART, ChartCard, ChartEmpty, ChartTooltip, GRID_PROPS, LegendList, STATUS_COLORS } from '../components/Charts'
import {
  AlertBanner, Badge, Button, DataTable, EmptyState, KpiCard, PageHeader, PageLoader, ProgressBar, SectionCard, StatusBadge,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { cx, fmtDate, fmtNum, fmtPct, fmtShortDate } from '../lib/format'

export default function Analytics() {
  const { token } = useApp()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      setData(await apiFetch(token, '/api/analytics'))
    } catch (e) {
      setError(e.message)
    } finally {
      if (!silent) setLoading(false)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  if (loading) return <PageLoader label="Calculating production analytics…" />
  if (error && !data) {
    return (
      <div>
        <PageHeader title="Analytics" subtitle="Trends and performance" />
        <AlertBanner tone="red" title="Could not load analytics" action={<Button size="sm" variant="secondary" icon={RefreshCw} onClick={() => load()}>Retry</Button>}>{error}</AlertBanner>
      </div>
    )
  }

  const k = data.kpis || {}
  const trend = data.daily_trend || []
  const statusData = data.status_distribution || []
  const weeks = data.output_by_week || []
  const pendingData = data.pending_analysis || []
  const lines = data.lines || []
  const ops = (data.operation_performance || []).slice(0, 8)
  const exceptions = data.exceptions || []

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Analytics"
        title="Production Analytics"
        subtitle="Trends, output, line performance and pending analysis calculated from recorded orders, operations and daily output."
        actions={(
          <>
            <Button variant="secondary" icon={RefreshCw} onClick={() => load(true)} loading={loading}>Refresh</Button>
            <Badge tone={data.data_mode === 'demo' ? 'violet' : 'green'} dot>{data.data_mode === 'demo' ? 'Demo data' : 'Live data'}</Badge>
          </>
        )}
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <KpiCard label="Planned quantity" value={fmtNum(k.planned_quantity ?? 0)} sub="Total order plan" icon={BarChart3} tone="navy" />
        <KpiCard label="Actual quantity" value={fmtNum(k.actual_quantity ?? 0)} sub={`Variance ${Number(k.variance || 0) >= 0 ? '+' : ''}${fmtNum(k.variance ?? 0)}`} icon={Activity} tone="teal" />
        <KpiCard label="Achievement" value={fmtPct(k.achievement_pct ?? 0)} sub="Actual ÷ planned × 100" icon={Gauge} tone="green" progress={k.achievement_pct ?? 0} />
        <KpiCard label="Pending quantity" value={fmtNum(k.pending_quantity ?? 0)} sub={`${fmtNum(k.pending_orders ?? 0)} open orders · ${fmtNum(k.delayed_orders ?? 0)} delayed`} icon={Package} tone="amber" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <ChartCard className="xl:col-span-8" title="Daily production trend" subtitle="Recorded output vs planned output for the last 14 days." height={300}>
          {trend.length === 0 ? <ChartEmpty /> : (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={trend} margin={{ top: 10, right: 18, left: -4, bottom: 4 }}>
                <defs>
                  <linearGradient id="anActual" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={CHART.teal} stopOpacity={0.3} />
                    <stop offset="100%" stopColor={CHART.teal} stopOpacity={0.02} />
                  </linearGradient>
                  <linearGradient id="anPlanned" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={CHART.navySoft} stopOpacity={0.16} />
                    <stop offset="100%" stopColor={CHART.navySoft} stopOpacity={0.01} />
                  </linearGradient>
                </defs>
                <CartesianGrid {...GRID_PROPS} />
                <XAxis dataKey="date" tick={AXIS_TICK} tickFormatter={fmtShortDate} axisLine={false} tickLine={false} minTickGap={24} />
                <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} tickFormatter={(v) => fmtNum(v)} />
                <Tooltip content={<ChartTooltip labelFormatter={(l) => fmtDate(l, { weekday: 'short', day: '2-digit', month: 'short' })} />} />
                <Legend wrapperStyle={{ fontSize: 12, paddingTop: 8 }} iconType="circle" iconSize={8} />
                <Area type="monotone" dataKey="planned" name="Planned output" stroke={CHART.navySoft} strokeWidth={2} fill="url(#anPlanned)" dot={false} />
                <Area type="monotone" dataKey="actual" name="Actual output" stroke={CHART.teal} strokeWidth={2.5} fill="url(#anActual)" dot={false} activeDot={{ r: 4 }} />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-4" title="Order status distribution" subtitle="Current classification of all orders." height={300}>
          {statusData.every((s) => !s.count) ? <ChartEmpty /> : (
            <div className="flex h-full flex-col sm:flex-row xl:flex-col items-center gap-2">
              <div className="relative h-[170px] w-full max-w-[240px]">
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
              <div className="w-full flex-1 px-3"><LegendList data={statusData} colors={STATUS_COLORS} labelKey="status" valueKey="count" /></div>
            </div>
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-6" title="Output by week" subtitle="Recorded daily output grouped by ISO week (last 8 weeks)." height={280}>
          {weeks.length === 0 ? <ChartEmpty text="No daily output records yet." /> : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={weeks} margin={{ top: 10, right: 18, left: -4, bottom: 4 }} barGap={4}>
                <CartesianGrid {...GRID_PROPS} />
                <XAxis dataKey="week" tick={AXIS_TICK} axisLine={false} tickLine={false} />
                <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} tickFormatter={(v) => fmtNum(v)} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(148,163,184,0.08)' }} />
                <Legend wrapperStyle={{ fontSize: 12, paddingTop: 8 }} iconType="circle" iconSize={8} />
                <Bar dataKey="planned" name="Planned output" fill={CHART.navySoft} radius={[5, 5, 0, 0]} maxBarSize={24} />
                <Bar dataKey="actual" name="Actual output" fill={CHART.teal} radius={[5, 5, 0, 0]} maxBarSize={24} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-6" title="Pending order analysis" subtitle="Open pending quantity divided by due-date window." height={280}>
          {pendingData.every((p) => !p.pending_qty && !p.orders) ? <ChartEmpty /> : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={pendingData} margin={{ top: 10, right: 18, left: -4, bottom: 4 }}>
                <CartesianGrid {...GRID_PROPS} />
                <XAxis dataKey="bucket" tick={{ ...AXIS_TICK, fontSize: 10.5 }} axisLine={false} tickLine={false} interval={0} />
                <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} tickFormatter={(v) => fmtNum(v)} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(148,163,184,0.08)' }} />
                <Bar dataKey="pending_qty" name="Pending qty" radius={[5, 5, 0, 0]} maxBarSize={40}>
                  {pendingData.map((p) => (
                    <Cell key={p.bucket} fill={p.bucket === 'Overdue' ? CHART.red : p.bucket === 'Due today' ? CHART.amber : p.bucket === 'Next 3 days' ? '#fbbf24' : p.bucket === 'No due date' ? CHART.slate : CHART.navySoft} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard className="xl:col-span-7" title="Planned vs actual by production line" subtitle="Quantity totals grouped by line." height={290}>
          {lines.length === 0 ? <ChartEmpty /> : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={lines} margin={{ top: 10, right: 18, left: -4, bottom: 4 }} barGap={4}>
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

        <SectionCard className="xl:col-span-5" title="Operation performance" subtitle="Open work and completion by operation step." icon={TrendingUp}>
          {ops.length === 0 ? <EmptyState title="No operations recorded" className="py-8" /> : (
            <DataTable
              compact
              rowKey={(r) => r.operation}
              rows={ops}
              columns={[
                {
                  key: 'operation', label: 'Operation', className: 'max-w-[220px]',
                  render: (r) => (
                    <div>
                      <div className="font-semibold text-navy-950 truncate" title={r.operation}>{r.description || r.operation}</div>
                      <div className="text-[10.5px] text-slate-400 mt-0.5">Op {r.operation_number} · {r.work_center || 'No WC'}</div>
                    </div>
                  ),
                },
                { key: 'open_ops', label: 'Open', align: 'right', render: (r) => <span className={r.open_ops > 0 ? 'font-semibold text-amber-700' : 'text-slate-400'}>{r.open_ops}/{r.total_ops}</span> },
                { key: 'pending_qty', label: 'Pending qty', align: 'right', render: (r) => fmtNum(r.pending_qty) },
                {
                  key: 'achievement_pct', label: 'Ach. %', align: 'right',
                  render: (r) => (
                    <div className="flex items-center justify-end gap-2 min-w-[86px]">
                      <ProgressBar value={r.achievement_pct} className="w-11" tone={(r.achievement_pct || 0) >= 100 ? 'bg-emerald-500' : 'bg-brand-500'} />
                      <span className="w-9 text-right tabular">{fmtPct(r.achievement_pct ?? 0, 0)}</span>
                    </div>
                  ),
                },
              ]}
            />
          )}
        </SectionCard>

        <SectionCard className="xl:col-span-12" title="Line performance" subtitle="Order count, quantities and achievement for every production line." icon={BarChart3}
          action={<Badge tone={exceptions.length ? 'amber' : 'green'}>{exceptions.length} data exception{exceptions.length === 1 ? '' : 's'}</Badge>}
        >
          {lines.length === 0 ? <EmptyState title="No production lines in the current data" /> : (
            <DataTable
              rowKey="line"
              rows={lines}
              columns={[
                { key: 'line', label: 'Production line', render: (r) => <span className="font-bold text-navy-950">{r.line}</span> },
                { key: 'orders', label: 'Orders', align: 'right', render: (r) => fmtNum(r.orders) },
                { key: 'completed', label: 'Completed', align: 'right', render: (r) => <span className="text-emerald-700 font-medium">{fmtNum(r.completed)}</span> },
                { key: 'delayed', label: 'Delayed', align: 'right', render: (r) => r.delayed > 0 ? <Badge tone="red">{r.delayed}</Badge> : <span className="text-slate-400">0</span> },
                { key: 'planned', label: 'Planned qty', align: 'right', render: (r) => fmtNum(r.planned) },
                { key: 'actual', label: 'Actual qty', align: 'right', render: (r) => fmtNum(r.actual) },
                { key: 'pending', label: 'Pending qty', align: 'right', render: (r) => <span className="font-semibold text-navy-950">{fmtNum(r.pending)}</span> },
                {
                  key: 'achievement_pct', label: 'Achievement', align: 'right',
                  render: (r) => (
                    <div className="flex items-center justify-end gap-2 min-w-[130px]">
                      <ProgressBar value={r.achievement_pct} className="w-20" tone={(r.achievement_pct || 0) >= 100 ? 'bg-emerald-500' : r.delayed > 0 ? 'bg-amber-500' : 'bg-brand-500'} />
                      <span className="w-12 text-right font-semibold tabular">{fmtPct(r.achievement_pct ?? 0, 1)}</span>
                    </div>
                  ),
                },
              ]}
            />
          )}
        </SectionCard>
      </div>
    </div>
  )
}
