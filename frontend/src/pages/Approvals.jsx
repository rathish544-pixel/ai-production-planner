import { useCallback, useEffect, useMemo, useState } from 'react'
import { RefreshCw, ShieldCheck, Inbox } from 'lucide-react'
import ApprovalCard from '../components/ApprovalCard'
import { AlertBanner, Button, EmptyState, MiniStat, PageHeader, PageLoader, SegmentedTabs } from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'

const FILTERS = [
  { value: 'pending', label: 'Pending' },
  { value: 'executed', label: 'Executed' },
  { value: 'failed', label: 'Failed' },
  { value: 'rejected', label: 'Rejected' },
  { value: 'invalidated', label: 'Invalidated' },
  { value: 'all', label: 'All' },
]

export default function Approvals() {
  const { token, refreshCore } = useApp()
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('pending')

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      const res = await apiFetch(token, '/api/approvals?status=all')
      setItems(res.items || [])
    } catch (e) {
      setError(e.message)
    } finally {
      if (!silent) setLoading(false)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  const counts = useMemo(() => {
    const c = { pending: 0, executed: 0, failed: 0, rejected: 0, invalidated: 0, all: items.length }
    items.forEach((a) => { c[a.status] = (c[a.status] || 0) + 1 })
    return c
  }, [items])

  const shown = useMemo(() => (filter === 'all' ? items : items.filter((a) => a.status === filter)), [items, filter])

  const onChanged = () => {
    load(true)
    refreshCore?.()
  }

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Human approval"
        title="Approval Center"
        subtitle="Every SAP and Excel change waits here for your decision. Review the affected record and the exact before/after values, then approve, edit or reject."
        actions={<Button variant="secondary" icon={RefreshCw} onClick={() => load()} loading={loading}>Refresh</Button>}
      />

      <AlertBanner tone="blue" icon={ShieldCheck} title="Approval is bound to the exact source state">
        A proposal is valid only for the data it was created from. If the source record changes first, the proposal is invalidated automatically and you must create a new one. Rejected or failed proposals never change source data.
      </AlertBanner>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MiniStat label="Pending decision" value={counts.pending} tone={counts.pending ? 'amber' : 'green'} hint="Waiting for approval" />
        <MiniStat label="Executed & verified" value={counts.executed} tone="green" hint="Applied and read back" />
        <MiniStat label="Failed" value={counts.failed} tone={counts.failed ? 'red' : 'slate'} hint="Nothing left half-written" />
        <MiniStat label="Rejected · Invalidated" value={(counts.rejected || 0) + (counts.invalidated || 0)} hint={`${counts.rejected || 0} rejected · ${counts.invalidated || 0} stale`} />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedTabs
          options={FILTERS.map((f) => ({ ...f, count: counts[f.value] ?? 0 }))}
          value={filter}
          onChange={setFilter}
        />
        <div className="text-[11px] text-slate-400">Showing {shown.length} proposal{shown.length === 1 ? '' : 's'}</div>
      </div>

      {error ? <AlertBanner tone="red" title="Could not load approvals" action={<Button size="sm" variant="secondary" onClick={() => load()}>Retry</Button>}>{error}</AlertBanner> : null}

      {loading ? <PageLoader label="Loading approvals…" /> : shown.length === 0 ? (
        <div className="rounded-2xl border border-slate-200/80 bg-white shadow-card">
          <EmptyState
            icon={filter === 'pending' ? Inbox : ShieldCheck}
            title={filter === 'pending' ? 'No proposals are waiting for approval' : `No ${filter === 'all' ? '' : filter} proposals`}
            text={filter === 'pending'
              ? 'Ask the agent or use the Excel Workspace to propose a change. It will appear here with full before/after details before anything is written.'
              : 'Try another status filter to see other proposals.'}
          />
        </div>
      ) : (
        <div className="space-y-3">
          {shown.map((a) => <ApprovalCard key={`${a.id}-${a.status}-${a.revision}`} approval={a} onChanged={onChanged} />)}
        </div>
      )}
    </div>
  )
}
