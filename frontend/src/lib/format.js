export function cx(...args) {
  return args.filter(Boolean).join(' ')
}

export function fmtNum(value, maxDigits = 2) {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return String(value)
  return n.toLocaleString('en-US', { maximumFractionDigits: maxDigits })
}

export function fmtPct(value, digits = 1) {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  return `${n.toFixed(digits)}%`
}

export function parseDate(value) {
  if (!value) return null
  if (value instanceof Date) return value
  const s = String(value)
  // Date-only strings are treated as local dates to avoid a one-day shift.
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s)
  if (m) return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? null : d
}

export function fmtDate(value, opts = { day: '2-digit', month: 'short', year: 'numeric' }) {
  const d = parseDate(value)
  if (!d) return '—'
  return new Intl.DateTimeFormat('en-GB', opts).format(d)
}

export function fmtShortDate(value) {
  return fmtDate(value, { day: '2-digit', month: 'short' })
}

export function fmtDateTime(value) {
  const d = parseDate(value)
  if (!d) return '—'
  return new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }).format(d)
}

export function timeAgo(value) {
  const d = parseDate(value)
  if (!d) return '—'
  const diff = (Date.now() - d.getTime()) / 1000
  if (diff < 45) return 'just now'
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`
  if (diff < 86400 * 7) return `${Math.round(diff / 86400)} d ago`
  return fmtDate(d)
}

export function todayISO() {
  const d = new Date()
  const off = d.getTimezoneOffset()
  return new Date(d.getTime() - off * 60000).toISOString().slice(0, 10)
}

export function titleCase(text) {
  if (!text) return ''
  return String(text).replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

const TONE_BY_STATUS = {
  completed: 'green',
  executed: 'green',
  success: 'green',
  connected: 'green',
  available: 'green',
  'in progress': 'blue',
  in_progress: 'blue',
  approved: 'blue',
  active: 'blue',
  'at risk': 'amber',
  at_risk: 'amber',
  delayed: 'red',
  failed: 'red',
  error: 'red',
  invalidated: 'violet',
  'on hold': 'amber',
  on_hold: 'amber',
  pending: 'amber',
  'not started': 'slate',
  not_started: 'slate',
  rejected: 'slate',
  cancelled: 'slate',
  ready: 'amber',
  demo: 'violet',
  not_configured: 'red',
  shortage: 'red',
  tight: 'amber',
  overloaded: 'red',
  'within capacity': 'green',
  warning: 'amber',
  critical: 'red',
}

export function statusTone(status) {
  return TONE_BY_STATUS[String(status || '').toLowerCase()] || 'slate'
}

export const STATUS_LABELS = {
  Completed: 'Completed',
  'In Progress': 'In Progress',
  Delayed: 'Delayed',
  'On Hold': 'On Hold',
  'Not Started': 'Not Started',
}

export const FIELD_LABELS = {
  order_number: 'Order Number',
  material_number: 'Material Number',
  description: 'Description',
  planned_quantity: 'Planned Quantity',
  actual_quantity: 'Actual Quantity',
  pending_quantity: 'Pending Quantity',
  unit_price: 'Unit Price',
  revenue: 'Revenue',
  start_date: 'Start Date',
  due_date: 'Due Date',
  operation_number: 'Operation Number',
  operation_description: 'Operation Description',
  operation_status: 'Operation Status',
  production_line: 'Production Line',
  work_center: 'Work Center',
  remarks: 'Remarks',
}

export const FIELD_GROUPS = [
  { label: 'Order', fields: ['order_number', 'material_number', 'description', 'planned_quantity', 'actual_quantity', 'pending_quantity', 'unit_price', 'revenue', 'start_date', 'due_date'] },
  { label: 'Operation', fields: ['operation_number', 'operation_description', 'operation_status'] },
  { label: 'Resources', fields: ['production_line', 'work_center', 'remarks'] },
]

export function approvalFieldLabel(field) {
  const map = {
    planned_quantity: 'Planned Quantity', actual_quantity: 'Actual Quantity', due_date: 'Due Date', start_date: 'Start Date',
    remarks: 'Remarks', description: 'Description', raw_status: 'Source Status', status: 'Operation Status',
    actual_qty: 'Actual Quantity', work_center: 'Work Center', operation_description: 'Operation Description',
  }
  return map[field] || FIELD_LABELS[field] || titleCase(field)
}

export function isNumericField(field) {
  return ['planned_quantity', 'actual_quantity', 'pending_quantity', 'unit_price', 'revenue', 'actual_qty', 'planned_qty', 'pending_qty'].includes(field)
}

export function isDateField(field) {
  return ['start_date', 'due_date', 'end_date'].includes(field)
}

export const ACTION_LABELS = {
  user_login: 'User signed in',
  sap_sync: 'SAP synchronisation',
  sap_connection_test: 'SAP connection test',
  excel_uploaded: 'Excel workbook uploaded',
  excel_mapping_updated: 'Column mapping updated',
  excel_workbook_created: 'Tracking workbook created',
  approval_requested: 'Approval requested',
  approval_approved: 'Proposal approved',
  approval_rejected: 'Proposal rejected',
  approval_edited: 'Proposal edited',
  approval_executed: 'Change executed',
  approval_execution_failed: 'Execution failed',
  approval_invalidated: 'Proposal invalidated',
  report_generated: 'Report generated',
  settings_updated: 'Planning rules updated',
  sap_settings_updated: 'SAP connection settings updated',
}

export function truncate(text, n = 120) {
  const s = String(text ?? '')
  return s.length > n ? `${s.slice(0, n - 1)}…` : s
}
