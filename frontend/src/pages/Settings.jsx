import { useCallback, useEffect, useState } from 'react'
import {
  AlertTriangle, CheckCircle2, Cpu, Database, FlaskConical, KeyRound, Lock, Plus, RefreshCw,
  Save, Server, Settings2, ShieldCheck, Trash2, Users,
} from 'lucide-react'
import {
  AlertBanner, Badge, Button, Card, Field, INPUT_CLASS, PageHeader, PageLoader, SectionCard,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { cx, fmtDateTime, fmtNum, timeAgo } from '../lib/format'

const DAYS = [
  { value: 0, label: 'Mon' }, { value: 1, label: 'Tue' }, { value: 2, label: 'Wed' }, { value: 3, label: 'Thu' },
  { value: 4, label: 'Fri' }, { value: 5, label: 'Sat' }, { value: 6, label: 'Sun' },
]

const ADAPTER_LABEL = {
  demo: 'Demo adapter (synthetic data)',
  odata: 'SAP S/4HANA OData API',
  ecc_middleware: 'SAP ECC RFC/BAPI middleware',
  gui_runner: 'Authorized Windows GUI runner',
  ecc: 'SAP ECC RFC/BAPI middleware',
  rfc: 'SAP ECC RFC/BAPI middleware',
  gui: 'Authorized Windows GUI runner',
}

function rulesToForm(rules) {
  const r = rules || {}
  return {
    risk_window_days: String(r.risk_window_days ?? 3),
    completion_threshold_pct: String(r.completion_threshold_pct ?? 100),
    default_daily_capacity: String(r.default_daily_capacity ?? 0),
    working_days: Array.isArray(r.working_days) ? [...r.working_days] : [0, 1, 2, 3, 4],
    on_hold_markers: Array.isArray(r.on_hold_markers) ? r.on_hold_markers.join(', ') : 'HOLD, BLOCK, LOCK',
    lines: Object.entries(r.line_capacity || {}).map(([line, capacity]) => ({ line, capacity: String(capacity) })),
    shifts: Array.isArray(r.shifts) && r.shifts.length ? r.shifts.map((s) => ({ name: s.name || '', share_pct: String(s.share_pct ?? '') })) : [{ name: 'Shift A', share_pct: '50' }, { name: 'Shift B', share_pct: '50' }],
  }
}

function Kap({ label, value, icon: Icon, tone = 'slate' }) {
  const tones = {
    green: 'bg-emerald-50 text-emerald-600', violet: 'bg-violet-50 text-violet-600', amber: 'bg-amber-50 text-amber-600',
    red: 'bg-red-50 text-red-600', blue: 'bg-sky-50 text-sky-600', slate: 'bg-slate-100 text-slate-500',
  }
  return (
    <div className="flex items-center gap-3 rounded-xl border border-slate-200/80 bg-slate-50/50 px-3.5 py-3">
      <div className={cx('flex h-8 w-8 shrink-0 items-center justify-center rounded-lg', tones[tone])}><Icon className="w-4 h-4" /></div>
      <div className="min-w-0">
        <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
        <div className="text-[13px] font-bold text-navy-950 truncate mt-0.5">{value}</div>
      </div>
    </div>
  )
}

export default function SettingsPage() {
  const { token, user, notify, refreshCore } = useApp()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [form, setForm] = useState(null)
  const [rulesError, setRulesError] = useState('')
  const [rulesSaved, setRulesSaved] = useState(false)
  const [savingRules, setSavingRules] = useState(false)
  const [testing, setTesting] = useState(false)

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      const res = await apiFetch(token, '/api/settings')
      setData(res)
      setForm(rulesToForm(res.planning_rules))
      refreshCore?.()
    } catch (e) {
      setError(e.message)
    } finally {
      if (!silent) setLoading(false)
    }
  }, [token, refreshCore])

  useEffect(() => { load() }, [load])

  const isAdmin = user?.role === 'admin'
  const setF = (key, value) => { setRulesSaved(false); setForm((f) => ({ ...f, [key]: value })) }

  const toggleDay = (day) => {
    setRulesSaved(false)
    setForm((f) => {
      const cur = f.working_days || []
      return { ...f, working_days: cur.includes(day) ? cur.filter((d) => d !== day) : [...cur, day].sort((a, b) => a - b) }
    })
  }

  const updateLine = (idx, key, value) => {
    setRulesSaved(false)
    setForm((f) => ({ ...f, lines: f.lines.map((l, i) => (i === idx ? { ...l, [key]: value } : l)) }))
  }

  const updateShift = (idx, key, value) => {
    setRulesSaved(false)
    setForm((f) => ({ ...f, shifts: f.shifts.map((s, i) => (i === idx ? { ...s, [key]: value } : s)) }))
  }

  const saveRules = async () => {
    setRulesError('')
    setRulesSaved(false)
    if (!form) return
    const risk = Number(form.risk_window_days)
    const threshold = Number(form.completion_threshold_pct)
    const capacity = Number(form.default_daily_capacity)
    if (!Number.isFinite(risk) || risk < 0 || risk > 30) { setRulesError('Risk window must be a number between 0 and 30 days.'); return }
    if (!Number.isFinite(threshold) || threshold < 50 || threshold > 150) { setRulesError('Completion threshold must be between 50 and 150 percent.'); return }
    if (!Number.isFinite(capacity) || capacity < 0) { setRulesError('Default daily capacity must be zero or a positive number.'); return }
    if (!form.working_days || form.working_days.length === 0) { setRulesError('Select at least one working day.'); return }
    const markers = form.on_hold_markers.split(',').map((x) => x.trim()).filter(Boolean)
    if (markers.length === 0) { setRulesError('Add at least one on-hold status marker.'); return }
    const lineMap = {}
    for (const row of form.lines) {
      const name = String(row.line || '').trim()
      const cap = Number(row.capacity)
      if (!name && String(row.capacity || '').trim() === '') continue
      if (!name) { setRulesError('Every capacity row needs a production line name.'); return }
      if (!Number.isFinite(cap) || cap < 0) { setRulesError(`Capacity for ${name} must be zero or a positive number.`); return }
      if (Object.prototype.hasOwnProperty.call(lineMap, name)) { setRulesError(`Line "${name}" appears more than once.`); return }
      lineMap[name] = cap
    }
    const shifts = []
    const seenShifts = new Set()
    for (const row of form.shifts || []) {
      const name = String(row.name || '').trim()
      if (!name) { setRulesError('Every shift row needs a shift name.'); return }
      if (seenShifts.has(name.toLowerCase())) { setRulesError(`Shift "${name}" appears more than once.`); return }
      seenShifts.add(name.toLowerCase())
      const share = Number(row.share_pct)
      if (!Number.isFinite(share) || share <= 0 || share > 100) { setRulesError(`Share for ${name} must be above 0 and up to 100 percent.`); return }
      shifts.push({ name, share_pct: share })
    }
    if (shifts.length === 0 || shifts.length > 6) { setRulesError('Add between 1 and 6 shifts.'); return }
    const totalShare = shifts.reduce((sum, s) => sum + s.share_pct, 0)
    if (Math.abs(totalShare - 100) > 0.01) { setRulesError(`Shift shares must add up to 100%. Current total is ${totalShare}%.`); return }
    setSavingRules(true)
    try {
      const res = await apiFetch(token, '/api/settings/planning-rules', {
        method: 'PUT',
        body: {
          risk_window_days: risk,
          completion_threshold_pct: threshold,
          default_daily_capacity: capacity,
          working_days: form.working_days,
          on_hold_markers: markers,
          line_capacity: lineMap,
          shifts,
        },
      })
      setData((prev) => ({ ...prev, planning_rules: res.planning_rules }))
      setForm(rulesToForm(res.planning_rules))
      setRulesSaved(true)
      notify('Planning rules saved. Existing order classifications were recalculated.', 'success')
    } catch (e) {
      setRulesError(e.message)
    } finally {
      setSavingRules(false)
    }
  }

  const testConnection = async () => {
    setTesting(true)
    try {
      const res = await apiFetch(token, '/api/sap/test', { method: 'POST' })
      setData((prev) => ({ ...prev, sap: res }))
      if (res.connected && res.mode === 'demo') notify('Demo adapter responds. Synthetic data only — no live SAP system is called.', 'info')
      else if (res.connected) notify('Live SAP connection check passed.', 'success')
      else notify(res.message || 'SAP connection check failed.', 'error')
      refreshCore?.()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setTesting(false)
    }
  }

  if (loading) return <PageLoader label="Loading settings…" />
  if (error || !data) {
    return (
      <div>
        <PageHeader title="Settings & Integrations" subtitle="SAP, AI and planning rules" />
        <AlertBanner tone="red" title="Could not load settings" action={<Button size="sm" variant="secondary" icon={RefreshCw} onClick={() => load()}>Retry</Button>}>{error || 'No settings data.'}</AlertBanner>
      </div>
    )
  }

  const sap = data.sap || {}
  const ai = data.ai || {}
  const app = data.app || {}
  const demo = sap.mode === 'demo'
  const missing = sap.missing_config || []
  const steps = sap.adapter === 'ecc_middleware' || sap.adapter === 'ecc' || sap.adapter === 'rfc'
    ? [['Set the mode', 'In backend/.env set SAP_MODE=live and SAP_ADAPTER=ecc_middleware.'], ['Connect the approved middleware', 'Set SAP_ECC_MIDDLEWARE_URL and SAP_ECC_MIDDLEWARE_TOKEN. The middleware must expose the documented read, propose and write endpoints to your RFC/BAPI wrappers.'], ['Restart and test', 'Restart the backend, press Test connection, then Sync SAP orders. Every write still needs approval and is verified by read-back.']]
    : sap.adapter === 'gui_runner' || sap.adapter === 'gui'
      ? [['Set the mode', 'In backend/.env set SAP_MODE=live and SAP_ADAPTER=gui_runner.'], ['Connect the Windows runner', 'Set SAP_GUI_RUNNER_URL and SAP_GUI_RUNNER_TOKEN. Run the authorized local runner on the company network; it executes approved transactions in SAP GUI.'], ['Restart and test', 'Restart the backend, press Test connection, then Sync SAP orders. Writes run only after approval and are verified by read-back.']]
      : [['Set the mode', 'In backend/.env set SAP_MODE=live and SAP_ADAPTER=odata.'], ['Add SAP OData credentials', 'Set SAP_ODATA_BASE_URL, SAP_CLIENT, SAP_USERNAME and SAP_PASSWORD. Use an authorized technical user with API access to API_PRODUCTION_ORDER_2_SRV.'], ['Confirm endpoints and write fields', 'Set SAP_ORDERS_PATH, SAP_OPERATIONS_PATH and optionally SAP_MATERIALS_PATH. Agree SAP_ORDER_WRITE_MAP / SAP_OP_WRITE_MAP with your SAP team; unsupported fields return clear errors.'], ['Restart and test', 'Restart the backend, press Test connection, then Sync SAP orders. Every write requires approval and is verified by read-back.']]

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Configuration"
        title="Settings & Integrations"
        subtitle="Connection status, AI provider, planning rules and security posture. Secrets stay on the backend and are never shown in the browser."
        actions={<Button variant="secondary" icon={RefreshCw} onClick={() => load(true)} disabled={savingRules || testing}>Refresh</Button>}
      />

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        {/* SAP integration */}
        <SectionCard className="xl:col-span-7" title="SAP integration" subtitle="Connection mode, adapter status and what is needed for live access." icon={Server}
          action={<Button size="sm" variant="secondary" icon={RefreshCw} onClick={testConnection} loading={testing}>Test connection</Button>}
        >
          <div className="flex flex-wrap items-center gap-2 mb-4">
            <Badge tone={demo ? 'violet' : sap.connected ? 'green' : 'red'} dot>{demo ? 'SAP Demo Mode' : sap.connected ? 'SAP Live Mode · connected' : 'SAP Live Mode · not connected'}</Badge>
            <Badge tone="slate">{ADAPTER_LABEL[sap.adapter] || sap.adapter || 'Adapter unknown'}</Badge>
            <Badge tone={sap.configured ? 'green' : 'red'}>{sap.configured ? 'Configuration present' : 'Configuration missing'}</Badge>
          </div>

          {demo ? (
            <AlertBanner tone="violet" icon={FlaskConical} title="Demo mode is active">
              All orders, operations and material records tagged <span className="font-mono text-[11px]">sap_demo</span> are synthetic sample data. No live SAP system is contacted. Demo writes update only the local planner database, still require approval, and are clearly labelled in the audit log.
            </AlertBanner>
          ) : missing.length > 0 ? (
            <AlertBanner tone="amber" title="SAP Live Mode is missing configuration">
              <div className="mt-1">{sap.message || 'Add the missing backend environment variables, then restart the backend.'}</div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {missing.map((m) => <span key={m} className="rounded-md bg-white px-2 py-0.5 font-mono text-[11px] text-amber-900 ring-1 ring-inset ring-amber-300">{m}</span>)}
              </div>
            </AlertBanner>
          ) : (
            <AlertBanner tone={sap.connected ? 'green' : 'amber'} icon={sap.connected ? CheckCircle2 : AlertTriangle} title={sap.connected ? 'Live SAP adapter is connected' : 'Adapter is configured but not connected yet'}>
              {sap.message || 'Press Test connection to verify the live adapter.'}
            </AlertBanner>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 mt-4">
            <Kap label="Mode" value={demo ? 'Demo (synthetic)' : 'Live'} icon={demo ? FlaskConical : Server} tone={demo ? 'violet' : sap.connected ? 'green' : 'red'} />
            <Kap label="Adapter" value={ADAPTER_LABEL[sap.adapter] || sap.adapter || '—'} icon={Database} tone="blue" />
            <Kap label="Last connection check" value={sap.last_checked_at ? fmtDateTime(sap.last_checked_at) : 'Not checked yet'} icon={ShieldCheck} tone="slate" />
            <Kap label="Last SAP sync" value={sap.last_sync_at ? timeAgo(sap.last_sync_at) : 'Never'} icon={RefreshCw} tone="slate" />
          </div>

          <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50/60 p-4">
            <div className="text-xs font-bold text-navy-950 mb-2.5">Exact steps to connect live SAP</div>
            <ol className="space-y-2.5">
              {steps.map(([title, text], i) => (
                <li key={title} className="flex items-start gap-3">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-navy-900 text-[10px] font-bold text-white mt-0.5">{i + 1}</span>
                  <div>
                    <div className="text-xs font-semibold text-navy-950">{title}</div>
                    <div className="text-[11.5px] text-slate-500 leading-relaxed mt-0.5">{text}</div>
                  </div>
                </li>
              ))}
            </ol>
            <div className="mt-3 pt-3 border-t border-slate-200 text-[11px] text-slate-400 leading-relaxed">
              SAP credentials are read only on the backend from <span className="font-mono">backend/.env</span>. They are never sent to the browser or the LLM. Full field maps and adapter contracts are in <span className="font-mono">docs/SAP_INTEGRATION.md</span>. <span className="font-semibold text-slate-500">Never commit backend/.env.</span>
            </div>
          </div>
        </SectionCard>

        {/* AI + security */}
        <div className="xl:col-span-5 space-y-4">
          <SectionCard title="AI configuration" subtitle="One agent with internal tools. Provider and keys are controlled by backend environment variables." icon={Cpu}>
            <div className="flex flex-wrap items-center gap-2 mb-3">
              <Badge tone={ai.llm_configured ? 'green' : 'amber'} dot>{ai.llm_configured ? 'LLM provider active' : 'Built-in intent engine active'}</Badge>
              <Badge tone="slate">Requested: {ai.requested_provider || 'local'}</Badge>
            </div>
            <div className="space-y-2 text-xs">
              {[
                ['Active provider', ai.active_provider === 'local' ? 'Built-in intent engine (local)' : ai.active_provider],
                ['Model', ai.model],
                ['Fallback', ai.fallback || 'Built-in intent engine'],
                ['OpenAI-compatible key', ai.openai_key_set ? 'Set on server' : 'Not set'],
                ['Anthropic key', ai.anthropic_key_set ? 'Set on server' : 'Not set'],
              ].map(([label, val]) => (
                <div key={label} className="flex items-start justify-between gap-4 rounded-lg bg-slate-50 border border-slate-200/70 px-3 py-2">
                  <span className="text-slate-500">{label}</span>
                  <span className="font-semibold text-navy-950 text-right break-words">{val}</span>
                </div>
              ))}
            </div>
            <p className="mt-3 text-[11px] text-slate-400 leading-relaxed">
              To use an LLM, set <span className="font-mono">AI_PROVIDER</span> to <span className="font-mono">openai</span>, <span className="font-mono">anthropic</span> or <span className="font-mono">auto</span> and add the matching key in <span className="font-mono">backend/.env</span> (<span className="font-mono">OPENAI_API_KEY</span> or <span className="font-mono">ANTHROPIC_API_KEY</span>), then restart. If the provider fails, the built-in engine handles the command and a visible warning is shown. API keys never reach the browser.
            </p>
          </SectionCard>

          <SectionCard title="Application & security" subtitle="Runtime facts and built-in safeguards." icon={Lock}>
            <div className="grid grid-cols-2 gap-2 mb-3">
              <Kap label="Environment" value={app.env || '—'} icon={Settings2} tone="slate" />
              <Kap label="Database" value={(app.database || '—').toUpperCase()} icon={Database} tone="blue" />
              <Kap label="Version" value={app.version || '1.0.0'} icon={ShieldCheck} tone="green" />
              <Kap label="Approval for writes" value={app.require_approval_for_writes ? 'Always required' : 'Off'} icon={ShieldCheck} tone={app.require_approval_for_writes ? 'green' : 'red'} />
            </div>
            <ul className="space-y-1.5 text-[11.5px] text-slate-600 leading-relaxed">
              {[
                'JWT bearer sessions; passwords are stored as salted hashes (PBKDF2).',
                'SAP credentials, AI keys and tokens stay in backend environment variables.',
                'All writes to SAP and Excel require an approved proposal bound to the source state.',
                'Uploads are validated: XLSX, XLSM, XLS, CSV only, 25 MB maximum, stored under DATA_DIR/uploads.',
                'Original uploads and old workbook versions are never overwritten or deleted.',
                'No unrestricted SQL is executed from AI commands; all queries use the ORM.',
                'Demo mode uses synthetic data only. Do not expose the app publicly without TLS and access control.',
              ].map((t) => (
                <li key={t} className="flex items-start gap-2"><CheckCircle2 className="w-3.5 h-3.5 mt-0.5 shrink-0 text-brand-600" /> <span>{t}</span></li>
              ))}
            </ul>
          </SectionCard>

          <SectionCard title="Demo accounts" subtitle="Local demo users created at first start (development and demo only)." icon={Users}>
            {(data.demo?.users || []).length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 px-3 py-3 text-xs text-slate-500 leading-relaxed">
                Demo accounts are disabled in production. Use the administrator account created from ADMIN_EMAIL and ADMIN_PASSWORD.
              </div>
            ) : (
              <div className="space-y-2">
                {(data.demo?.users || []).map((u) => (
                  <div key={u.email} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 px-3 py-2">
                    <div className="text-xs min-w-0"><div className="font-semibold text-navy-950 truncate">{u.email}</div><div className="text-[10.5px] text-slate-400 capitalize mt-0.5">{u.role}</div></div>
                    <Badge tone={u.role === 'admin' ? 'navy' : 'blue'}>{u.role}</Badge>
                  </div>
                ))}
              </div>
            )}
            <div className="mt-2.5 text-[11px] text-slate-400 leading-relaxed">
              {data.demo?.users?.length ? <>Passwords: <span className="font-mono">{data.demo?.demo_password || 'See README.md'}</span>. Demo accounts exist only outside production (APP_ENV != production).</> : data.demo?.demo_password}
            </div>
          </SectionCard>
        </div>

        {/* Planning rules */}
        <SectionCard className="xl:col-span-12" title="Production planning rules" subtitle="Configurable definitions used by the planning engine. Saving recalculates order status, delay, risk and priority." icon={Settings2}
          action={<Badge tone="slate">Admin controlled</Badge>}
        >
          {!isAdmin ? (
            <AlertBanner tone="amber" title="Read-only for your role" className="mb-4">
              Only an administrator can change planning rules. You can review the active values below. Sign in as <span className="font-mono">admin@demo.local</span> to edit them.
            </AlertBanner>
          ) : null}
          {rulesError ? <AlertBanner tone="red" title="Could not save planning rules" className="mb-4">{rulesError}</AlertBanner> : null}
          {rulesSaved ? <AlertBanner tone="green" title="Planning rules saved" icon={CheckCircle2} className="mb-4">Order classifications, risk flags and priorities were recalculated with the new rules.</AlertBanner> : null}

          <fieldset disabled={!isAdmin || savingRules} className="space-y-5">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Field label="Risk window (days)" hint="Orders due within this many days are flagged at risk. 0–30.">
                <input type="number" min="0" max="30" step="1" className={INPUT_CLASS} value={form.risk_window_days} onChange={(e) => setF('risk_window_days', e.target.value)} />
              </Field>
              <Field label="Completion threshold (%)" hint="Actual ÷ planned at or above this percent counts as complete. 50–150.">
                <input type="number" min="50" max="150" step="1" className={INPUT_CLASS} value={form.completion_threshold_pct} onChange={(e) => setF('completion_threshold_pct', e.target.value)} />
              </Field>
              <Field label="Default daily capacity (qty/day)" hint="Used for lines without a specific capacity. 0 means capacity analysis needs line values.">
                <input type="number" min="0" step="any" className={INPUT_CLASS} value={form.default_daily_capacity} onChange={(e) => setF('default_daily_capacity', e.target.value)} />
              </Field>
            </div>

            <div>
              <div className="block text-xs font-semibold text-slate-600 mb-1.5">Working days</div>
              <div className="flex flex-wrap gap-1.5">
                {DAYS.map((d) => {
                  const active = (form.working_days || []).includes(d.value)
                  return (
                    <button
                      key={d.value}
                      type="button"
                      onClick={() => toggleDay(d.value)}
                      className={cx(
                        'h-9 min-w-[54px] rounded-xl border px-3 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60',
                        active ? 'border-navy-900 bg-navy-900 text-white' : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50',
                      )}
                    >
                      {d.label}
                    </button>
                  )
                })}
              </div>
              <div className="mt-1.5 text-[11px] text-slate-400">Capacity uses only these days to count remaining working days before each due date.</div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Field label="On-hold status markers" hint="Comma-separated source status fragments that mean the order or operation is on hold. Example: HOLD, BLOCK, LOCK.">
                <input type="text" className={INPUT_CLASS} value={form.on_hold_markers} onChange={(e) => setF('on_hold_markers', e.target.value)} />
              </Field>
              <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5 text-[11.5px] text-slate-500 leading-relaxed">
                <div className="font-semibold text-navy-950 mb-1">Core formulas (fixed)</div>
                Pending qty = Planned − Actual (never shown below 0). Achievement = Actual ÷ Planned × 100 (0 when planned is 0). Variance = Actual − Planned. Delay days = current date − due date while incomplete. Duplicate order numbers and missing dates are flagged in Exceptions.
              </div>
            </div>

            <div>
              <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                <div>
                  <div className="text-xs font-semibold text-slate-600">Line capacity overrides (qty/day)</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">Lines not listed here use the default daily capacity.</div>
                </div>
                <Button size="sm" variant="secondary" icon={Plus} onClick={() => setForm((f) => ({ ...f, lines: [...f.lines, { line: '', capacity: '' }] }))}>
                  Add line
                </Button>
              </div>
              {form.lines.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 px-4 py-4 text-xs text-slate-400">
                  No line-specific capacities. The default daily capacity ({fmtNum(Number(form.default_daily_capacity) || 0)}) applies to all lines.
                </div>
              ) : (
                <div className="space-y-2">
                  {form.lines.map((row, idx) => (
                    <div key={idx} className="flex flex-wrap items-center gap-2">
                      <input type="text" placeholder="Production line name" className={`${INPUT_CLASS} flex-1 min-w-[180px] py-2`} value={row.line} onChange={(e) => updateLine(idx, 'line', e.target.value)} />
                      <input type="number" min="0" step="any" placeholder="Qty/day" className={`${INPUT_CLASS} w-[140px] py-2`} value={row.capacity} onChange={(e) => updateLine(idx, 'capacity', e.target.value)} />
                      <button type="button" onClick={() => setForm((f) => ({ ...f, lines: f.lines.filter((_, i) => i !== idx) }))} className="flex h-9 w-9 items-center justify-center rounded-xl border border-red-200 text-red-500 hover:bg-red-50 disabled:opacity-50" title="Remove line" aria-label="Remove line">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div>
              <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                <div>
                  <div className="text-xs font-semibold text-slate-600">Shift targets (% of daily target)</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">Daily line targets are split by these shares. Shares must add up to 100%.</div>
                </div>
                <Button size="sm" variant="secondary" icon={Plus} disabled={(form.shifts || []).length >= 6} onClick={() => setForm((f) => ({ ...f, shifts: [...f.shifts, { name: '', share_pct: '' }] }))}>
                  Add shift
                </Button>
              </div>
              <div className="space-y-2">
                {(form.shifts || []).map((row, idx) => (
                  <div key={idx} className="flex flex-wrap items-center gap-2">
                    <input type="text" placeholder="Shift name" className={`${INPUT_CLASS} flex-1 min-w-[180px] py-2`} value={row.name} onChange={(e) => updateShift(idx, 'name', e.target.value)} />
                    <input type="number" min="0.01" max="100" step="any" placeholder="Share %" className={`${INPUT_CLASS} w-[140px] py-2`} value={row.share_pct} onChange={(e) => updateShift(idx, 'share_pct', e.target.value)} />
                    <button type="button" onClick={() => setForm((f) => ({ ...f, shifts: f.shifts.filter((_, i) => i !== idx) }))} disabled={form.shifts.length <= 1} className="flex h-9 w-9 items-center justify-center rounded-xl border border-red-200 text-red-500 hover:bg-red-50 disabled:opacity-50" title="Remove shift" aria-label="Remove shift">
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                ))}
              </div>
              <div className="mt-1.5 text-[11px] text-slate-400">
                Current total: <span className="font-semibold text-slate-600">{(form.shifts || []).reduce((sum, s) => sum + (Number(s.share_pct) || 0), 0)}%</span>
              </div>
            </div>
          </fieldset>

          {isAdmin ? (
            <div className="mt-5 pt-4 border-t border-slate-100 flex flex-wrap items-center justify-between gap-3">
              <div className="text-[11px] text-slate-400 flex items-center gap-1.5"><KeyRound className="w-3.5 h-3.5" /> Admin action · stored in the database and recorded in the audit log.</div>
              <div className="flex items-center gap-2">
                <Button variant="secondary" onClick={() => { setForm(rulesToForm(data.planning_rules)); setRulesError(''); setRulesSaved(false) }} disabled={savingRules}>Reset to saved</Button>
                <Button icon={Save} onClick={saveRules} loading={savingRules}>Save planning rules</Button>
              </div>
            </div>
          ) : null}
        </SectionCard>
      </div>
    </div>
  )
}
