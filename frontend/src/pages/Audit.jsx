import { useCallback, useEffect, useMemo, useState } from 'react'
import { ChevronDown, History, RefreshCw, Search, ShieldCheck } from 'lucide-react'
import {
  AlertBanner, Badge, Button, EmptyState, INPUT_CLASS, MiniStat, PageHeader, PageLoader, SectionCard,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { ACTION_LABELS, cx, fmtDateTime, timeAgo } from '../lib/format'

const ACTION_TONES = {
  approval_executed: 'green', approval_approved: 'green', user_login: 'slate', sap_sync: 'blue',
  excel_uploaded: 'teal', excel_mapping_updated: 'slate', excel_workbook_created: 'teal',
  approval_requested: 'amber', approval_rejected: 'slate', approval_edited: 'violet',
  approval_execution_failed: 'red', approval_invalidated: 'amber', report_generated: 'blue',
  settings_updated: 'violet', sap_connection_test: 'slate',
}

function statusTone(status) {
  const s = String(status || '').toLowerCase()
  if (['success', 'completed', 'executed', 'approved'].includes(s)) return 'green'
  if (['failed', 'error'].includes(s)) return 'red'
  if (['pending', 'warning', 'invalidated'].includes(s)) return 'amber'
  return 'slate'
}

function formatAction(action) {
  return ACTION_LABELS[action] || String(action || 'event').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

function detailsPreview(details) {
  if (!details || typeof details !== 'object') return '—'
  const keys = Object.keys(details)
  if (!keys.length) return '—'
  const parts = keys.slice(0, 3).map((k) => {
    const v = details[k]
    const text = typeof v === 'object' ? JSON.stringify(v) : String(v)
    return `${k}: ${text.length > 46 ? `${text.slice(0, 45)}…` : text}`
  })
  return parts.join(' · ') + (keys.length > 3 ? ` · +${keys.length - 3} more` : '')
}

export default function Audit() {
  const { token } = useApp()
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [action, setAction] = useState('all')
  const [status, setStatus] = useState('all')
  const [expanded, setExpanded] = useState(null)

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      const res = await apiFetch(token, '/api/audit?limit=300')
      setItems(res.items || [])
    } catch (e) {
      setError(e.message)
    } finally {
      if (!silent) setLoading(false)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  const actions = useMemo(() => [...new Set(items.map((i) => i.action).filter(Boolean))].sort(), [items])
  const statuses = useMemo(() => [...new Set(items.map((i) => i.status).filter(Boolean))].sort(), [items])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return items.filter((i) => {
      if (action !== 'all' && i.action !== action) return false
      if (status !== 'all' && i.status !== status) return false
      if (!q) return true
      const hay = `${i.action} ${ACTION_LABELS[i.action] || ''} ${i.user_email || ''} ${i.entity_type || ''} ${i.entity_id || ''} ${i.status || ''} ${JSON.stringify(i.details || {})}`.toLowerCase()
      return hay.includes(q)
    })
  }, [items, search, action, status])

  const stats = useMemo(() => {
    const today = new Date().toISOString().slice(0, 10)
    return {
      total: items.length,
      success: items.filter((i) => ['success', 'executed', 'completed'].includes(String(i.status).toLowerCase())).length,
      failed: items.filter((i) => ['failed', 'error'].includes(String(i.status).toLowerCase())).length,
      today: items.filter((i) => String(i.created_at || '').slice(0, 10) === today).length,
    }
  }, [items])

  const resetFilters = () => { setSearch(''); setAction('all'); setStatus('all') }
  const hasFilters = search || action !== 'all' || status !== 'all'

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Traceability"
        title="Audit History"
        subtitle="A chronological trail of sign-ins, syncs, uploaded files, proposals, decisions and executed changes — with the user, source reference and result."
        actions={<Button variant="secondary" icon={RefreshCw} onClick={() => load(true)} loading={loading}>Refresh</Button>}
      />

      {error ? <AlertBanner tone="red" title="Could not load the audit log" action={<Button size="sm" variant="secondary" onClick={() => load()}>Retry</Button>}>{error}</AlertBanner> : null}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MiniStat label="Audit events" value={stats.total} tone="navy" hint="Most recent 300 events" />
        <MiniStat label="Successful" value={stats.success} tone="green" hint="Completed actions" />
        <MiniStat label="Failed" value={stats.failed} tone={stats.failed ? 'red' : 'slate'} hint="Errors recorded in full" />
        <MiniStat label="Today" value={stats.today} tone="blue" hint="Events since midnight" />
      </div>

      <SectionCard
        title="Event log"
        subtitle="Click a row to see the full stored detail. Audit records are written by the backend and cannot be edited from the UI."
        icon={History}
      >
        <div className="flex flex-col gap-3 mb-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[220px] max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
              <input className={`${INPUT_CLASS} pl-9 py-2`} placeholder="Search action, user, reference or detail…" value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            <select className={`${INPUT_CLASS} py-2 w-auto`} value={action} onChange={(e) => setAction(e.target.value)} aria-label="Filter by action">
              <option value="all">All actions</option>
              {actions.map((a) => <option key={a} value={a}>{formatAction(a)}</option>)}
            </select>
            <select className={`${INPUT_CLASS} py-2 w-auto`} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
              <option value="all">All statuses</option>
              {statuses.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            {hasFilters ? <Button size="sm" variant="ghost" onClick={resetFilters}>Clear</Button> : null}
          </div>
          <div className="text-[11px] text-slate-400">Showing {filtered.length} of {items.length} recorded events.</div>
        </div>

        {loading ? <PageLoader label="Loading audit history…" /> : items.length === 0 ? (
          <EmptyState icon={ShieldCheck} title="No audit events yet" text="Actions such as sign-in, Excel uploads and approvals are recorded here." />
        ) : filtered.length === 0 ? (
          <EmptyState icon={Search} title="No events match the filters" text="Try a different search term, action or status." action={<Button variant="secondary" onClick={resetFilters}>Clear filters</Button>} />
        ) : (
          <div className="overflow-auto rounded-xl border border-slate-200 max-h-[620px]">
            <table className="w-full text-left text-xs border-collapse">
              <thead className="sticky top-0 z-10 bg-slate-50">
                <tr>
                  {['Time', 'User', 'Action', 'Entity / reference', 'Status', 'Details'].map((h) => (
                    <th key={h} className="px-3.5 py-2.5 text-[10px] font-bold uppercase tracking-[0.08em] text-slate-500 border-b border-slate-200 whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {filtered.map((e, i) => {
                  const key = `${e.id}-${i}`
                  const open = expanded === key
                  return (
                    <FragmentRow
                      key={key}
                      e={e}
                      open={open}
                      onToggle={() => setExpanded(open ? null : key)}
                    />
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>
    </div>
  )
}

function FragmentRow({ e, open, onToggle }) {
  return (
    <>
      <tr onClick={onToggle} className="cursor-pointer hover:bg-slate-50/70 transition-colors align-top">
        <td className="px-3.5 py-2.5 whitespace-nowrap">
          <div className="font-medium text-slate-700">{fmtDateTime(e.created_at)}</div>
          <div className="text-[10.5px] text-slate-400 mt-0.5">{timeAgo(e.created_at)}</div>
        </td>
        <td className="px-3.5 py-2.5">
          <div className="font-medium text-slate-700 max-w-[160px] truncate" title={e.user_email}>{e.user_email || 'system'}</div>
          {e.user_role ? <div className="text-[10.5px] text-slate-400 capitalize mt-0.5">{e.user_role}</div> : null}
        </td>
        <td className="px-3.5 py-2.5">
          <Badge tone={ACTION_TONES[e.action] || 'slate'}>{formatAction(e.action)}</Badge>
        </td>
        <td className="px-3.5 py-2.5">
          <div className="text-slate-700 font-medium whitespace-nowrap">{e.entity_type || '—'}</div>
          <div className="text-[10.5px] text-slate-400 truncate max-w-[170px] mt-0.5" title={String(e.entity_id || '')}>{e.entity_id || ''}</div>
        </td>
        <td className="px-3.5 py-2.5"><Badge tone={statusTone(e.status)} dot>{e.status || 'recorded'}</Badge></td>
        <td className="px-3.5 py-2.5 max-w-[300px]">
          <div className="flex items-start justify-between gap-2">
            <span className="text-slate-500 break-words leading-relaxed line-clamp-2">{detailsPreview(e.details)}</span>
            <ChevronDown className={cx('w-3.5 h-3.5 shrink-0 text-slate-400 transition-transform mt-0.5', open && 'rotate-180')} />
          </div>
        </td>
      </tr>
      {open ? (
        <tr className="bg-slate-50/60">
          <td colSpan={6} className="px-4 py-4">
            <div className="grid grid-cols-1 lg:grid-cols-[1fr_1.4fr] gap-4">
              <div className="rounded-xl border border-slate-200 bg-white p-3.5 text-[11.5px] space-y-1.5">
                <div className="font-bold text-navy-950 text-xs mb-2">Event record</div>
                {[
                  ['Audit ID', e.id],
                  ['Timestamp (UTC)', e.created_at],
                  ['User', `${e.user_email || 'system'}${e.user_role ? ` (${e.user_role})` : ''}`],
                  ['Action', `${e.action} — ${formatAction(e.action)}`],
                  ['Entity', `${e.entity_type || '—'} / ${e.entity_id || '—'}`],
                  ['Status', e.status],
                ].map(([label, val]) => (
                  <div key={label} className="flex items-start justify-between gap-4">
                    <span className="text-slate-400 shrink-0">{label}</span>
                    <span className="font-medium text-slate-700 text-right break-all">{String(val ?? '—')}</span>
                  </div>
                ))}
              </div>
              <div>
                <div className="text-[10px] font-bold uppercase tracking-wide text-slate-400 mb-1.5">Stored details</div>
                <pre className="rounded-xl border border-slate-200 bg-navy-950 text-slate-100 text-[11px] leading-relaxed p-3.5 overflow-auto max-h-[260px]">
{JSON.stringify(e.details || {}, null, 2)}
                </pre>
              </div>
            </div>
          </td>
        </tr>
      ) : null}
    </>
  )
}
