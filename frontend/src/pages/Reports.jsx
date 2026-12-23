import { useCallback, useEffect, useState } from 'react'
import {
  AlertTriangle, CalendarRange, CheckCircle2, ClipboardCopy, ClipboardList, Copy, FileSpreadsheet, FileText,
  FlaskConical, Printer, RefreshCw, ShieldAlert, Sparkles, Target,
} from 'lucide-react'
import {
  AlertBanner, Badge, Button, Card, EmptyState, INPUT_CLASS, MiniStat, PageHeader, PageLoader, SegmentedTabs, StatusBadge,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch, downloadWithAuth } from '../lib/api'
import { cx, fmtDate, fmtDateTime, fmtNum, fmtPct } from '../lib/format'

const TYPES = [
  { value: 'daily', label: 'Daily' },
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
]

function todayISO() {
  const d = new Date()
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

function Section({ title, subtitle, icon: Icon, children, className }) {
  return (
    <section className={cx('pt-5 mt-5 border-t border-slate-100 first:border-t-0 first:pt-0 first:mt-0', className)}>
      <div className="mb-2.5">
        <h3 className="font-display text-[14px] font-bold text-navy-950 flex items-center gap-2">
          {Icon ? <Icon className="w-4 h-4 text-brand-600" /> : null} {title}
        </h3>
        {subtitle ? <p className="text-[11.5px] text-slate-500 mt-0.5 leading-relaxed">{subtitle}</p> : null}
      </div>
      {children}
    </section>
  )
}

function MiniTable({ headers, rows, emptyText, renderRow, aligns = [] }) {
  if (!rows || rows.length === 0) {
    return <div className="rounded-xl border border-dashed border-slate-200 px-4 py-4 text-xs text-slate-400">{emptyText}</div>
  }
  return (
    <div className="overflow-auto rounded-xl border border-slate-200 print-scroll">
      <table className="w-full text-left text-xs border-collapse">
        <thead className="bg-slate-50">
          <tr>
            {headers.map((h, i) => (
              <th key={h} className={cx('px-3 py-2 text-[10px] font-bold uppercase tracking-wide text-slate-500 border-b border-slate-200 whitespace-nowrap', aligns[i] === 'right' && 'text-right')}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((r, ri) => (
            <tr key={ri} className="align-top">
              {renderRow(r, ri).map((cell, ci) => (
                <td key={ci} className={cx('px-3 py-2 text-slate-700', aligns[ci] === 'right' && 'text-right tabular', ci === 0 && 'whitespace-nowrap')}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ReportDetail({ report, token, notify }) {
  const [busy, setBusy] = useState('')
  const s = report.summary || {}
  const k = s.kpis || report.kpis || {}
  const period = s.period || {}
  const isDemo = s.data_mode === 'demo'

  const download = async (fmt) => {
    setBusy(fmt)
    try {
      const url = fmt === 'pdf' ? report.pdf_url : report.excel_url
      await downloadWithAuth(token, url, `Production_Report.${fmt === 'pdf' ? 'pdf' : 'xlsx'}`)
      notify(`${fmt === 'pdf' ? 'PDF' : 'Excel'} report download started.`, 'success')
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const copyTeam = async () => {
    const text = report.team_update || s.team_update || ''
    if (!text) { notify('No team update text is stored for this report.', 'warning'); return }
    try {
      await navigator.clipboard.writeText(text)
      notify('Team update copied to the clipboard.', 'success')
    } catch {
      try {
        const ta = document.createElement('textarea')
        ta.value = text
        document.body.appendChild(ta)
        ta.select()
        document.execCommand('copy')
        ta.remove()
        notify('Team update copied to the clipboard.', 'success')
      } catch {
        notify('Could not copy automatically. Select the text manually.', 'error')
      }
    }
  }

  return (
    <div className="print-area rounded-2xl border border-slate-200/80 bg-white shadow-card overflow-hidden">
      <div className="px-5 sm:px-7 py-5 border-b border-slate-100 flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-display text-xl sm:text-[22px] font-extrabold text-navy-950 tracking-tight">{report.title || s.title || 'Production Report'}</h2>
            <Badge tone={isDemo ? 'violet' : 'green'} dot>{isDemo ? 'SAP Demo data' : 'Live data'}</Badge>
          </div>
          <div className="mt-1.5 text-xs text-slate-500">
            {period.label || report.report_date} · Generated {fmtDateTime(report.created_at)} by {report.created_by || 'planner'}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 no-print">
          <Button size="sm" variant="success" icon={FileText} onClick={() => download('pdf')} loading={busy === 'pdf'}>Download PDF</Button>
          <Button size="sm" variant="secondary" icon={FileSpreadsheet} onClick={() => download('xlsx')} loading={busy === 'xlsx'}>Download Excel</Button>
          <Button size="sm" variant="secondary" icon={Copy} onClick={copyTeam}>Copy team update</Button>
          <Button size="sm" variant="secondary" icon={Printer} onClick={() => window.print()}>Print</Button>
        </div>
      </div>

      <div className="px-5 sm:px-7 py-5">
        <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2.5">
          <MiniStat label="Total orders" value={fmtNum(k.total_orders ?? 0)} tone="navy" />
          <MiniStat label="Completed" value={fmtNum(k.completed_orders ?? 0)} tone="green" />
          <MiniStat label="In progress" value={fmtNum(k.in_progress_orders ?? 0)} tone="blue" />
          <MiniStat label="Delayed" value={fmtNum(k.delayed_orders ?? 0)} tone={(k.delayed_orders || 0) > 0 ? 'red' : 'green'} />
          <MiniStat label="Planned qty" value={fmtNum(k.planned_quantity ?? 0)} />
          <MiniStat label="Actual qty" value={fmtNum(k.actual_quantity ?? 0)} tone="green" />
          <MiniStat label="Pending qty" value={fmtNum(k.pending_quantity ?? 0)} tone="amber" />
          <MiniStat label="Achievement" value={fmtPct(k.achievement_pct ?? 0)} tone={(k.achievement_pct || 0) >= 100 ? 'green' : 'blue'} hint={`${fmtNum(k.at_risk_orders ?? 0)} at risk · ${fmtNum(k.on_hold_orders ?? 0)} on hold`} />
        </div>

        {s.period_output ? (
          <Section title="Period output" icon={CalendarRange} subtitle={`Recorded daily output between ${fmtDate(s.period_output.start)} and ${fmtDate(s.period_output.end)}.`}>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
              <MiniStat label="Planned output" value={fmtNum(s.period_output.planned_quantity)} />
              <MiniStat label="Actual output" value={fmtNum(s.period_output.actual_quantity)} tone="green" />
              <MiniStat label="Output achievement" value={fmtPct(s.period_output.achievement_pct ?? 0)} tone="blue" />
              <MiniStat label="Variance" value={`${Number(s.period_output.actual_quantity || 0) - Number(s.period_output.planned_quantity || 0) >= 0 ? '+' : ''}${fmtNum((s.period_output.actual_quantity || 0) - (s.period_output.planned_quantity || 0))}`} />
            </div>
          </Section>
        ) : null}

        {s.planned_vs_actual ? (
          <Section title="Planned vs actual" icon={Target} subtitle="Actual production against plan by team or production line.">
            <div className="mb-3 grid grid-cols-2 sm:grid-cols-5 gap-2.5">
              <MiniStat label="Planned" value={fmtNum(s.planned_vs_actual.planned_quantity ?? 0)} />
              <MiniStat label="Actual" value={fmtNum(s.planned_vs_actual.actual_quantity ?? 0)} tone="green" />
              <MiniStat label="Pending" value={fmtNum(s.planned_vs_actual.pending_quantity ?? 0)} tone="amber" />
              <MiniStat label="Variance" value={`${Number(s.planned_vs_actual.variance || 0) >= 0 ? '+' : ''}${fmtNum(s.planned_vs_actual.variance ?? 0)}`} />
              <MiniStat label="Achievement" value={fmtPct(s.planned_vs_actual.achievement_pct ?? 0)} tone="blue" />
            </div>
            <MiniTable
              headers={['Team / line', 'Planned', 'Actual', 'Pending', 'Variance', 'Achievement']}
              rows={s.planned_vs_actual.by_team || []}
              emptyText="No team data."
              aligns={['left', 'right', 'right', 'right', 'right', 'right']}
              renderRow={(t) => [
                <span className="font-semibold text-navy-950">{t.team}</span>,
                fmtNum(t.planned_quantity), fmtNum(t.actual_quantity), fmtNum(t.pending_quantity),
                `${Number(t.variance || 0) >= 0 ? '+' : ''}${fmtNum(t.variance ?? 0)}`, fmtPct(t.achievement_pct ?? 0),
              ]}
            />
          </Section>
        ) : null}

        {s.team_summary ? (
          <Section title="Team-wise summary" icon={ClipboardList} subtitle="Orders, status counts and output by team or production line.">
            <MiniTable
              headers={['Team / line', 'Orders', 'Completed', 'In progress', 'Delayed', 'Planned', 'Actual', 'Pending', 'Achievement']}
              rows={s.team_summary || []}
              emptyText="No team data."
              aligns={['left', 'right', 'right', 'right', 'right', 'right', 'right', 'right', 'right']}
              renderRow={(t) => [
                <span className="font-semibold text-navy-950">{t.team}</span>,
                t.orders, t.completed_orders, t.in_progress_orders,
                <span className={t.delayed_orders > 0 ? 'font-semibold text-red-600' : ''}>{t.delayed_orders}</span>,
                fmtNum(t.planned_quantity), fmtNum(t.actual_quantity), fmtNum(t.pending_quantity), fmtPct(t.achievement_pct ?? 0),
              ]}
            />
          </Section>
        ) : null}

        {s.next_day_plan ? (
          <Section title={`Next-day plan (${fmtDate(s.next_day_plan.date)})`} icon={CalendarRange} subtitle="Finite-capacity plan from open orders in priority order. Remaining quantity stays in the backlog.">
            <div className="mb-3 flex flex-wrap gap-2 text-xs text-slate-600">
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">Planned qty <b className="text-navy-950 tabular">{fmtNum(s.next_day_plan.total_planned_qty ?? 0)}</b></span>
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">Total pending <b className="text-navy-950 tabular">{fmtNum(s.next_day_plan.total_pending_qty ?? 0)}</b></span>
            </div>
            <MiniTable
              headers={['#', 'Order', 'Description', 'Line', 'Due', 'Pending', 'Plan qty', 'Backlog after', 'Note']}
              rows={s.next_day_plan.orders || []}
              emptyText={s.next_day_plan.message || 'No open pending quantity to allocate.'}
              aligns={['left', 'left', 'left', 'left', 'left', 'right', 'right', 'right', 'left']}
              renderRow={(o) => [
                o.rank, <span className="font-bold text-navy-950">{o.order_number}</span>,
                <span className="block min-w-[130px] max-w-[210px] whitespace-normal">{o.description}</span>,
                o.production_line || '—', fmtDate(o.due_date, { day: '2-digit', month: 'short' }),
                fmtNum(o.pending_quantity), <span className="font-semibold text-navy-950">{fmtNum(o.planned_qty_tomorrow)}</span>,
                fmtNum(o.backlog_after_tomorrow), <span className="block min-w-[160px] max-w-[240px] whitespace-normal text-slate-500">{o.note}</span>,
              ]}
            />
          </Section>
        ) : null}

        <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
          <Section title="Pending orders" icon={ClipboardList} subtitle="Open orders with pending work, highest delay first.">
            <MiniTable
              headers={['Order', 'Description', 'Line', 'Due', 'Status', 'Pending qty', 'Delay']}
              rows={s.pending_orders || []}
              emptyText="No pending orders."
              aligns={['left', 'left', 'left', 'left', 'left', 'right', 'right']}
              renderRow={(o) => [
                <span className="font-bold text-navy-950">{o.order_number}</span>,
                <span className="block min-w-[120px] max-w-[190px] whitespace-normal">{o.description}</span>,
                o.production_line || '—', fmtDate(o.due_date, { day: '2-digit', month: 'short' }),
                <StatusBadge status={o.status} />, fmtNum(o.pending_quantity), o.delayed_days > 0 ? `${o.delayed_days}d` : '—',
              ]}
            />
          </Section>
          <Section title="Completed orders" icon={CheckCircle2} subtitle="Orders at or above the completion threshold.">
            <MiniTable
              headers={['Order', 'Description', 'Line', 'Due', 'Planned', 'Actual', 'Achievement']}
              rows={s.completed_orders || []}
              emptyText="No completed orders."
              aligns={['left', 'left', 'left', 'left', 'right', 'right', 'right']}
              renderRow={(o) => [
                <span className="font-bold text-navy-950">{o.order_number}</span>,
                <span className="block min-w-[120px] max-w-[190px] whitespace-normal">{o.description}</span>,
                o.production_line || '—', fmtDate(o.due_date, { day: '2-digit', month: 'short' }),
                fmtNum(o.planned_quantity), fmtNum(o.actual_quantity), fmtPct(o.achievement_pct ?? 0),
              ]}
            />
          </Section>
        </div>

        <Section title="Delayed orders" icon={AlertTriangle} subtitle="Incomplete orders past their due date.">
          <MiniTable
            headers={['Order', 'Description', 'Line', 'Due', 'Status', 'Pending qty', 'Delay']}
            rows={s.delayed_orders || []}
            emptyText="No delayed orders."
            aligns={['left', 'left', 'left', 'left', 'left', 'right', 'right']}
            renderRow={(o) => [
              <span className="font-bold text-navy-950">{o.order_number}</span>,
              <span className="block min-w-[140px] max-w-[230px] whitespace-normal">{o.description}</span>,
              o.production_line || '—', <span className="font-medium text-red-600">{fmtDate(o.due_date)}</span>,
              <StatusBadge status={o.status} />, fmtNum(o.pending_quantity), <Badge tone="red">{o.delayed_days} day{o.delayed_days === 1 ? '' : 's'}</Badge>,
            ]}
          />
        </Section>

        <Section title="Priority action items" icon={ClipboardList} subtitle="Top ranked open orders and recommended next steps. Recommendations do not change any record.">
          <MiniTable
            headers={['#', 'Order', 'Description', 'Line', 'Due', 'Status', 'Pending', 'Suggested action']}
            rows={s.priority_actions || []}
            emptyText="No open priority actions."
            aligns={['left', 'left', 'left', 'left', 'left', 'left', 'right', 'left']}
            renderRow={(a) => [
              <span className="font-semibold text-slate-500">{a.rank}</span>,
              <span className="font-bold text-navy-950">{a.order_number}</span>,
              <span className="block min-w-[150px] max-w-[220px] whitespace-normal">{a.description}</span>,
              a.production_line || '—',
              fmtDate(a.due_date, { day: '2-digit', month: 'short' }),
              <StatusBadge status={a.status} />,
              fmtNum(a.pending_quantity),
              <span className="block min-w-[220px] whitespace-normal leading-relaxed text-slate-600">{a.suggested_action}</span>,
            ]}
          />
        </Section>

        <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
          <Section title="Operation-wise pending status" icon={ClipboardList} subtitle="Open operations grouped by step. Counts are confirmed from data.">
            <MiniTable
              headers={['Operation', 'Work center', 'Open', 'Not started', 'In progress', 'On hold', 'Pending qty']}
              rows={s.operation_pending || []}
              emptyText="No open operations."
              aligns={['left', 'left', 'right', 'right', 'right', 'right', 'right']}
              renderRow={(o) => [
                <span className="block min-w-[150px] max-w-[220px] whitespace-normal">{o.operation}</span>,
                o.work_center || '—',
                o.open_ops,
                o.pending_ops,
                o.in_progress_ops,
                o.on_hold_ops,
                fmtNum(o.pending_qty),
              ]}
            />
          </Section>

          <Section title="Material-related issues" icon={AlertTriangle} subtitle="Only confirmed material issues are listed. Unconfirmed shortages are never invented.">
            {(s.material_issues || []).length === 0 ? (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 px-4 py-3 text-xs text-emerald-800 flex items-start gap-2">
                <CheckCircle2 className="w-4 h-4 mt-px shrink-0 text-emerald-600" />
                No material-related issue is confirmed by the available data.
              </div>
            ) : (
              <MiniTable
                headers={['Order', 'Description', 'Shortage', 'Available', 'Required', 'Source']}
                rows={s.material_issues}
                aligns={['left', 'left', 'right', 'right', 'right', 'left']}
                renderRow={(m) => [
                  <span className="font-bold text-navy-950">{m.order_number}</span>,
                  <span className="block min-w-[130px] max-w-[200px] whitespace-normal">{m.description}</span>,
                  <span className="font-semibold text-red-600">{fmtNum(m.shortage_qty)}</span>,
                  fmtNum(m.available_qty),
                  fmtNum(m.required_qty),
                  m.source || 'SAP',
                ]}
              />
            )}
          </Section>
        </div>

        <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
          <Section title="Overdue orders" icon={AlertTriangle} subtitle="Incomplete orders past the due date.">
            <MiniTable
              headers={['Order', 'Description', 'Due date', 'Delay', 'Pending qty']}
              rows={s.overdue_orders || []}
              emptyText="No overdue orders."
              aligns={['left', 'left', 'left', 'right', 'right']}
              renderRow={(o) => [
                <span className="font-bold text-navy-950">{o.order_number}</span>,
                <span className="block min-w-[140px] max-w-[230px] whitespace-normal">{o.description}</span>,
                <span className="text-red-600 font-medium">{fmtDate(o.due_date)}</span>,
                <Badge tone="red">{o.delayed_days} day{o.delayed_days === 1 ? '' : 's'}</Badge>,
                fmtNum(o.pending_quantity),
              ]}
            />
          </Section>

          <Section title="Orders at risk" icon={Target} subtitle="Open orders due inside the configured risk window.">
            <MiniTable
              headers={['Order', 'Description', 'Due date', 'Status', 'Pending qty']}
              rows={s.at_risk_orders || []}
              emptyText="No orders in the risk window."
              aligns={['left', 'left', 'left', 'left', 'right']}
              renderRow={(o) => [
                <span className="font-bold text-navy-950">{o.order_number}</span>,
                <span className="block min-w-[140px] max-w-[230px] whitespace-normal">{o.description}</span>,
                fmtDate(o.due_date),
                <StatusBadge status={o.status} />,
                fmtNum(o.pending_quantity),
              ]}
            />
          </Section>
        </div>

        <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
          <Section title="Exceptions and data quality" icon={ShieldAlert} subtitle="Confirmed findings that need review before action.">
            <MiniTable
              headers={['Severity', 'Entity', 'Reference', 'Finding']}
              rows={s.exceptions || []}
              emptyText="No data quality exceptions were found."
              renderRow={(e) => [
                <Badge tone={e.severity === 'error' || e.severity === 'critical' ? 'red' : e.severity === 'warning' ? 'amber' : 'slate'}>{e.severity}</Badge>,
                e.entity,
                e.reference,
                <span className="block min-w-[180px] whitespace-normal leading-relaxed">{e.issue}</span>,
              ]}
            />
          </Section>

          <Section title="Remarks" icon={FileText} subtitle="Context stored with this report at generation time.">
            <ul className="space-y-1.5">
              {(s.remarks || []).map((r, i) => (
                <li key={i} className="flex items-start gap-2 text-xs text-slate-600 leading-relaxed">
                  <span className="mt-[7px] h-1 w-1 rounded-full bg-slate-400 shrink-0" /> <span>{r}</span>
                </li>
              ))}
              {(s.remarks || []).length === 0 ? <li className="text-xs text-slate-400">No remarks recorded.</li> : null}
            </ul>
          </Section>
        </div>

        <Section title="Team status update" icon={ClipboardCopy} subtitle="Ready to paste into a shift handover message or email."
          className="print:break-inside-avoid"
        >
          <div className="relative rounded-xl border border-navy-900/10 bg-navy-950 text-slate-100 p-4 pr-12">
            <pre className="whitespace-pre-wrap break-words font-sans text-[12.5px] leading-relaxed">{report.team_update || s.team_update || 'No team update text.'}</pre>
            <button
              type="button"
              onClick={copyTeam}
              title="Copy team update"
              className="no-print absolute right-3 top-3 inline-flex h-8 w-8 items-center justify-center rounded-lg bg-white/10 text-slate-200 hover:bg-white/20 transition-colors"
            >
              <Copy className="w-4 h-4" />
            </button>
          </div>
        </Section>

        <div className="mt-5 pt-4 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-slate-400">
          <span>{isDemo ? 'Data source: SAP Demo Mode (synthetic sample data — not live SAP).' : 'Data source: SAP Live Mode.'} Generated by AI Production Planner v1.0.</span>
          <span>Report ID {report.id}</span>
        </div>
      </div>
    </div>
  )
}

export default function Reports() {
  const { token, notify } = useApp()
  const [reports, setReports] = useState([])
  const [activeId, setActiveId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [loadingList, setLoadingList] = useState(true)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [type, setType] = useState('daily')
  const [reportDate, setReportDate] = useState(todayISO())
  const [generating, setGenerating] = useState(false)
  const [formError, setFormError] = useState('')
  const [pageError, setPageError] = useState('')

  const openReport = useCallback(async (id) => {
    setActiveId(id)
    setLoadingDetail(true)
    try {
      setDetail(await apiFetch(token, `/api/reports/${id}`))
    } catch (e) {
      notify(e.message, 'error')
      setDetail(null)
    } finally {
      setLoadingDetail(false)
    }
  }, [token, notify])

  const loadList = useCallback(async (preferId = null, silent = false) => {
    if (!silent) setLoadingList(true)
    setPageError('')
    try {
      const res = await apiFetch(token, '/api/reports')
      const items = res.items || []
      setReports(items)
      const target = preferId || (items[0]?.id ?? null)
      if (target) {
        if (target !== activeId || !detail) await openReport(target)
      } else {
        setActiveId(null)
        setDetail(null)
      }
    } catch (e) {
      setPageError(e.message)
    } finally {
      if (!silent) setLoadingList(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, openReport])

  useEffect(() => { loadList() }, [loadList])

  const generate = async () => {
    setGenerating(true)
    setFormError('')
    try {
      const rep = await apiFetch(token, '/api/reports/generate', { method: 'POST', body: { report_type: type, report_date: reportDate } })
      setReports((prev) => [rep, ...prev.filter((r) => r.id !== rep.id)])
      setActiveId(rep.id)
      setDetail(rep)
      notify(`${rep.title} generated with Excel and PDF downloads.`, 'success')
    } catch (e) {
      setFormError(e.message)
    } finally {
      setGenerating(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="no-print">
        <PageHeader
          eyebrow="Reporting"
          title="Daily Reports"
          subtitle="Generate management-ready daily, weekly and monthly production reports with Excel, PDF, print and a copy-ready team update."
          actions={<Button variant="secondary" icon={RefreshCw} onClick={() => loadList(null, true)} disabled={loadingList}>Refresh reports</Button>}
        />

        {pageError ? <AlertBanner tone="red" title="Could not load saved reports">{pageError}</AlertBanner> : null}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[320px_minmax(0,1fr)] gap-4 items-start">
        <div className="space-y-4 no-print xl:sticky xl:top-20">
          <Card className="p-4">
            <div className="flex items-center gap-2 mb-3">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-50 text-brand-700"><Sparkles className="w-4 h-4" /></div>
              <div>
                <div className="font-display text-sm font-bold text-navy-950">Generate a report</div>
                <div className="text-[11px] text-slate-500">Saved to the list and ready to download.</div>
              </div>
            </div>
            {formError ? <AlertBanner tone="red" title="Report generation failed" className="mb-3">{formError}</AlertBanner> : null}
            <div className="space-y-3">
              <div>
                <span className="block text-xs font-semibold text-slate-600 mb-1.5">Report type</span>
                <SegmentedTabs options={TYPES} value={type} onChange={setType} className="w-full" />
              </div>
              <div>
                <span className="block text-xs font-semibold text-slate-600 mb-1.5">Report date (period end)</span>
                <input type="date" className={INPUT_CLASS} value={reportDate} onChange={(e) => setReportDate(e.target.value)} />
                <div className="mt-1.5 text-[11px] text-slate-400 leading-relaxed">
                  {type === 'daily' ? 'Daily covers this date.' : type === 'weekly' ? 'Weekly covers the 7-day period ending on this date.' : 'Monthly covers the calendar month of this date.'}
                </div>
              </div>
              <Button icon={FileText} onClick={generate} loading={generating} className="w-full">Generate report</Button>
              <div className="text-[11px] text-slate-400 leading-relaxed">
                Order figures are a snapshot at generation time. Output totals use recorded daily output for the selected period.
              </div>
            </div>
          </Card>

          <Card className="overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
              <div className="text-[11px] font-bold uppercase tracking-[0.08em] text-slate-500">Saved reports</div>
              <Badge tone="slate">{reports.length}</Badge>
            </div>
            {loadingList ? (
              <div className="p-4 space-y-2">{[1, 2, 3].map((i) => <div key={i} className="skeleton h-14 rounded-xl" />)}</div>
            ) : reports.length === 0 ? (
              <div className="p-4 text-xs text-slate-400 text-center">No saved reports yet. Generate your first report above.</div>
            ) : (
              <div className="p-2 space-y-1 max-h-[420px] overflow-y-auto">
                {reports.map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => openReport(r.id)}
                    className={cx(
                      'w-full text-left rounded-xl border px-3 py-2.5 transition-colors',
                      r.id === activeId ? 'border-navy-200 bg-navy-50/60' : 'border-transparent hover:bg-slate-50',
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-navy-950 truncate">{r.title}</span>
                      <Badge tone={r.report_type === 'daily' ? 'blue' : r.report_type === 'weekly' ? 'violet' : 'amber'}>{r.report_type}</Badge>
                    </div>
                    <div className="mt-1 text-[11px] text-slate-400 truncate">{fmtDate(r.report_date)} · {r.created_by || 'planner'} · {fmtDateTime(r.created_at)}</div>
                  </button>
                ))}
              </div>
            )}
          </Card>
        </div>

        <div className="min-w-0">
          {loadingList && !detail ? (
            <Card className="p-6"><PageLoader label="Loading reports…" /></Card>
          ) : loadingDetail && !detail ? (
            <Card className="p-6"><PageLoader label="Opening report…" /></Card>
          ) : detail ? (
            <>
              {loadingDetail ? <div className="mb-2 text-[11px] text-slate-400 flex items-center gap-1.5"><RefreshCw className="w-3 h-3 animate-spin" /> Updating preview…</div> : null}
              <ReportDetail report={detail} token={token} notify={notify} />
            </>
          ) : (
            <Card>
              <EmptyState
                icon={FileText}
                title="Generate your first production report"
                text="Pick daily, weekly or monthly on the left and select a date. The report includes KPIs, priority actions, operation pending status, confirmed material issues, exceptions and a team update."
                action={<Button icon={FileText} onClick={generate} loading={generating}>Generate {type} report</Button>}
              />
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}
