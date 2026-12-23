import { useEffect, useState } from 'react'
import {
  AlertTriangle, ArrowRight, Check, CheckCircle2, Clock, Pencil, RefreshCw, ShieldCheck, X,
} from 'lucide-react'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import {
  approvalFieldLabel, cx, fmtDateTime, isDateField, isNumericField, statusTone, titleCase,
} from '../lib/format'
import { AlertBanner, Badge, Button, Modal, StatusBadge, INPUT_CLASS } from './ui'

const ACTION_TONE = {
  sap_order_update: 'blue',
  sap_operation_update: 'blue',
  excel_update_cells: 'teal',
  excel_add_row: 'teal',
  excel_delete_row: 'red',
  excel_sort: 'amber',
  excel_format: 'amber',
  excel_bulk_update: 'teal',
  excel_fill_dates: 'teal',
}

const ACTION_LABEL = {
  sap_order_update: 'SAP order update',
  sap_operation_update: 'SAP operation update',
  excel_update_cells: 'Excel cell update',
  excel_add_row: 'Excel new row',
  excel_delete_row: 'Excel row removal',
  excel_sort: 'Excel sort',
  excel_format: 'Excel formatting',
  excel_bulk_update: 'Excel bulk update',
  excel_fill_dates: 'Excel date fill',
}

const OP_STATUS_OPTIONS = ['Completed', 'In Progress', 'On Hold', 'Pending']

function EditProposalModal({ open, onClose, current, token, onSaved }) {
  const [form, setForm] = useState({})
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const payload = current.payload || {}
  const kind = payload.changes ? 'changes' : 'values'
  const source = payload.changes || payload.values || {}

  useEffect(() => {
    if (!open) return
    const initial = {}
    Object.entries(source).forEach(([k, v]) => { initial[k] = v === null || v === undefined ? '' : String(v) })
    setForm(initial)
    setError('')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, current.id, current.revision])

  const submit = async () => {
    setSaving(true)
    setError('')
    try {
      const out = {}
      Object.entries(form).forEach(([k, v]) => {
        if (isNumericField(k)) {
          const n = Number(v)
          out[k] = Number.isFinite(n) && String(v).trim() !== '' ? n : v
        } else {
          out[k] = typeof v === 'string' ? v.trim() : v
        }
      })
      const body = kind === 'changes' ? { changes: out } : { values: out }
      const updated = await apiFetch(token, `/api/approvals/${current.id}`, { method: 'PUT', body })
      onSaved(updated)
      onClose()
    } catch (e) {
      setError(e.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={saving ? () => {} : onClose}
      title="Edit proposal"
      subtitle="Only the proposed values change. The source data is not touched. After saving, review and approve the new values."
      footer={(
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button onClick={submit} loading={saving} icon={Check}>Save edited proposal</Button>
        </>
      )}
    >
      {error ? <AlertBanner tone="red" title="Could not save the edit" className="mb-4">{error}</AlertBanner> : null}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        {Object.keys(form).map((field) => (
          <div key={field} className={['description', 'remarks'].includes(field) || field === 'raw_status' ? 'sm:col-span-2' : ''}>
            <label className="block text-xs font-semibold text-slate-600 mb-1.5">{approvalFieldLabel(field)}</label>
            {field === 'status' ? (
              <select className={INPUT_CLASS} value={form[field]} onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value }))}>
                {[...new Set([...OP_STATUS_OPTIONS, form[field]])].map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : ['description', 'remarks'].includes(field) ? (
              <textarea rows={2} className={INPUT_CLASS} value={form[field]} onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value }))} />
            ) : (
              <input
                type={isDateField(field) ? 'date' : isNumericField(field) ? 'number' : 'text'}
                step={isNumericField(field) ? 'any' : undefined}
                className={INPUT_CLASS}
                value={form[field]}
                onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value }))}
              />
            )}
            {current.diff?.find((d) => titleCase(d.field) === approvalFieldLabel(field) || d.field === approvalFieldLabel(field)) ? (
              <div className="mt-1.5 text-[11px] text-slate-400">
                Current source value: <span className="font-medium text-slate-600">{current.diff.find((d) => d.field === approvalFieldLabel(field))?.before || '—'}</span>
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </Modal>
  )
}

export default function ApprovalCard({ approval, onChanged, className }) {
  const { token, notify, refreshCore } = useApp()
  const [current, setCurrent] = useState(approval)
  const [busy, setBusy] = useState('')
  const [editOpen, setEditOpen] = useState(false)
  const [rejectOpen, setRejectOpen] = useState(false)
  const [rejectNote, setRejectNote] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    setCurrent(approval)
  }, [approval])

  // Pull the latest state once so cards shown in old chat messages are accurate.
  useEffect(() => {
    let alive = true
    if (!token || !approval?.id) return undefined
    apiFetch(token, `/api/approvals/${approval.id}`)
      .then((fresh) => { if (alive && fresh?.id) setCurrent(fresh) })
      .catch(() => {})
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [approval?.id, token])

  const afterChange = (updated) => {
    setCurrent(updated)
    onChanged?.(updated)
    refreshCore?.()
  }

  const approve = async () => {
    setBusy('approve')
    setError('')
    try {
      const result = await apiFetch(token, `/api/approvals/${current.id}/approve`, { method: 'POST' })
      afterChange(result)
      if (result.status === 'executed') {
        notify('Approved and executed. The source record was read back and verified.', 'success')
      } else if (result.status === 'invalidated') {
        notify(result.error_message || 'This proposal was invalidated because the source data changed. Create a new proposal.', 'warning')
      } else if (result.status === 'failed') {
        notify(result.error_message || 'Approved, but execution failed. See the card for details.', 'error')
      } else {
        notify(`Proposal status: ${result.status}.`, 'info')
      }
    } catch (e) {
      setError(e.message)
      notify(e.message, 'error')
      try {
        const fresh = await apiFetch(token, `/api/approvals/${current.id}`)
        if (fresh?.id) setCurrent(fresh)
      } catch { /* keep current */ }
    } finally {
      setBusy('')
    }
  }

  const reject = async () => {
    setBusy('reject')
    setError('')
    try {
      const result = await apiFetch(token, `/api/approvals/${current.id}/reject`, {
        method: 'POST', body: { note: rejectNote.trim() },
      })
      afterChange(result)
      setRejectOpen(false)
      setRejectNote('')
      notify('Proposal rejected. No source data was changed.', 'info')
    } catch (e) {
      setError(e.message)
      notify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const status = current.status
  const pending = status === 'pending'
  const diff = current.diff || []
  const tone = statusTone(status)
  const statusLabel = titleCase(status)
  const meta = []

  return (
    <div className={cx(
      'rounded-2xl border bg-white overflow-hidden shadow-card',
      pending ? 'border-amber-300/80 ring-1 ring-amber-200/60' : 'border-slate-200/90',
      className,
    )}>
      <div className={cx('px-4 sm:px-5 py-4 border-b', pending ? 'bg-amber-50/50 border-amber-200/60' : 'bg-slate-50/60 border-slate-100')}>
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-3 min-w-0">
            <div className={cx(
              'mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl',
              pending ? 'bg-amber-100 text-amber-700' : tone === 'green' ? 'bg-emerald-100 text-emerald-700' : tone === 'red' ? 'bg-red-100 text-red-600' : 'bg-slate-200 text-slate-600',
            )}>
              <ShieldCheck className="w-[18px] h-[18px]" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-display text-[15px] font-bold text-navy-950 leading-snug">{current.title}</h3>
                <StatusBadge status={statusLabel} tone={tone} />
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
                <Badge tone={ACTION_TONE[current.action_type] || 'navy'}>{ACTION_LABEL[current.action_type] || titleCase(current.action_type)}</Badge>
                <span>Target: <span className="font-medium text-slate-700">{current.target_name || current.target_id}</span></span>
                <span>Created {fmtDateTime(current.created_at)}</span>
                {current.revision > 1 ? <span className="text-violet-600 font-medium">Revision {current.revision}</span> : null}
              </div>
            </div>
          </div>
        </div>
        {current.summary ? <p className="mt-3 text-[13px] text-slate-600 leading-relaxed">{current.summary}</p> : null}
      </div>

      <div className="px-4 sm:px-5 py-4 space-y-4">
        {error ? <AlertBanner tone="red" title="Action failed">{error}</AlertBanner> : null}

        {status === 'failed' && current.error_message ? (
          <AlertBanner tone="red" title="Execution failed. Check the error and the audit log before you retry.">
            {current.error_message}
          </AlertBanner>
        ) : null}
        {status === 'invalidated' ? (
          <AlertBanner tone="amber" title="Proposal invalidated — a new approval is required">
            {current.error_message || 'The source record changed after this proposal was created. Approving it now is blocked. Create a new proposal from the current data.'}
          </AlertBanner>
        ) : null}
        {status === 'rejected' ? (
          <AlertBanner tone="slate" title={`Rejected${current.decided_by ? ` by ${current.decided_by}` : ''}`}>
            {current.decision_note ? `Note: ${current.decision_note}` : 'No note was added.'} No source data was changed.
          </AlertBanner>
        ) : null}
        {status === 'executed' ? (
          <AlertBanner tone="green" title="Executed and verified">
            {current.execution_result?.message || current.execution_result?.verification_message || 'The approved change was applied and the record was read back to confirm it.'}
          </AlertBanner>
        ) : null}

        <div>
          <div className="flex items-center justify-between mb-2">
            <div className="text-[11px] font-bold uppercase tracking-[0.08em] text-slate-500">Proposed changes ({diff.length})</div>
            {current.source_version ? <div className="text-[11px] text-slate-400">Source version: {current.source_version}</div> : null}
          </div>
          {diff.length === 0 ? (
            <div className="text-xs text-slate-400 rounded-xl border border-dashed border-slate-200 p-4">No field-level differences were recorded.</div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left text-xs border-collapse min-w-[520px]">
                <thead className="bg-slate-50">
                  <tr>
                    <th className="px-3 py-2 font-semibold uppercase tracking-wide text-[10px] text-slate-500 border-b border-slate-200">Record</th>
                    <th className="px-3 py-2 font-semibold uppercase tracking-wide text-[10px] text-slate-500 border-b border-slate-200">Field</th>
                    <th className="px-3 py-2 font-semibold uppercase tracking-wide text-[10px] text-slate-500 border-b border-slate-200">Before</th>
                    <th className="px-3 py-2 border-b border-slate-200 w-6" />
                    <th className="px-3 py-2 font-semibold uppercase tracking-wide text-[10px] text-slate-500 border-b border-slate-200">After</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {diff.map((d, i) => (
                    <tr key={d.id || i}>
                      <td className="px-3 py-2.5 text-slate-500 whitespace-nowrap">{d.entity_key}</td>
                      <td className="px-3 py-2.5 font-semibold text-navy-950 whitespace-nowrap">{d.field}</td>
                      <td className="px-3 py-2.5">
                        <span className="inline-block rounded-md bg-red-50 px-2 py-1 text-red-700 line-through decoration-red-300 break-words max-w-[240px]">{d.before === '' || d.before === null || d.before === undefined ? '(empty)' : String(d.before)}</span>
                      </td>
                      <td className="px-3 py-2.5 text-slate-300"><ArrowRight className="w-3.5 h-3.5" /></td>
                      <td className="px-3 py-2.5">
                        <span className="inline-block rounded-md bg-emerald-50 px-2 py-1 text-emerald-800 font-semibold break-words max-w-[240px]">{d.after === '' || d.after === null || d.after === undefined ? '(empty)' : String(d.after)}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px] text-slate-400">
          {current.decided_at ? <span className="inline-flex items-center gap-1"><Clock className="w-3 h-3" /> Decided {fmtDateTime(current.decided_at)}{current.decided_by ? ` by ${current.decided_by}` : ''}</span> : null}
          {current.executed_at ? <span className="inline-flex items-center gap-1"><CheckCircle2 className="w-3 h-3" /> Executed {fmtDateTime(current.executed_at)}</span> : null}
          {pending ? <span className="inline-flex items-center gap-1"><RefreshCw className="w-3 h-3" /> If source data changes first, this proposal is invalidated automatically.</span> : null}
        </div>

        {pending ? (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Button variant="success" icon={Check} onClick={approve} loading={busy === 'approve'} disabled={!!busy}>
              Approve &amp; execute
            </Button>
            {current.can_edit ? (
              <Button variant="secondary" icon={Pencil} onClick={() => setEditOpen(true)} disabled={!!busy}>
                Edit proposal
              </Button>
            ) : null}
            <Button variant="danger-outline" icon={X} onClick={() => { setRejectOpen(true); setRejectNote('') }} disabled={!!busy}>
              Reject
            </Button>
          </div>
        ) : null}
      </div>

      {current.can_edit ? (
        <EditProposalModal
          open={editOpen}
          onClose={() => setEditOpen(false)}
          current={current}
          token={token}
          onSaved={(updated) => {
            afterChange(updated)
            notify('Proposal updated. Review the new values and approve to apply them.', 'success')
          }}
        />
      ) : null}

      <Modal
        open={rejectOpen}
        onClose={busy === 'reject' ? () => {} : () => setRejectOpen(false)}
        title="Reject proposal"
        subtitle="Nothing will be sent to SAP or written to the workbook."
        size="sm"
        footer={(
          <>
            <Button variant="secondary" onClick={() => setRejectOpen(false)} disabled={busy === 'reject'}>Cancel</Button>
            <Button variant="danger" icon={X} onClick={reject} loading={busy === 'reject'}>Reject proposal</Button>
          </>
        )}
      >
        <label className="block text-xs font-semibold text-slate-600 mb-1.5">Reason or note (optional)</label>
        <textarea
          rows={3}
          className={INPUT_CLASS}
          placeholder="Example: Check the quantity with the shift supervisor first."
          value={rejectNote}
          onChange={(e) => setRejectNote(e.target.value)}
        />
        <div className="mt-3 flex items-start gap-2 text-[11px] text-slate-400">
          <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" />
          The rejection and your name are written to the audit log.
        </div>
      </Modal>
    </div>
  )
}
