import { CheckCircle2, Download, FileSpreadsheet, FileText, FlaskConical, Info, Lightbulb, TriangleAlert, XCircle } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useApp } from '../context/AppContext'
import { downloadWithAuth } from '../lib/api'
import { cx, fmtDate, fmtNum, fmtPct, statusTone } from '../lib/format'
import ApprovalCard from './ApprovalCard'
import { Badge, Button, Card, StatusBadge } from './ui'

const NUMERIC_KEYS = new Set([
  'planned_quantity', 'actual_quantity', 'pending_quantity', 'achievement_pct', 'planned_qty', 'actual_qty',
  'pending_qty', 'delay_days', 'delayed_days', 'priority_score', 'priority', 'planned', 'actual', 'pending',
  'open_ops', 'total_ops', 'completed_ops', 'orders', 'shortage_qty', 'available_qty', 'required_qty',
  'active_orders', 'delayed_orders', 'at_risk_orders', 'planned_output', 'actual_output', 'share_of_open_ops_pct',
])
const PERCENT_KEYS = new Set(['achievement_pct', 'completion_rate_pct', 'progress_pct', 'share_of_open_ops_pct', 'load_pct'])
const DATE_KEYS = new Set(['due_date', 'start_date', 'end_date', 'report_date'])
const LONG_TEXT_KEYS = new Set(['suggested_action', 'confirmed_issue', 'possible_cause', 'issue', 'remarks', 'description', 'message'])
const STATUS_KEYS = new Set(['status', 'severity', 'priority'])

function cellValue(key, value) {
  if (value === null || value === undefined || value === '') return <span className="text-slate-300">—</span>
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (DATE_KEYS.has(key)) return fmtDate(value)
  if (PERCENT_KEYS.has(key)) return typeof value === 'number' ? fmtPct(value, 1) : value
  if (NUMERIC_KEYS.has(key) && typeof value === 'number') return fmtNum(value, 2)
  return String(value)
}

function TableBlock({ block }) {
  const columns = block.columns || []
  const rows = block.rows || []
  if (!rows.length) {
    return (
      <div className="rounded-xl border border-dashed border-slate-200 p-5 text-center text-xs text-slate-400">
        {block.empty_text || 'No records found.'}
      </div>
    )
  }
  return (
    <div className="rounded-xl border border-slate-200 overflow-hidden bg-white">
      <div className="flex items-center justify-between gap-2 px-3.5 py-2.5 bg-slate-50/80 border-b border-slate-200">
        <div className="text-xs font-bold text-navy-950">{block.title || 'Results'}</div>
        <Badge tone="slate">{block.total ?? rows.length} row{(block.total ?? rows.length) === 1 ? '' : 's'}</Badge>
      </div>
      <div className="overflow-auto max-h-[360px]">
        <table className="w-full text-left text-xs border-collapse">
          <thead className="sticky top-0 z-10 bg-white">
            <tr>
              {columns.map((c) => (
                <th key={c.key} className={cx('border-b border-slate-200 bg-slate-50/95 px-3 py-2 text-[10px] font-bold uppercase tracking-wide text-slate-500 whitespace-nowrap', c.align === 'right' && 'text-right')}>
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((row, i) => (
              <tr key={i} className="hover:bg-slate-50/60">
                {columns.map((c) => {
                  const val = row[c.key]
                  const long = LONG_TEXT_KEYS.has(c.key) || (typeof val === 'string' && val.length > 55)
                  return (
                    <td key={c.key} className={cx('px-3 py-2 align-top text-slate-700', c.align === 'right' && 'text-right tabular font-medium whitespace-nowrap', long ? 'min-w-[220px] max-w-[340px] whitespace-normal leading-relaxed' : 'whitespace-nowrap')}>
                      {STATUS_KEYS.has(c.key) && typeof val === 'string' ? (
                        <StatusBadge status={val} tone={statusTone(val)} />
                      ) : c.key === 'order_number' ? (
                        <span className="font-semibold text-navy-900">{val}</span>
                      ) : cellValue(c.key, val)}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

const KPI_TONES = {
  green: 'text-emerald-700 bg-emerald-50/60 border-emerald-100',
  red: 'text-red-700 bg-red-50/60 border-red-100',
  amber: 'text-amber-800 bg-amber-50/60 border-amber-100',
  blue: 'text-sky-700 bg-sky-50/60 border-sky-100',
  navy: 'text-navy-950 bg-slate-50 border-slate-200',
  neutral: 'text-navy-950 bg-slate-50 border-slate-200',
}

function KpisBlock({ block }) {
  const items = block.items || []
  return (
    <div>
      {block.title ? <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-400 mb-2">{block.title}</div> : null}
      <div className={cx('grid gap-2', items.length <= 3 ? 'grid-cols-2 sm:grid-cols-3' : items.length === 4 ? 'grid-cols-2 sm:grid-cols-4' : 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-5')}>
        {items.map((it, i) => (
          <div key={i} className={cx('rounded-xl border px-3 py-2.5 min-w-0', KPI_TONES[it.tone] || KPI_TONES.neutral)}>
            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{it.label}</div>
            <div className="mt-1 font-display text-[17px] font-extrabold leading-tight tabular break-words">{it.value}</div>
            {it.hint ? <div className="mt-1 text-[10.5px] opacity-70 leading-snug">{it.hint}</div> : null}
          </div>
        ))}
      </div>
    </div>
  )
}

const NOTE_TONES = {
  info: { box: 'border-sky-200 bg-sky-50/60 text-sky-950', icon: 'text-sky-600', Icon: Info },
  success: { box: 'border-emerald-200 bg-emerald-50/60 text-emerald-950', icon: 'text-emerald-600', Icon: CheckCircle2 },
  warning: { box: 'border-amber-200 bg-amber-50/70 text-amber-950', icon: 'text-amber-600', Icon: TriangleAlert },
  error: { box: 'border-red-200 bg-red-50/70 text-red-950', icon: 'text-red-600', Icon: XCircle },
  demo: { box: 'border-violet-200 bg-violet-50/60 text-violet-950', icon: 'text-violet-600', Icon: FlaskConical },
  tip: { box: 'border-slate-200 bg-slate-50 text-slate-800', icon: 'text-brand-600', Icon: Lightbulb },
}

function NoteBlock({ block }) {
  const tone = block.tone || 'info'
  const s = NOTE_TONES[tone] || NOTE_TONES.info
  return (
    <div className={cx('flex items-start gap-3 rounded-xl border px-3.5 py-3', s.box)}>
      <s.Icon className={cx('w-4 h-4 shrink-0 mt-0.5', s.icon)} />
      <div className="min-w-0 flex-1">
        {block.title ? <div className="text-xs font-bold mb-1 flex items-center gap-2">{block.title}{tone === 'demo' ? <Badge tone="violet">DEMO DATA</Badge> : null}</div> : null}
        <div className="text-[13px] leading-relaxed whitespace-pre-line break-words">{block.text}</div>
      </div>
    </div>
  )
}

function DownloadBlock({ block }) {
  const { token, notify } = useApp()
  const [busy, setBusy] = useState(false)
  const isExcel = /\.(xlsx|xls|csv)$/i.test(block.filename || block.url || '')
  const click = async () => {
    setBusy(true)
    try {
      await downloadWithAuth(token, block.url, block.filename || 'download')
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
      <div className="flex items-center gap-3 min-w-0">
        <div className={cx('flex h-10 w-10 shrink-0 items-center justify-center rounded-xl', isExcel ? 'bg-emerald-50 text-emerald-600' : 'bg-red-50 text-red-500')}>
          {isExcel ? <FileSpreadsheet className="w-5 h-5" /> : <FileText className="w-5 h-5" />}
        </div>
        <div className="min-w-0">
          <div className="text-[13px] font-semibold text-navy-950 truncate">{block.title || block.filename}</div>
          <div className="text-[11px] text-slate-500 truncate">{block.description || block.filename}</div>
        </div>
      </div>
      <Button size="sm" variant="secondary" icon={Download} onClick={click} loading={busy}>Download</Button>
    </div>
  )
}

function ReportBlock({ block }) {
  const { token, notify } = useApp()
  const navigate = useNavigate()
  const [busy, setBusy] = useState('')
  const report = block.report || {}
  const k = report.kpis || {}
  const download = async (fmt) => {
    setBusy(fmt)
    try {
      await downloadWithAuth(token, fmt === 'pdf' ? report.pdf_url : report.excel_url, `Production_Report.${fmt === 'pdf' ? 'pdf' : 'xlsx'}`)
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(report.team_update || '')
      notify('Team update copied to the clipboard.', 'success')
    } catch {
      notify('Could not copy. Open Daily Reports and copy it from there.', 'warning')
    }
  }
  return (
    <Card className="overflow-hidden border-navy-100">
      <div className="bg-gradient-to-br from-navy-900 to-navy-800 px-4 py-3.5 text-white">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-brand-100/80">Generated report</div>
            <div className="font-display text-base font-bold mt-0.5">{report.title || 'Production report'}</div>
            <div className="text-[11px] text-white/60 mt-0.5">{report.report_date} · {report.created_by}</div>
          </div>
          {report.kpis ? <Badge tone="navy" className="bg-white/10 text-white ring-white/20">Saved to Daily Reports</Badge> : null}
        </div>
      </div>
      <div className="p-4 space-y-3">
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          {[
            ['Orders', fmtNum(k.total_orders ?? 0)],
            ['Planned', fmtNum(k.planned_quantity ?? 0)],
            ['Actual', fmtNum(k.actual_quantity ?? 0)],
            ['Achievement', fmtPct(k.achievement_pct ?? 0)],
          ].map(([label, val]) => (
            <div key={label} className="rounded-xl bg-slate-50 border border-slate-200/70 px-3 py-2">
              <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
              <div className="mt-0.5 font-display font-extrabold text-navy-950 tabular">{val}</div>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="success" icon={FileText} onClick={() => download('pdf')} loading={busy === 'pdf'}>PDF</Button>
          <Button size="sm" variant="secondary" icon={FileSpreadsheet} onClick={() => download('xlsx')} loading={busy === 'xlsx'}>Excel</Button>
          <Button size="sm" variant="secondary" icon={Download} onClick={copy}>Copy team update</Button>
          <Button size="sm" variant="ghost" onClick={() => navigate('/reports')}>Open Daily Reports</Button>
        </div>
      </div>
    </Card>
  )
}

export default function BlockRenderer({ block, onApprovalChanged }) {
  if (!block || typeof block !== 'object') return null
  if (block.type === 'table') return <TableBlock block={block} />
  if (block.type === 'kpis') return <KpisBlock block={block} />
  if (block.type === 'note') return <NoteBlock block={block} />
  if (block.type === 'approval' && block.approval) return <ApprovalCard approval={block.approval} onChanged={onApprovalChanged} />
  if (block.type === 'download') return <DownloadBlock block={block} />
  if (block.type === 'report') return <ReportBlock block={block} />
  return null
}
