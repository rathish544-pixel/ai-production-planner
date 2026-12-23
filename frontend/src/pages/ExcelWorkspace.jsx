import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle, ArrowDownUp, Check, ChevronDown, ChevronUp, Download, FilePlus2, FileSpreadsheet,
  ListFilter, Paintbrush, Plus, RefreshCw, Search, ShieldCheck, Trash2, Upload, X,
} from 'lucide-react'
import {
  AlertBanner, Badge, Button, Card, EmptyState, Field, IconButton, INPUT_CLASS, MiniStat, Modal, PageHeader,
  PageLoader, ProgressBar, SectionCard, Spinner, StatusBadge,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch, downloadWithAuth } from '../lib/api'
import { cx, FIELD_GROUPS, FIELD_LABELS, fmtDateTime, fmtNum, fmtPct, isDateField, isNumericField, statusTone } from '../lib/format'

const ACCEPT = '.xlsx,.xls,.csv'
const FIELD_OPTIONS = FIELD_GROUPS.flatMap((g) => g.fields)

function humanSize(bytes) {
  const n = Number(bytes) || 0
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

function mappedFields(mapping) {
  const out = []
  FIELD_OPTIONS.forEach((f) => {
    if (Object.values(mapping || {}).includes(f) && !out.includes(f)) out.push(f)
  })
  return out
}

function fieldInput(field, value, onChange, extraClass = '') {
  if (field === 'remarks' || field === 'description') {
    return <textarea rows={2} className={cx(INPUT_CLASS, extraClass)} value={value} onChange={(e) => onChange(e.target.value)} />
  }
  return (
    <input
      type={isDateField(field) ? 'date' : isNumericField(field) ? 'number' : 'text'}
      step={isNumericField(field) ? 'any' : undefined}
      className={cx(INPUT_CLASS, extraClass)}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  )
}

function cellDisplay(value, mapped, row) {
  if (value === null || value === undefined || value === '') return <span className="text-slate-300">—</span>
  if (mapped === 'operation_status') return <StatusBadge status={String(value)} />
  return <span className={typeof value === 'number' ? 'tabular' : ''}>{String(value)}</span>
}

function rowToForm(row, mapping) {
  const form = {}
  mappedFields(mapping).forEach((f) => {
    const v = row?.values?.[f]
    form[f] = v === null || v === undefined ? '' : String(v)
  })
  return form
}

function PreviewTable({ detail, selectedRow, onSelect }) {
  const preview = detail.preview
  if (!preview) return null
  const cols = preview.columns || []
  const mapping = detail.mapping || {}
  const rows = preview.rows || []
  if (!rows.length) {
    return <div className="p-8 text-center text-sm text-slate-400">This sheet has headers but no data rows yet.</div>
  }
  return (
    <div className="overflow-auto max-h-[480px] rounded-xl border border-slate-200">
      <table className="w-full border-collapse text-left text-xs min-w-max">
        <thead className="sticky top-0 z-20">
          <tr>
            <th className="sticky left-0 z-30 bg-slate-100 border-b border-r border-slate-200 px-3 py-2 text-[10px] font-bold uppercase tracking-wide text-slate-500 w-14">Row</th>
            {cols.map((c) => {
              const mapped = mapping[String(c.index)]
              return (
                <th key={c.index} className="bg-slate-50 border-b border-r border-slate-200 px-3 py-2 align-bottom min-w-[120px] max-w-[220px] last:border-r-0">
                  <div className="flex items-center gap-1.5 text-[10px] font-bold text-slate-400">{c.letter}</div>
                  <div className="text-[11.5px] font-bold text-navy-950 mt-0.5 whitespace-normal leading-snug break-words">{c.header}</div>
                  {mapped ? (
                    <div className="mt-1 inline-flex items-center rounded-md bg-brand-50 px-1.5 py-0.5 text-[9.5px] font-semibold text-brand-700 ring-1 ring-inset ring-brand-600/15 whitespace-nowrap">
                      {FIELD_LABELS[mapped] || mapped}
                    </div>
                  ) : (
                    <div className="mt-1 text-[9.5px] text-slate-300">Not mapped</div>
                  )}
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 bg-white">
          {rows.map((row) => {
            const selected = selectedRow === row.row_number
            return (
              <tr
                key={row.row_number}
                onClick={() => onSelect(row.row_number)}
                className={cx('cursor-pointer transition-colors', selected ? 'bg-sky-50/80' : 'hover:bg-slate-50/80')}
              >
                <td className={cx('sticky left-0 z-10 border-r border-slate-200 px-3 py-2 font-semibold tabular', selected ? 'bg-sky-100 text-sky-800' : 'bg-slate-50/95 text-slate-500')}>
                  {row.row_number}
                </td>
                {cols.map((c) => {
                  const val = row.cells?.[String(c.index)]
                  const mapped = mapping[String(c.index)]
                  return (
                    <td key={c.index} className="px-3 py-2 whitespace-nowrap border-r border-slate-100 last:border-r-0 text-slate-700 max-w-[260px] overflow-hidden text-ellipsis">
                      {cellDisplay(val, mapped, row)}
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function MappingPanel({ detail, token, onSaved, onClose, notify }) {
  const columns = detail.preview?.columns || detail.columns || []
  const [draft, setDraft] = useState({})
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const init = {}
    columns.forEach((c) => { init[String(c.index)] = (detail.mapping || {})[String(c.index)] || '' })
    setDraft(init)
    setError('')
  }, [detail, columns])

  const used = (field, exceptIdx) => Object.entries(draft).some(([idx, val]) => idx !== exceptIdx && val === field)

  const choose = (idx, value) => {
    setDraft((prev) => {
      const next = { ...prev }
      if (value) {
        Object.keys(next).forEach((k) => { if (k !== idx && next[k] === value) next[k] = '' })
      }
      next[idx] = value
      return next
    })
  }

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      const mapping = {}
      columns.forEach((c) => { const v = draft[String(c.index)]; mapping[String(c.index)] = v || null })
      const updated = await apiFetch(token, `/api/excel/files/${detail.id}/mapping`, {
        method: 'PUT',
        body: { sheet_name: detail.active_sheet, mapping },
      })
      notify('Column mapping saved for this sheet.', 'success')
      onSaved(updated)
      onClose()
    } catch (e) {
      setError(e.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/50 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2 mb-3">
        <div>
          <div className="text-[13px] font-bold text-navy-950">Column mapping</div>
          <p className="text-[11.5px] text-slate-500 mt-0.5 leading-relaxed">Columns are auto-detected from headers. Map a column to a production field so updates, sorting and calculations work. Each field can map to one column only.</p>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="secondary" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button size="sm" icon={Check} onClick={save} loading={saving}>Save mapping</Button>
        </div>
      </div>
      {error ? <AlertBanner tone="red" title="Could not save the mapping" className="mb-3">{error}</AlertBanner> : null}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 max-h-[300px] overflow-y-auto pr-1">
        {columns.map((c) => {
          const idx = String(c.index)
          const val = draft[idx] || ''
          return (
            <div key={idx} className="flex items-center gap-2.5 rounded-lg border border-slate-200 bg-white px-3 py-2">
              <div className="w-7 shrink-0 text-[10px] font-bold text-slate-400">{c.letter}</div>
              <div className="min-w-0 flex-1">
                <div className="text-[11.5px] font-semibold text-navy-950 truncate" title={c.header}>{c.header}</div>
                <div className="text-[9.5px] text-slate-400">Sample: {String(detail.preview?.rows?.[0]?.cells?.[idx] ?? '—').slice(0, 28) || '—'}</div>
              </div>
              <select
                className="w-[142px] shrink-0 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-[11.5px] text-slate-700 outline-none focus:border-navy-500"
                value={val}
                onChange={(e) => choose(idx, e.target.value)}
              >
                <option value="">Not mapped</option>
                {FIELD_GROUPS.map((g) => (
                  <optgroup key={g.label} label={g.label}>
                    {g.fields.map((f) => (
                      <option key={f} value={f} disabled={used(f, idx)}>{FIELD_LABELS[f]}</option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default function ExcelWorkspace() {
  const { token, notify, refreshCore, pendingCount } = useApp()
  const fileInputRef = useRef(null)
  const prevPending = useRef(pendingCount)

  const [files, setFiles] = useState([])
  const [activeId, setActiveId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [analysis, setAnalysis] = useState(null)
  const [loadingFiles, setLoadingFiles] = useState(true)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [analysisLoading, setAnalysisLoading] = useState(false)
  const [uploadBusy, setUploadBusy] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [pageError, setPageError] = useState('')
  const [busyAction, setBusyAction] = useState('')
  const [lastProposal, setLastProposal] = useState(null)
  const [version, setVersion] = useState('')
  const [downloading, setDownloading] = useState(false)

  const [selectedRow, setSelectedRow] = useState(null)
  const [editForm, setEditForm] = useState({})
  const [editError, setEditError] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)
  const [showDelete, setShowDelete] = useState(false)

  const [showAdd, setShowAdd] = useState(false)
  const [addForm, setAddForm] = useState({})
  const [addError, setAddError] = useState('')
  const [adding, setAdding] = useState(false)

  const [showNew, setShowNew] = useState(false)
  const [newTitle, setNewTitle] = useState('Daily Tracker')
  const [newError, setNewError] = useState('')
  const [creating, setCreating] = useState(false)

  const [showMapping, setShowMapping] = useState(false)
  const [sheetBusy, setSheetBusy] = useState(false)

  const loadFiles = useCallback(async (preferId = null) => {
    try {
      const res = await apiFetch(token, '/api/excel/files')
      const items = res.items || []
      setFiles(items)
      if (preferId) setActiveId(preferId)
      else setActiveId((prev) => (prev && items.some((f) => f.id === prev) ? prev : (items[0]?.id || null)))
      return items
    } catch (e) {
      setPageError(e.message)
      return []
    } finally {
      setLoadingFiles(false)
    }
  }, [token])

  const loadDetail = useCallback(async (id) => {
    if (!id) { setDetail(null); setAnalysis(null); return }
    setLoadingDetail(true)
    setPageError('')
    try {
      const d = await apiFetch(token, `/api/excel/files/${id}?limit=300`)
      setDetail(d)
      setVersion(String(d.current_version))
      setAnalysisLoading(true)
      apiFetch(token, `/api/excel/files/${id}/analysis`)
        .then((a) => setAnalysis(a))
        .catch((e) => { setAnalysis(null); notify(e.message, 'warning') })
        .finally(() => setAnalysisLoading(false))
    } catch (e) {
      setPageError(e.message)
      setDetail(null)
    } finally {
      setLoadingDetail(false)
    }
  }, [token, notify])

  useEffect(() => { loadFiles() }, [loadFiles])
  useEffect(() => {
    setSelectedRow(null)
    setShowMapping(false)
    setLastProposal(null)
    setDetail(null)
    setAnalysis(null)
    if (activeId) loadDetail(activeId)
  }, [activeId, loadDetail])

  // Refresh when a pending proposal drops (for example after approval in Approval Center).
  useEffect(() => {
    if (prevPending.current > pendingCount && activeId) {
      loadFiles(activeId)
      loadDetail(activeId)
      setSelectedRow(null)
      setLastProposal(null)
    }
    prevPending.current = pendingCount
  }, [pendingCount, activeId, loadFiles, loadDetail])

  const refreshAll = async () => {
    await loadFiles(activeId)
    if (activeId) await loadDetail(activeId)
  }

  const uploadFile = async (file) => {
    if (!file) return
    const lower = file.name.toLowerCase()
    if (!ACCEPT.split(',').some((ext) => lower.endsWith(ext))) {
      notify('Unsupported file type. Upload an XLSX, XLS or CSV file.', 'error')
      return
    }
    setUploadBusy(true)
    setPageError('')
    try {
      const form = new FormData()
      form.append('file', file)
      const created = await apiFetch(token, '/api/excel/upload', { method: 'POST', formData: form })
      notify(`Uploaded ${created.filename} · ${fmtNum(created.row_count)} data rows.`, 'success')
      await loadFiles(created.id)
      setActiveId(created.id)
      await loadDetail(created.id)
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setUploadBusy(false)
    }
  }

  const onDrop = (e) => {
    e.preventDefault()
    setDragOver(false)
    const file = e.dataTransfer?.files?.[0]
    if (file) uploadFile(file)
  }

  const createWorkbook = async () => {
    setCreating(true)
    setNewError('')
    try {
      const created = await apiFetch(token, '/api/excel/workbooks', { method: 'POST', body: { title: newTitle.trim() || 'Production Tracker' } })
      notify(`Created ${created.filename} with ${fmtNum(created.row_count)} orders, operations and a formula summary.`, 'success')
      setShowNew(false)
      await loadFiles(created.id)
      setActiveId(created.id)
      await loadDetail(created.id)
    } catch (e) {
      setNewError(e.message)
    } finally {
      setCreating(false)
    }
  }

  const propose = async (kind, endpoint, body, buttonKey) => {
    if (!activeId) return null
    setBusyAction(buttonKey)
    try {
      const a = await apiFetch(token, `/api/excel/files/${activeId}/propose/${endpoint}`, { method: 'POST', body })
      setLastProposal({ id: a.id, title: a.title })
      notify('Proposal created. Review the before/after values in Approval Center, then approve to apply.', 'info')
      refreshCore?.()
      return a
    } catch (e) {
      notify(e.message, 'error')
      return null
    } finally {
      setBusyAction('')
    }
  }

  const downloadLatest = async () => {
    if (!detail) return
    setDownloading(true)
    try {
      await downloadWithAuth(token, `/api/excel/files/${detail.id}/download?version=${version || detail.current_version}`, detail.filename)
      notify('Workbook download started.', 'success')
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setDownloading(false)
    }
  }

  const changeSheet = async (sheet) => {
    if (!detail || sheet === detail.active_sheet) return
    setSheetBusy(true)
    setPageError('')
    try {
      const updated = await apiFetch(token, `/api/excel/files/${detail.id}/mapping`, {
        method: 'PUT', body: { sheet_name: sheet, mapping: null },
      })
      notify(`Switched to sheet "${sheet}". Columns were auto-mapped.`, 'success')
      setDetail(updated)
      setSelectedRow(null)
      setShowMapping(false)
      setAnalysis(null)
      setAnalysisLoading(true)
      apiFetch(token, `/api/excel/files/${detail.id}/analysis`)
        .then((a) => setAnalysis(a))
        .catch((e) => notify(e.message, 'warning'))
        .finally(() => setAnalysisLoading(false))
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setSheetBusy(false)
    }
  }

  const fields = useMemo(() => mappedFields(detail?.mapping || {}), [detail])
  const selected = useMemo(() => detail?.preview?.rows?.find((r) => r.row_number === selectedRow) || null, [detail, selectedRow])

  const selectRow = (rowNo) => {
    if (selectedRow === rowNo) { setSelectedRow(null); setEditError(''); return }
    const row = detail?.preview?.rows?.find((r) => r.row_number === rowNo)
    if (!row) return
    setSelectedRow(rowNo)
    setEditForm(rowToForm(row, detail.mapping || {}))
    setEditError('')
  }

  const saveEdit = async () => {
    if (!selected) return
    const initial = rowToForm(selected, detail.mapping || {})
    const changed = {}
    Object.keys(editForm).forEach((f) => {
      const before = String(initial[f] ?? '').trim()
      const after = String(editForm[f] ?? '').trim()
      if (before !== after) changed[f] = after
    })
    if (Object.keys(changed).length === 0) {
      notify('No cell values changed. Edit at least one field to create a proposal.', 'info')
      return
    }
    setSavingEdit(true)
    setEditError('')
    try {
      const a = await apiFetch(token, `/api/excel/files/${detail.id}/propose/update`, {
        method: 'POST', body: { row_number: selectedRow, changes: changed },
      })
      setLastProposal({ id: a.id, title: a.title })
      setSelectedRow(null)
      notify('Update proposal created. Approve it in Approval Center to write a new workbook version.', 'info')
      refreshCore?.()
    } catch (e) {
      setEditError(e.message)
    } finally {
      setSavingEdit(false)
    }
  }

  const confirmDelete = async () => {
    setSavingEdit(true)
    setEditError('')
    try {
      const a = await apiFetch(token, `/api/excel/files/${detail.id}/propose/delete-row`, {
        method: 'POST', body: { row_number: selectedRow },
      })
      setShowDelete(false)
      setSelectedRow(null)
      setLastProposal({ id: a.id, title: a.title })
      notify('Removal proposal created. The row is removed only after you approve it.', 'info')
      refreshCore?.()
    } catch (e) {
      setEditError(e.message)
      notify(e.message, 'error')
    } finally {
      setSavingEdit(false)
    }
  }

  const openAdd = () => {
    const init = {}
    fields.forEach((f) => { init[f] = '' })
    setAddForm(init)
    setAddError('')
    setShowAdd(true)
  }

  const submitAdd = async () => {
    const values = {}
    fields.forEach((f) => {
      const raw = String(addForm[f] ?? '').trim()
      if (raw === '') return
      if (isNumericField(f)) {
        const n = Number(raw)
        if (!Number.isFinite(n)) { setAddError(`${FIELD_LABELS[f]} must be a number.`); throw new Error('invalid') }
        values[f] = n
      } else {
        values[f] = raw
      }
    })
    if (Object.keys(values).length === 0) { setAddError('Enter at least one value for the new row.'); return }
    setAdding(true)
    setAddError('')
    try {
      const a = await apiFetch(token, `/api/excel/files/${detail.id}/propose/add-row`, { method: 'POST', body: { values } })
      setShowAdd(false)
      setLastProposal({ id: a.id, title: a.title })
      notify('New row proposal created. Approve it to add the record as a new workbook version.', 'info')
      refreshCore?.()
    } catch (e) {
      if (e.message !== 'invalid') setAddError(e.message)
    } finally {
      setAdding(false)
    }
  }

  if (loadingFiles) return <PageLoader label="Loading Excel workspace…" />

  const hasFiles = files.length > 0
  const preview = detail?.preview
  const summary = analysis?.summary

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Excel automation"
        title="Excel Workspace"
        subtitle="Read, map and improve production trackers. Every change is proposed first and written as a new version — original files and old versions stay unchanged."
        actions={(
          <>
            <input
              ref={fileInputRef}
              type="file"
              accept={ACCEPT}
              className="hidden"
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) uploadFile(f) }}
            />
            <Button variant="secondary" icon={Upload} onClick={() => fileInputRef.current?.click()} loading={uploadBusy}>Upload workbook</Button>
            <Button variant="primary" icon={FilePlus2} onClick={() => { setNewTitle('Daily Tracker'); setNewError(''); setShowNew(true) }}>New tracking workbook</Button>
          </>
        )}
      />

      {pageError ? <AlertBanner tone="red" title="Excel workspace error" action={<Button size="sm" variant="secondary" onClick={refreshAll}>Retry</Button>}>{pageError}</AlertBanner> : null}

      {!hasFiles ? (
        <Card className="p-6 lg:p-10">
          <div
            onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
            onDragLeave={() => setDragOver(false)}
            onDrop={onDrop}
            className={cx(
              'flex flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-14 text-center transition-colors',
              dragOver ? 'border-brand-500 bg-brand-50/60' : 'border-slate-200 bg-slate-50/40',
            )}
          >
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600 mb-4">
              {uploadBusy ? <Spinner className="w-6 h-6" /> : <FileSpreadsheet className="w-7 h-7" />}
            </div>
            <h2 className="font-display text-lg font-bold text-navy-950">Upload a production tracker</h2>
            <p className="mt-1.5 text-sm text-slate-500 max-w-lg leading-relaxed">
              Drop an XLSX, XLSM, XLS or CSV file here. Columns are detected and mapped automatically. Files are stored on the server and never overwritten.
            </p>
            <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
              <Button icon={Upload} onClick={() => fileInputRef.current?.click()} loading={uploadBusy}>Choose file</Button>
              <Button variant="secondary" icon={FilePlus2} onClick={() => { setNewTitle('Daily Tracker'); setNewError(''); setShowNew(true) }}>Create a tracking workbook instead</Button>
            </div>
            <div className="mt-4 text-[11px] text-slate-400">Maximum 25 MB · Original upload is kept · Each approved change creates a new version</div>
          </div>
        </Card>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-[250px_minmax(0,1fr)] gap-4 items-start">
          {/* File list */}
          <div className="space-y-3 xl:sticky xl:top-20">
            <Card className="overflow-hidden">
              <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
                <div className="text-[11px] font-bold uppercase tracking-[0.08em] text-slate-500">Workbooks</div>
                <Badge tone="slate">{files.length}</Badge>
              </div>
              <div className="p-2 space-y-1 max-h-[360px] overflow-y-auto">
                {files.map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => { if (f.id !== activeId) setActiveId(f.id) }}
                    className={cx(
                      'w-full text-left rounded-xl px-3 py-2.5 transition-colors border',
                      f.id === activeId ? 'bg-navy-50/60 border-navy-200' : 'border-transparent hover:bg-slate-50',
                    )}
                  >
                    <div className="flex items-start gap-2.5">
                      <FileSpreadsheet className={cx('w-4 h-4 mt-0.5 shrink-0', f.id === activeId ? 'text-brand-600' : 'text-slate-400')} />
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-semibold text-navy-950 truncate" title={f.filename}>{f.filename}</div>
                        <div className="mt-0.5 text-[10.5px] text-slate-400 truncate">v{f.current_version} · {fmtNum(f.row_count)} rows · {f.active_sheet}</div>
                      </div>
                    </div>
                  </button>
                ))}
              </div>
              <div
                onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
                onDragLeave={() => setDragOver(false)}
                onDrop={onDrop}
                className={cx('m-2 rounded-xl border border-dashed px-3 py-3 text-center transition-colors', dragOver ? 'border-brand-500 bg-brand-50' : 'border-slate-200 bg-slate-50/50')}
              >
                <button type="button" disabled={uploadBusy} onClick={() => fileInputRef.current?.click()} className="w-full text-[11px] font-semibold text-slate-500 hover:text-navy-800 disabled:opacity-50 flex items-center justify-center gap-1.5">
                  {uploadBusy ? <Spinner className="w-3.5 h-3.5" /> : <Upload className="w-3.5 h-3.5" />} {uploadBusy ? 'Uploading…' : 'Drop or upload another'}
                </button>
              </div>
            </Card>
            <div className="rounded-xl border border-slate-200/80 bg-white p-3.5 shadow-card text-[11px] text-slate-500 leading-relaxed">
              <div className="flex items-center gap-1.5 font-semibold text-navy-950 mb-1"><ShieldCheck className="w-3.5 h-3.5 text-brand-600" /> Safe by design</div>
              Original upload is preserved. Approved edits create a new version (v2, v3…). Old versions stay downloadable.
            </div>
          </div>

          {/* Main */}
          <div className="space-y-4 min-w-0">
            {loadingDetail && !detail ? (
              <Card className="p-6"><PageLoader label="Opening workbook…" /></Card>
            ) : detail ? (
              <>
                <Card className="overflow-hidden">
                  <div className="p-4 border-b border-slate-100 flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                    <div className="flex items-start gap-3 min-w-0">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
                        <FileSpreadsheet className="w-5 h-5" />
                      </div>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h2 className="font-display text-base font-bold text-navy-950 break-all">{detail.filename}</h2>
                          <Badge tone="navy">v{detail.current_version}</Badge>
                          {detail.status === 'generated' ? <Badge tone="teal">Generated tracker</Badge> : null}
                          {detail.preview?.truncated ? <Badge tone="amber">Preview limited to {detail.preview.rows?.length} rows</Badge> : null}
                        </div>
                        <div className="mt-1 text-[11.5px] text-slate-500">
                          {fmtNum(detail.row_count)} data rows · {detail.columns?.length || 0} columns · {humanSize(detail.size_bytes)} · updated {fmtDateTime(detail.updated_at)}
                        </div>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        className={`${INPUT_CLASS} py-2 w-auto max-w-[200px] text-xs`}
                        value={version || String(detail.current_version)}
                        onChange={(e) => setVersion(e.target.value)}
                        title="Choose workbook version to download"
                      >
                        {(detail.versions || []).slice().reverse().map((v) => (
                          <option key={v.version} value={String(v.version)}>
                            v{v.version}{v.version === detail.current_version ? ' (current)' : ''} · {v.description || 'Version'}
                          </option>
                        ))}
                      </select>
                      <Button size="sm" variant="primary" icon={Download} onClick={downloadLatest} loading={downloading}>Download</Button>
                      <IconButton icon={RefreshCw} label="Refresh workbook" onClick={refreshAll} loading={loadingDetail} />
                    </div>
                  </div>

                  <div className="px-4 py-3 flex flex-wrap items-center gap-2 border-b border-slate-100 bg-slate-50/40">
                    <div className="flex items-center gap-2 mr-2">
                      <span className="text-[11px] font-semibold text-slate-500">Sheet</span>
                      <select
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 outline-none focus:border-navy-500 disabled:opacity-60"
                        value={detail.active_sheet}
                        disabled={sheetBusy || (detail.sheet_names || []).length <= 1}
                        onChange={(e) => changeSheet(e.target.value)}
                      >
                        {(detail.sheet_names || []).map((s) => <option key={s} value={s}>{s}</option>)}
                      </select>
                      {sheetBusy ? <Spinner className="w-3.5 h-3.5 text-slate-400" /> : null}
                    </div>
                    <div className="h-5 w-px bg-slate-200 hidden sm:block" />
                    <Button size="sm" variant="secondary" icon={ArrowDownUp} loading={busyAction === 'sort'} disabled={!!busyAction} onClick={() => propose('sort', 'sort', { field: 'due_date', ascending: true }, 'sort')} title="Propose sorting rows by due date">Sort by due date</Button>
                    <Button size="sm" variant="secondary" icon={ListFilter} loading={busyAction === 'conditional'} disabled={!!busyAction} onClick={() => propose('format', 'format', { mode: 'conditional' }, 'conditional')}>Conditional formatting</Button>
                    <Button size="sm" variant="secondary" icon={Paintbrush} loading={busyAction === 'overdue'} disabled={!!busyAction} onClick={() => propose('format', 'format', { mode: 'overdue' }, 'overdue')}>Highlight overdue</Button>
                    <Button size="sm" variant="secondary" icon={Plus} onClick={openAdd} disabled={fields.length === 0}>Add record</Button>
                  </div>

                  {lastProposal ? (
                    <div className="px-4 pt-3">
                      <AlertBanner tone="amber" title="Proposal waiting for your approval" icon={ShieldCheck} action={<Link to="/approvals"><Button size="sm" variant="amber">Open Approval Center</Button></Link>}>
                        {lastProposal.title}. Nothing has been written to the workbook yet.
                      </AlertBanner>
                    </div>
                  ) : null}

                  {detail.preview_error ? (
                    <div className="p-4"><AlertBanner tone="red" title="Preview could not be read">{detail.preview_error}</AlertBanner></div>
                  ) : null}

                  <div className="p-4">
                    {preview ? (
                      <>
                        <PreviewTable detail={detail} selectedRow={selectedRow} onSelect={selectRow} />
                        <div className="mt-2 text-[11px] text-slate-400">
                          Showing {preview.rows?.length || 0} of {fmtNum(preview.row_count)} rows · Click a row to edit or remove it with approval.
                        </div>
                        {preview.truncated ? (
                          <div className="mt-1 text-[11px] text-amber-600">Preview is limited to {preview.rows?.length} rows. Analysis covers all rows.</div>
                        ) : null}
                      </>
                    ) : !detail.preview_error ? (
                      <div className="text-sm text-slate-400 py-6 text-center">No preview available.</div>
                    ) : null}

                    {selected && fields.length > 0 ? (
                      <div className="mt-4 rounded-xl border border-sky-200 bg-sky-50/40 p-4 animate-fade-up">
                        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                          <div>
                            <div className="text-[13px] font-bold text-navy-950">Edit row {selected.row_number}</div>
                            <div className="text-[11px] text-slate-500 mt-0.5">Only changed fields become part of the proposal. A new workbook version is written after approval.</div>
                          </div>
                          <div className="flex items-center gap-2">
                            <Button size="sm" variant="secondary" onClick={() => setSelectedRow(null)} disabled={savingEdit}>Cancel</Button>
                            <Button size="sm" variant="danger-outline" icon={Trash2} onClick={() => { setEditError(''); setShowDelete(true) }} disabled={savingEdit}>Remove row</Button>
                            <Button size="sm" variant="success" icon={Check} onClick={saveEdit} loading={savingEdit}>Save &amp; propose</Button>
                          </div>
                        </div>
                        {editError ? <AlertBanner tone="red" title="Could not save the edit" className="mb-3">{editError}</AlertBanner> : null}
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                          {fields.map((f) => (
                            <Field key={f} label={FIELD_LABELS[f] || f} className={['remarks', 'description'].includes(f) ? 'sm:col-span-2 lg:col-span-3' : ''}>
                              {fieldInput(f, editForm[f] ?? '', (v) => setEditForm((prev) => ({ ...prev, [f]: v })))}
                            </Field>
                          ))}
                        </div>
                      </div>
                    ) : selected && fields.length === 0 ? (
                      <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/60 p-4 text-xs text-amber-800">
                        No columns are mapped yet. Open <b>Column mapping</b> below and map at least one field to edit rows.
                      </div>
                    ) : null}
                  </div>

                  <div className="px-4 pb-4">
                    <button
                      type="button"
                      onClick={() => setShowMapping((v) => !v)}
                      className="w-full flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-left hover:bg-slate-50 transition-colors"
                    >
                      <div>
                        <div className="text-xs font-semibold text-navy-950">Column mapping</div>
                        <div className="text-[11px] text-slate-400 mt-0.5">{fields.length} of {FIELD_OPTIONS.length} production fields mapped · {fields.map((f) => FIELD_LABELS[f]).slice(0, 4).join(', ')}{fields.length > 4 ? '…' : ''}</div>
                      </div>
                      {showMapping ? <ChevronUp className="w-4 h-4 text-slate-400" /> : <ChevronDown className="w-4 h-4 text-slate-400" />}
                    </button>
                    {showMapping ? (
                      <div className="mt-2">
                        <MappingPanel
                          detail={detail}
                          token={token}
                          notify={notify}
                          onClose={() => setShowMapping(false)}
                          onSaved={(updated) => {
                            setDetail(updated)
                            setShowMapping(false)
                            setSelectedRow(null)
                            setAnalysisLoading(true)
                            apiFetch(token, `/api/excel/files/${detail.id}/analysis`)
                              .then((a) => setAnalysis(a))
                              .catch(() => setAnalysis(null))
                              .finally(() => setAnalysisLoading(false))
                          }}
                        />
                      </div>
                    ) : null}
                  </div>
                </Card>

                <SectionCard
                  title="Workbook insights"
                  subtitle="Calculated from all rows on the active sheet using your current planning rules."
                  icon={Search}
                  action={<Button size="sm" variant="ghost" icon={RefreshCw} onClick={refreshAll} loading={loadingDetail || analysisLoading}>Refresh</Button>}
                >
                  {analysisLoading && !analysis ? <PageLoader label="Analysing workbook…" /> : !analysis ? (
                    <div className="text-sm text-slate-400 py-6 text-center">Analysis is not available for this sheet yet. Check the column mapping.</div>
                  ) : (
                    <div className="space-y-4">
                      {(analysis.duplicates || []).length > 0 ? (
                        <AlertBanner tone="amber" title={`${analysis.duplicates.length} duplicate order number${analysis.duplicates.length === 1 ? '' : 's'} found`} icon={AlertTriangle}>
                          {analysis.duplicates.map((d) => `${d.order_number} appears ${d.count} times (row${d.row_numbers?.length > 1 ? 's' : ''} ${d.row_numbers?.join(', ')})`).join(' · ')}
                        </AlertBanner>
                      ) : null}
                      <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-2.5">
                        <MiniStat label="Rows" value={fmtNum(summary?.total_orders ?? 0)} tone="navy" />
                        <MiniStat label="Planned qty" value={fmtNum(summary?.planned_quantity ?? 0)} />
                        <MiniStat label="Actual qty" value={fmtNum(summary?.actual_quantity ?? 0)} tone="green" />
                        <MiniStat label="Pending qty" value={fmtNum(summary?.pending_quantity ?? 0)} tone="amber" />
                        <MiniStat label="Achievement" value={fmtPct(summary?.achievement_pct ?? 0)} tone="blue" />
                        <MiniStat label="Delayed" value={fmtNum(summary?.delayed_orders ?? 0)} tone={(summary?.delayed_orders || 0) > 0 ? 'red' : 'green'} hint={`${fmtNum(summary?.completed_orders ?? 0)} completed`} />
                      </div>
                      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                        <div>
                          <div className="text-xs font-bold text-navy-950 mb-2">Pending quantity by production line</div>
                          {(analysis.by_line || []).length === 0 ? (
                            <div className="rounded-xl border border-dashed border-slate-200 p-4 text-xs text-slate-400">No production line data is mapped.</div>
                          ) : (
                            <div className="rounded-xl border border-slate-200 overflow-hidden">
                              <table className="w-full text-left text-xs">
                                <thead className="bg-slate-50">
                                  <tr>
                                    {['Line', 'Orders', 'Planned', 'Actual', 'Pending', 'Ach. %'].map((h) => <th key={h} className={cx('px-3 py-2 text-[10px] font-bold uppercase tracking-wide text-slate-500 border-b border-slate-200', ['Orders', 'Planned', 'Actual', 'Pending', 'Ach. %'].includes(h) && 'text-right')}>{h}</th>)}
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100">
                                  {analysis.by_line.map((l) => (
                                    <tr key={l.line}>
                                      <td className="px-3 py-2 font-semibold text-navy-950">{l.line}</td>
                                      <td className="px-3 py-2 text-right tabular">{fmtNum(l.orders)}</td>
                                      <td className="px-3 py-2 text-right tabular">{fmtNum(l.planned)}</td>
                                      <td className="px-3 py-2 text-right tabular">{fmtNum(l.actual)}</td>
                                      <td className="px-3 py-2 text-right tabular font-semibold text-amber-700">{fmtNum(l.pending)}</td>
                                      <td className="px-3 py-2 text-right tabular">{fmtPct(l.achievement_pct ?? 0, 0)}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                        </div>
                        <div>
                          <div className="text-xs font-bold text-navy-950 mb-2">Status mix (classified)</div>
                          <div className="rounded-xl border border-slate-200 p-4 space-y-2.5">
                            {(analysis.status_mix || []).length === 0 ? <div className="text-xs text-slate-400">No status data available.</div> : analysis.status_mix.map((s) => {
                              const total = summary?.total_orders || 1
                              return (
                                <div key={s.status} className="flex items-center gap-3 text-xs">
                                  <div className="w-24 shrink-0"><StatusBadge status={s.status} tone={statusTone(s.status)} /></div>
                                  <ProgressBar value={(s.count / total) * 100} className="flex-1" tone={s.status === 'Completed' ? 'bg-emerald-500' : s.status === 'Delayed' ? 'bg-red-500' : s.status === 'On Hold' ? 'bg-amber-500' : 'bg-sky-500'} />
                                  <span className="w-8 text-right font-semibold tabular text-navy-950">{s.count}</span>
                                </div>
                              )
                            })}
                          </div>
                          <div className="mt-2 text-[11px] text-slate-400 leading-relaxed">Row math follows the same rules as the planner: Pending = Planned − Actual; Achievement = Actual ÷ Planned × 100. Calculated rows are not written to the workbook by this page.</div>
                        </div>
                      </div>
                    </div>
                  )}
                </SectionCard>
              </>
            ) : (
              <Card className="p-8"><EmptyState icon={FileSpreadsheet} title="Select a workbook" text="Choose a workbook on the left or upload a new one." /></Card>
            )}
          </div>
        </div>
      )}

      {/* New tracking workbook */}
      <Modal
        open={showNew}
        onClose={creating ? () => {} : () => setShowNew(false)}
        title="Create a new production tracking workbook"
        subtitle="Built from the current planner orders. Contains Production Orders, Operation Status and a formula Summary sheet. Existing files are never touched."
        size="sm"
        footer={(
          <>
            <Button variant="secondary" onClick={() => setShowNew(false)} disabled={creating}>Cancel</Button>
            <Button icon={FilePlus2} onClick={createWorkbook} loading={creating}>Create workbook</Button>
          </>
        )}
      >
        {newError ? <AlertBanner tone="red" title="Could not create the workbook" className="mb-4">{newError}</AlertBanner> : null}
        <Field label="Workbook title" hint="The file is saved as Title_With_Underscores.xlsx. Leave blank for Production_Tracker.xlsx.">
          <input className={INPUT_CLASS} value={newTitle} onChange={(e) => setNewTitle(e.target.value)} placeholder="Daily Tracker" />
        </Field>
        <div className="mt-4 rounded-xl bg-slate-50 border border-slate-200 p-3 text-[11.5px] text-slate-500 leading-relaxed">
          Columns include Order Number, Material, Description, Planned / Actual / Pending Quantity, Achievement %, Start / Due Date, Status, Delay Days, Line, Work Center and Remarks. Status rows are calculated from the current order data.
        </div>
      </Modal>

      {/* Add record */}
      <Modal
        open={showAdd}
        onClose={adding ? () => {} : () => setShowAdd(false)}
        title={`Add a production record to ${detail?.filename || 'workbook'}`}
        subtitle={`A new row is appended to sheet "${detail?.active_sheet || ''}" as a new workbook version after approval.`}
        size="lg"
        footer={(
          <>
            <Button variant="secondary" onClick={() => setShowAdd(false)} disabled={adding}>Cancel</Button>
            <Button icon={Plus} onClick={submitAdd} loading={adding}>Propose new row</Button>
          </>
        )}
      >
        {addError ? <AlertBanner tone="red" title="Could not propose the new row" className="mb-4">{addError}</AlertBanner> : null}
        {fields.length === 0 ? (
          <AlertBanner tone="amber" title="No columns are mapped">Close this dialog, open Column mapping and map the fields first.</AlertBanner>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {fields.map((f) => (
              <Field key={f} label={FIELD_LABELS[f] || f} className={['remarks', 'description'].includes(f) ? 'sm:col-span-2' : ''} hint={f === 'order_number' ? 'Recommended identifier for the new row.' : undefined}>
                {fieldInput(f, addForm[f] ?? '', (v) => setAddForm((prev) => ({ ...prev, [f]: v })))}
              </Field>
            ))}
          </div>
        )}
        <div className="mt-4 text-[11px] text-slate-400">Blank fields are left empty. Numeric and date fields are validated before the proposal is created.</div>
      </Modal>

      {/* Delete row confirmation */}
      <Modal
        open={showDelete}
        onClose={savingEdit ? () => {} : () => setShowDelete(false)}
        title={`Remove row ${selectedRow}?`}
        subtitle="This does not delete data immediately. A removal proposal is created first."
        size="sm"
        footer={(
          <>
            <Button variant="secondary" onClick={() => setShowDelete(false)} disabled={savingEdit}>Cancel</Button>
            <Button variant="danger" icon={Trash2} onClick={confirmDelete} loading={savingEdit}>Propose row removal</Button>
          </>
        )}
      >
        <p className="text-sm text-slate-600 leading-relaxed">
          Row <span className="font-semibold text-navy-950">{selectedRow}</span> will be removed only after you approve the proposal. The current workbook version stays available in the version history.
        </p>
        {editError ? <AlertBanner tone="red" className="mt-3">{editError}</AlertBanner> : null}
      </Modal>
    </div>
  )
}
