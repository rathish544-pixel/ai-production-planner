import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  AlertTriangle, ArrowDownRight, ArrowRight, ArrowUpRight, CalendarRange, CheckCircle2, ChevronRight,
  Gauge, Layers, ListChecks, Minus, RefreshCw, ShieldAlert, Sparkles, Target, TrendingDown, TrendingUp,
} from 'lucide-react'
import {
  AlertBanner, Badge, Button, DataTable, EmptyState, KpiCard, MiniStat, PageHeader, PageLoader,
  ProgressBar, SectionCard, SegmentedTabs, StatusBadge,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { cx, fmtDate, fmtNum, fmtPct, statusTone, titleCase } from '../lib/format'

const TABS = [
  { value: 'today', label: 'Today' },
  { value: 'risk', label: 'Overdue & Risk' },
  { value: 'priority', label: 'Priority List' },
  { value: 'capacity', label: 'Bottlenecks & Capacity' },
  { value: 'targets', label: 'Shifts & Tomorrow' },
  { value: 'exceptions', label: 'Exceptions' },
]

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function PriorityTable({ rows, onOpen }) {
  if (!rows.length) return <EmptyState icon={CheckCircle2} title="No open orders" text="There are no open orders to prioritise." />
  return (
    <DataTable
      rowKey="order_number"
      rows={rows}
      onRowClick={(r) => onOpen(r.order_number)}
      columns={[
        { key: 'order_number', label: 'Order', render: (r) => <span className="font-bold text-navy-950 whitespace-nowrap">{r.order_number}</span> },
        { key: 'description', label: 'Description', render: (r) => <span className="block max-w-[200px] truncate text-slate-700" title={r.description}>{r.description}</span> },
        { key: 'production_line', label: 'Line', render: (r) => <span className="whitespace-nowrap">{r.production_line || '—'}</span> },
        { key: 'due_date', label: 'Due', render: (r) => <span className={cx('whitespace-nowrap', r.delayed_days > 0 && 'text-red-600 font-semibold')}>{fmtDate(r.due_date, { day: '2-digit', month: 'short' })}</span> },
        { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
        { key: 'pending_quantity', label: 'Pending', align: 'right', render: (r) => fmtNum(r.pending_quantity) },
        { key: 'delayed_days', label: 'Delay', align: 'right', render: (r) => r.delayed_days > 0 ? <span className="text-red-600 font-semibold">{r.delayed_days}d</span> : <span className="text-slate-400">—</span> },
        { key: 'priority_score', label: 'Score', align: 'right', render: (r) => fmtNum(r.priority_score, 1) },
      ]}
    />
  )
}

export default function Planning() {
  const { token } = useApp()
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [tab, setTab] = useState('today')

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      setData(await apiFetch(token, '/api/planning/overview'))
    } catch (e) {
      setError(e.message)
    } finally {
      if (!silent) setLoading(false)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  if (loading) return <PageLoader label="Building the daily production plan…" />
  if (error && !data) {
    return (
      <div>
        <PageHeader title="Production Planning" subtitle="Daily plan and priorities" />
        <AlertBanner tone="red" title="Could not load the planning overview" action={<Button size="sm" variant="secondary" icon={RefreshCw} onClick={() => load()}>Retry</Button>}>{error}</AlertBanner>
      </div>
    )
  }

  const k = data.kpis || {}
  const compare = data.compare || {}
  const capacity = data.capacity || { available: false, lines: [] }
  const rules = data.rules || {}
  const bottlenecks = data.bottlenecks || []
  const exceptions = data.exceptions || []
  const todayPlan = data.today_plan || []
  const overdue = data.overdue || []
  const atRisk = data.at_risk || []
  const revised = data.revised_priority || []
  const shiftTargets = data.shift_targets || { available: false, lines: [], totals: [], shifts: [] }
  const tomorrowPlan = data.tomorrow_plan || { orders: [], lines: [], shifts: [] }
  const workCenterLoading = data.work_center_loading || []
  const openOrder = (no) => navigate(`/sap-orders?order=${no}`)
  const change = Number(compare.change || 0)
  const ChangeIcon = change > 0 ? ArrowUpRight : change < 0 ? ArrowDownRight : Minus

  const tabOptions = TABS.map((t) => ({
    ...t,
    count: t.value === 'today' ? todayPlan.length : t.value === 'risk' ? overdue.length + atRisk.length : t.value === 'priority' ? revised.length : t.value === 'exceptions' ? exceptions.length : undefined,
  }))

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Planning engine"
        title="Production Planning Board"
        subtitle="Today's focus, overdue risk, bottlenecks and capacity — computed from order quantities, due dates and configurable rules."
        actions={(
          <>
            <Button variant="secondary" icon={RefreshCw} onClick={() => load(true)}>Refresh</Button>
            <Button variant="primary" icon={Sparkles} onClick={() => navigate('/chat?q=' + encodeURIComponent("Show today's production plan and suggest a revised priority list."))}>Plan with the agent</Button>
          </>
        )}
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <KpiCard label="Open orders" value={fmtNum(k.pending_orders ?? 0)} sub={`${fmtNum(k.total_orders ?? 0)} orders in total`} icon={Layers} tone="navy" />
        <KpiCard label="Overdue orders" value={fmtNum(overdue.length)} sub="Past due and not complete" icon={AlertTriangle} tone="red" />
        <KpiCard label="At risk" value={fmtNum(atRisk.length)} sub={`Due within ${rules.risk_window_days ?? 3} day(s)`} icon={Target} tone="amber" />
        <KpiCard label="Pending quantity" value={fmtNum(k.pending_quantity ?? 0)} sub={`Achievement ${fmtPct(k.achievement_pct ?? 0)}`} icon={Gauge} tone="teal" progress={k.achievement_pct ?? 0} />
      </div>

      <SegmentedTabs options={tabOptions} value={tab} onChange={setTab} />

      {tab === 'today' ? (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <SectionCard
            className="xl:col-span-8"
            title="Today's production plan"
            subtitle="Open orders that are due today, overdue, or due inside the risk window. Ranked by priority score."
            icon={CalendarRange}
            action={<Badge tone="amber">{todayPlan.length} focus order{todayPlan.length === 1 ? '' : 's'}</Badge>}
          >
            {todayPlan.length === 0 ? (
              <EmptyState icon={CheckCircle2} title="Nothing due or overdue right now" text="No open order is due today, overdue, or inside the risk window. Check the priority list for upcoming work." />
            ) : (
              <PriorityTable rows={todayPlan} onOpen={openOrder} />
            )}
            <div className="mt-3 text-[11px] text-slate-400 leading-relaxed">
              Focus rule: due date on or before today, or overdue, or due within {rules.risk_window_days ?? 3} day(s). The list does not change SAP data.
            </div>
          </SectionCard>

          <div className="xl:col-span-4 space-y-4">
            <SectionCard title="Today vs yesterday output" icon={change > 0 ? TrendingUp : change < 0 ? TrendingDown : Minus}>
              <div className="grid grid-cols-2 gap-2.5">
                <MiniStat label="Today recorded" value={fmtNum(compare.today_quantity ?? 0)} tone="green" hint={fmtDate(compare.today_date, { day: '2-digit', month: 'short' })} />
                <MiniStat label="Yesterday" value={fmtNum(compare.yesterday_quantity ?? 0)} hint={fmtDate(compare.yesterday_date, { day: '2-digit', month: 'short' })} />
              </div>
              <div className={cx(
                'mt-3 flex items-center justify-between rounded-xl border px-3.5 py-3',
                change > 0 ? 'border-emerald-200 bg-emerald-50/60' : change < 0 ? 'border-red-200 bg-red-50/60' : 'border-slate-200 bg-slate-50',
              )}>
                <div className="flex items-center gap-2">
                  <ChangeIcon className={cx('w-5 h-5', change > 0 ? 'text-emerald-600' : change < 0 ? 'text-red-600' : 'text-slate-500')} />
                  <div>
                    <div className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">Change</div>
                    <div className={cx('font-display text-lg font-extrabold tabular', change > 0 ? 'text-emerald-700' : change < 0 ? 'text-red-600' : 'text-slate-700')}>
                      {change > 0 ? '+' : ''}{fmtNum(change)}
                    </div>
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">Percent</div>
                  <div className="font-display text-base font-bold text-navy-950 tabular">{compare.change_pct === null || compare.change_pct === undefined ? 'n/a' : `${compare.change_pct > 0 ? '+' : ''}${compare.change_pct}%`}</div>
                </div>
              </div>
              <p className="mt-2 text-[11px] text-slate-400 leading-relaxed">Uses recorded daily output. If nothing is recorded today yet, the change is shown against yesterday's record.</p>
            </SectionCard>

            <SectionCard title="Capacity snapshot" icon={Gauge} action={<button type="button" onClick={() => setTab('capacity')} className="text-[11px] font-semibold text-brand-700 hover:underline">Details</button>}>
              {!capacity.available ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-4 text-xs text-slate-500 leading-relaxed">
                  {capacity.message || 'No capacity data is configured.'}
                </div>
              ) : (capacity.lines || []).length === 0 ? (
                <div className="text-xs text-slate-500">No open pending quantity on lines with capacity data.</div>
              ) : (
                <div className="space-y-3">
                  {capacity.lines.slice(0, 4).map((l) => (
                    <div key={l.line}>
                      <div className="flex items-center justify-between gap-2 text-xs mb-1">
                        <span className="font-semibold text-navy-950 truncate">{l.line}</span>
                        <div className="flex items-center gap-2 shrink-0">
                          <span className="tabular font-semibold text-slate-700">{fmtPct(l.load_pct, 0)} load</span>
                          <StatusBadge status={l.status} />
                        </div>
                      </div>
                      <ProgressBar value={l.load_pct} tone={l.load_pct > 100 ? 'bg-red-500' : l.load_pct > 85 ? 'bg-amber-500' : 'bg-brand-500'} />
                    </div>
                  ))}
                </div>
              )}
            </SectionCard>

            <SectionCard title="Top bottleneck" icon={ShieldAlert} action={<button type="button" onClick={() => setTab('capacity')} className="text-[11px] font-semibold text-brand-700 hover:underline">All</button>}>
              {bottlenecks.length === 0 ? (
                <div className="text-xs text-slate-500">No open operations are recorded.</div>
              ) : (
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-sm font-bold text-navy-950 leading-snug">{bottlenecks[0].operation}</div>
                      <div className="text-[11px] text-slate-500 mt-0.5">Work center {bottlenecks[0].work_center || '—'}</div>
                    </div>
                    <Badge tone="amber">{bottlenecks[0].open_ops} open</Badge>
                  </div>
                  <div className="mt-2.5 rounded-lg bg-slate-50 border border-slate-200/70 px-3 py-2 text-[11.5px] text-slate-700"><span className="font-semibold text-navy-950">Confirmed: </span>{bottlenecks[0].confirmed_issue}</div>
                  <div className="mt-2 text-[11px] text-slate-500 leading-relaxed"><span className="font-semibold text-slate-600">Possible cause (unconfirmed): </span>{bottlenecks[0].possible_cause}</div>
                </div>
              )}
            </SectionCard>
          </div>
        </div>
      ) : null}

      {tab === 'risk' ? (
        <div className="space-y-4">
          <SectionCard title="Overdue production orders" subtitle="Incomplete orders past their due date. Delay days = current date − due date." icon={AlertTriangle} action={<Badge tone="red">{overdue.length}</Badge>}>
            {overdue.length === 0 ? <EmptyState icon={CheckCircle2} title="No overdue orders" text="No open order is past its due date." className="py-8" /> : (
              <DataTable
                rowKey="order_number"
                rows={overdue}
                onRowClick={(r) => openOrder(r.order_number)}
                columns={[
                  { key: 'order_number', label: 'Order', render: (r) => <span className="font-bold text-navy-950">{r.order_number}</span> },
                  { key: 'description', label: 'Description', render: (r) => <span className="block max-w-[260px] truncate text-slate-700" title={r.description}>{r.description}</span> },
                  { key: 'production_line', label: 'Line' },
                  { key: 'due_date', label: 'Due date', render: (r) => <span className="text-red-600 font-semibold whitespace-nowrap">{fmtDate(r.due_date)}</span> },
                  { key: 'delayed_days', label: 'Delay', align: 'right', render: (r) => <Badge tone="red">{r.delayed_days} day{r.delayed_days === 1 ? '' : 's'}</Badge> },
                  { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                  { key: 'pending_quantity', label: 'Pending qty', align: 'right', render: (r) => <span className="font-semibold">{fmtNum(r.pending_quantity)}</span> },
                ]}
              />
            )}
          </SectionCard>

          <SectionCard title="Orders at risk of missing the due date" subtitle={`Open orders due within the next ${rules.risk_window_days ?? 3} day(s), not yet overdue.`} icon={Target} action={<Badge tone="amber">{atRisk.length}</Badge>}>
            {atRisk.length === 0 ? <EmptyState icon={CheckCircle2} title="No orders in the risk window" text="No open order is due inside the configured risk window." className="py-8" /> : (
              <DataTable
                rowKey="order_number"
                rows={atRisk}
                onRowClick={(r) => openOrder(r.order_number)}
                columns={[
                  { key: 'order_number', label: 'Order', render: (r) => <span className="font-bold text-navy-950">{r.order_number}</span> },
                  { key: 'description', label: 'Description', render: (r) => <span className="block max-w-[260px] truncate text-slate-700" title={r.description}>{r.description}</span> },
                  { key: 'production_line', label: 'Line' },
                  { key: 'due_date', label: 'Due date', render: (r) => <span className="font-semibold text-amber-700 whitespace-nowrap">{fmtDate(r.due_date)}</span> },
                  { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                  { key: 'pending_quantity', label: 'Pending qty', align: 'right', render: (r) => <span className="font-semibold">{fmtNum(r.pending_quantity)}</span> },
                  {
                    key: 'achievement_pct', label: 'Achievement', align: 'right',
                    render: (r) => (
                      <div className="flex items-center justify-end gap-2">
                        <ProgressBar value={r.achievement_pct} className="w-14" tone={(r.achievement_pct || 0) >= 100 ? 'bg-emerald-500' : 'bg-brand-500'} />
                        <span className="w-11 text-right tabular font-medium">{fmtPct(r.achievement_pct ?? 0, 0)}</span>
                      </div>
                    ),
                  },
                ]}
              />
            )}
          </SectionCard>
        </div>
      ) : null}

      {tab === 'priority' ? (
        <SectionCard
          title="Suggested revised priority list"
          subtitle="Ranked by overdue days, due date, completion gap and hold status. Suggested actions are recommendations — no SAP or Excel change is made here."
          icon={ListChecks}
          action={<Badge tone="navy">Top {revised.length}</Badge>}
        >
          {revised.length === 0 ? <EmptyState icon={CheckCircle2} title="No open orders to prioritise" /> : (
            <DataTable
              rowKey="order_number"
              rows={revised}
              onRowClick={(r) => openOrder(r.order_number)}
              columns={[
                {
                  key: 'rank', label: '#', width: '48px',
                  render: (r) => <span className={cx('inline-flex h-6 w-6 items-center justify-center rounded-lg text-[11px] font-bold tabular', r.rank <= 3 ? 'bg-navy-900 text-white' : 'bg-slate-100 text-slate-600')}>{r.rank}</span>,
                },
                { key: 'order_number', label: 'Order', render: (r) => <span className="font-bold text-navy-950 whitespace-nowrap">{r.order_number}</span> },
                { key: 'description', label: 'Description', render: (r) => <span className="block max-w-[190px] truncate text-slate-700" title={r.description}>{r.description}</span> },
                { key: 'production_line', label: 'Line', render: (r) => <span className="whitespace-nowrap">{r.production_line || '—'}</span> },
                { key: 'due_date', label: 'Due', render: (r) => <span className={cx('whitespace-nowrap', r.delayed_days > 0 && 'text-red-600 font-semibold')}>{fmtDate(r.due_date, { day: '2-digit', month: 'short' })}</span> },
                { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                { key: 'pending_quantity', label: 'Pending', align: 'right', render: (r) => fmtNum(r.pending_quantity) },
                { key: 'delayed_days', label: 'Delay', align: 'right', render: (r) => r.delayed_days > 0 ? <span className="font-semibold text-red-600">{r.delayed_days}d</span> : '—' },
                { key: 'priority_score', label: 'Score', align: 'right', render: (r) => fmtNum(r.priority_score, 1) },
                { key: 'suggested_action', label: 'Suggested action', className: 'min-w-[260px] max-w-[340px] whitespace-normal leading-relaxed text-slate-600' },
              ]}
            />
          )}
          <div className="mt-3 text-[11px] text-slate-400">Scores recalculate when orders, quantities, due dates or rules change. Data issues can lower confidence — review exceptions.</div>
        </SectionCard>
      ) : null}

      {tab === 'capacity' ? (
        <div className="space-y-4">
          <SectionCard
            title="Production capacity analysis"
            subtitle={capacity.available ? capacity.message : 'Capacity analysis uses the line capacities and working days set in Settings.'}
            icon={Gauge}
            action={<Button size="sm" variant="secondary" onClick={() => navigate('/settings')}>Capacity settings</Button>}
          >
            {!capacity.available ? (
              <AlertBanner tone="blue" title="Capacity data is not configured">
                {capacity.message || 'Add line capacities in Settings to compare required daily output against available capacity.'}
              </AlertBanner>
            ) : (
              <>
                <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-xl border border-slate-200 bg-slate-50/60 px-3.5 py-2.5 text-[11.5px] text-slate-500">
                  <span>Risk window <b className="text-navy-900">{rules.risk_window_days ?? 3} day(s)</b></span>
                  <span>Completion threshold <b className="text-navy-900">{rules.completion_threshold_pct ?? 100}%</b></span>
                  <span>Default daily capacity <b className="text-navy-900">{fmtNum(rules.default_daily_capacity ?? 0)}</b></span>
                  <span>Working days <b className="text-navy-900">{(rules.working_days || []).map((d) => DAYS[d]).join(', ')}</b></span>
                  {capacity.unassigned_pending_qty > 0 ? <span className="text-amber-700">Unassigned / zero-capacity pending <b>{fmtNum(capacity.unassigned_pending_qty)}</b></span> : null}
                </div>
                {(capacity.lines || []).length === 0 ? (
                  <EmptyState icon={Gauge} title="No line load to calculate" text="There is no open pending quantity on lines with a positive capacity." />
                ) : (
                  <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                    {capacity.lines.map((l) => (
                      <div key={l.line} className="rounded-xl border border-slate-200 bg-white p-4">
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="font-display text-sm font-bold text-navy-950">{l.line}</div>
                            <div className="text-[11px] text-slate-500 mt-0.5">{l.orders} order{l.orders === 1 ? '' : 's'} with pending work</div>
                          </div>
                          <StatusBadge status={l.status} />
                        </div>
                        <div className="mt-3 flex items-end justify-between">
                          <div>
                            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Required load</div>
                            <div className={cx('font-display text-2xl font-extrabold tabular leading-none mt-1', l.load_pct > 100 ? 'text-red-600' : l.load_pct > 85 ? 'text-amber-600' : 'text-emerald-700')}>{fmtPct(l.load_pct, 0)}</div>
                          </div>
                          <div className="text-right text-[11px] text-slate-500">
                            <div>Required/day <b className="text-navy-900 tabular">{fmtNum(l.required_per_day, 1)}</b></div>
                            <div>Capacity/day <b className="text-navy-900 tabular">{fmtNum(l.capacity_per_day, 1)}</b></div>
                          </div>
                        </div>
                        <ProgressBar value={Math.min(l.load_pct, 100)} className="mt-3" trackClassName="h-2" tone={l.load_pct > 100 ? 'bg-red-500' : l.load_pct > 85 ? 'bg-amber-500' : 'bg-brand-500'} />
                        <div className="mt-3 flex items-center gap-4 text-[11px] text-slate-500">
                          <span>Pending qty <b className="text-navy-900 tabular">{fmtNum(l.pending_qty)}</b></span>
                          {l.overdue_orders > 0 ? <span className="text-red-600 font-medium">{l.overdue_orders} overdue order{l.overdue_orders === 1 ? '' : 's'}</span> : null}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                {capacity.assumption ? <div className="mt-3 text-[11px] text-slate-400 leading-relaxed">Assumption: {capacity.assumption} This is a planning estimate, not a confirmed capacity commitment.</div> : null}
              </>
            )}
          </SectionCard>

          <SectionCard
            title="Operation-wise bottleneck analysis"
            subtitle="Open operations ranked by count and pending quantity. Confirmed facts and possible causes are kept separate."
            icon={ShieldAlert}
          >
            {bottlenecks.length === 0 ? <EmptyState icon={CheckCircle2} title="No open operations" text="Every recorded operation is complete." /> : (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                {bottlenecks.map((b, i) => (
                  <div key={b.operation} className="rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-[10px] font-bold uppercase tracking-wide text-slate-400">Rank {i + 1} · Op {b.operation_number}</div>
                        <div className="font-display text-sm font-bold text-navy-950 mt-0.5">{b.description || b.operation}</div>
                        <div className="text-[11px] text-slate-500 mt-0.5">Work center {b.work_center || '—'}</div>
                      </div>
                      <Badge tone={b.open_ops >= 3 ? 'red' : 'amber'}>{b.open_ops} open of {b.total_ops}</Badge>
                    </div>
                    <div className="mt-3 rounded-lg bg-slate-50 border border-slate-200/70 px-3 py-2 text-xs text-slate-700"><span className="font-semibold text-navy-950">Confirmed: </span>{b.confirmed_issue}</div>
                    <div className="mt-2 flex items-start gap-1.5 text-[11.5px] text-slate-500 leading-relaxed">
                      <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0 text-amber-500" />
                      <span><span className="font-semibold text-slate-600">Possible cause (unconfirmed): </span>{b.possible_cause}</span>
                    </div>
                    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500">
                      <span>Not started <b className="text-navy-900">{b.pending_ops}</b></span>
                      <span>In progress <b className="text-navy-900">{b.in_progress_ops}</b></span>
                      <span>On hold <b className="text-navy-900">{b.on_hold_ops}</b></span>
                      <span>Pending qty <b className="text-navy-900 tabular">{fmtNum(b.pending_qty)}</b></span>
                      <span>Share <b className="text-navy-900">{fmtPct(b.share_of_open_ops_pct ?? 0, 0)}</b></span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </SectionCard>
        </div>
      ) : null}

      {tab === 'targets' ? (
        <div className="space-y-4">
          <SectionCard
            title="Shift-wise daily production targets"
            subtitle={shiftTargets.available ? shiftTargets.message : 'Daily targets use line capacities and shift shares from Settings.'}
            icon={Target}
            action={<Button size="sm" variant="secondary" onClick={() => navigate('/settings')}>Shift settings</Button>}
          >
            {!shiftTargets.available ? (
              <AlertBanner tone="blue" title="Daily shift targets are not available">
                {shiftTargets.message || 'Add line or default daily capacity in Settings to calculate shift targets.'}
              </AlertBanner>
            ) : (
              <>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 mb-4">
                  {(shiftTargets.totals || []).map((s) => (
                    <MiniStat key={s.shift} label={`${s.shift} (${fmtNum(s.share_pct, 1)}%)`} value={fmtNum(s.target_qty)} hint={`Capacity ${fmtNum(s.capacity_qty)}`} tone="blue" />
                  ))}
                </div>
                <DataTable
                  rowKey={(r) => r.line}
                  rows={shiftTargets.lines || []}
                  columns={[
                    { key: 'line', label: 'Line', render: (r) => <span className="font-semibold text-navy-950">{r.line}</span> },
                    { key: 'required_per_day', label: 'Required / day', align: 'right', render: (r) => fmtNum(r.required_per_day) },
                    { key: 'capacity_per_day', label: 'Capacity / day', align: 'right', render: (r) => fmtNum(r.capacity_per_day) },
                    { key: 'load_pct', label: 'Load', align: 'right', render: (r) => fmtPct(r.load_pct, 0) },
                    { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                    ...(shiftTargets.shifts || []).map((s, i) => ({
                      key: `shift_${i}`, label: `${s.name} target`, align: 'right',
                      render: (r) => fmtNum(r.shifts?.[i]?.target_qty ?? 0),
                    })),
                  ]}
                />
                <div className="mt-3 text-[11px] text-slate-400 leading-relaxed">Targets are the required daily quantity split by shift share. They depend on configured capacity and do not guarantee that capacity exists.</div>
              </>
            )}
          </SectionCard>

          <SectionCard
            title={`Tomorrow's production plan${tomorrowPlan.date ? ` (${fmtDate(tomorrowPlan.date)})` : ''}`}
            subtitle="Open orders are ranked by priority and allocated to each line's daily capacity. Remaining quantity stays in the backlog."
            icon={CalendarRange}
            action={<Badge tone={tomorrowPlan.available ? 'blue' : 'amber'}>{tomorrowPlan.orders?.length || 0} order{(tomorrowPlan.orders?.length || 0) === 1 ? '' : 's'}</Badge>}
          >
            <div className="mb-3 flex flex-wrap items-center gap-2 text-[11.5px] text-slate-500">
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">Planned qty <b className="text-navy-900 tabular">{fmtNum(tomorrowPlan.total_planned_qty ?? 0)}</b></span>
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">Total pending <b className="text-navy-900 tabular">{fmtNum(tomorrowPlan.total_pending_qty ?? 0)}</b></span>
            </div>
            {!(tomorrowPlan.orders || []).length ? (
              <EmptyState icon={CheckCircle2} title="No open pending quantity" text="There is no open pending quantity for tomorrow's plan." />
            ) : (
              <DataTable
                rowKey="order_number"
                rows={tomorrowPlan.orders || []}
                onRowClick={(r) => openOrder(r.order_number)}
                columns={[
                  { key: 'rank', label: '#', render: (r) => <span className="font-semibold text-slate-500">{r.rank}</span> },
                  { key: 'order_number', label: 'Order', render: (r) => <span className="font-bold text-navy-950 whitespace-nowrap">{r.order_number}</span> },
                  { key: 'production_line', label: 'Line', render: (r) => r.production_line || '—' },
                  { key: 'due_date', label: 'Due', render: (r) => fmtDate(r.due_date, { day: '2-digit', month: 'short' }) },
                  { key: 'pending_quantity', label: 'Pending', align: 'right', render: (r) => fmtNum(r.pending_quantity) },
                  { key: 'planned_qty_tomorrow', label: 'Plan tomorrow', align: 'right', render: (r) => <span className="font-semibold text-navy-900">{fmtNum(r.planned_qty_tomorrow)}</span> },
                  { key: 'backlog_after_tomorrow', label: 'Backlog after', align: 'right', render: (r) => fmtNum(r.backlog_after_tomorrow) },
                  { key: 'note', label: 'Note', className: 'min-w-[200px] whitespace-normal text-slate-500' },
                ]}
              />
            )}
          </SectionCard>

          <SectionCard
            title="Work center loading"
            subtitle="Open work by work center from synced operation records. This shows workload counts and quantities, not a time-based capacity percentage."
            icon={Layers}
            action={<Badge tone="slate">{workCenterLoading.length} work center{workCenterLoading.length === 1 ? '' : 's'}</Badge>}
          >
            {workCenterLoading.length === 0 ? (
              <EmptyState icon={Layers} title="No work center data" text="No operations with a work center are recorded." />
            ) : (
              <DataTable
                rowKey="work_center"
                rows={workCenterLoading}
                columns={[
                  { key: 'work_center', label: 'Work center', render: (r) => <span className="font-semibold text-navy-950">{r.work_center}</span> },
                  { key: 'order_count', label: 'Orders', align: 'right' },
                  { key: 'open_ops', label: 'Open ops', align: 'right' },
                  { key: 'in_progress_ops', label: 'In progress', align: 'right' },
                  { key: 'on_hold_ops', label: 'On hold', align: 'right' },
                  { key: 'pending_qty', label: 'Pending qty', align: 'right', render: (r) => fmtNum(r.pending_qty) },
                  { key: 'achievement_pct', label: 'Ach. %', align: 'right', render: (r) => fmtPct(r.achievement_pct ?? 0, 0) },
                ]}
              />
            )}
          </SectionCard>
        </div>
      ) : null}

      {tab === 'exceptions' ? (
        <div className="space-y-4">
          <SectionCard
            title="Data quality and confirmed exceptions"
            subtitle="Missing values, inconsistent quantities, duplicate order numbers and confirmed material shortages. Only confirmed findings are listed."
            icon={ShieldAlert}
            action={<Badge tone={exceptions.length ? 'amber' : 'green'}>{exceptions.length} item{exceptions.length === 1 ? '' : 's'}</Badge>}
          >
            {exceptions.length === 0 ? (
              <EmptyState icon={CheckCircle2} title="No data quality exceptions" text="The current orders and operations pass the configured checks." />
            ) : (
              <DataTable
                rowKey={(r, i) => `${r.entity}-${r.reference}-${i}`}
                rows={exceptions}
                columns={[
                  { key: 'severity', label: 'Severity', render: (r) => <Badge tone={statusTone(r.severity)} dot>{titleCase(r.severity)}</Badge> },
                  { key: 'entity', label: 'Entity', render: (r) => <span className="font-semibold text-navy-950 whitespace-nowrap">{r.entity}</span> },
                  {
                    key: 'reference', label: 'Reference',
                    render: (r) => ['production order', 'order'].includes(String(r.entity).toLowerCase()) && r.reference !== '-'
                      ? <button type="button" className="font-semibold text-brand-700 hover:underline whitespace-nowrap" onClick={() => openOrder(r.reference)}>{r.reference}</button>
                      : <span className="whitespace-nowrap">{r.reference}</span>,
                  },
                  { key: 'issue', label: 'Finding', className: 'min-w-[260px] whitespace-normal leading-relaxed' },
                ]}
              />
            )}
            <div className="mt-3 text-[11px] text-slate-400 leading-relaxed">
              Fix source records in SAP or in the workbook before relying on affected figures. The planner never invents a reason for a delay or shortage.
            </div>
          </SectionCard>
        </div>
      ) : null}
    </div>
  )
}
