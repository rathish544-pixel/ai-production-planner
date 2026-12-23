import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, FlaskConical, PlugZap, RefreshCw, Save, Server, ShieldCheck } from 'lucide-react'
import {
  AlertBanner, Badge, Button, Field, INPUT_CLASS, PageHeader, PageLoader, SectionCard,
} from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { fmtDateTime, timeAgo } from '../lib/format'

const ADAPTER_LABEL = {
  odata: 'SAP S/4HANA OData API',
  ecc_middleware: 'SAP ECC RFC/BAPI middleware',
  gui_runner: 'Authorized Windows GUI runner',
}

function formFrom(payload) {
  const eff = payload?.effective || {}
  return {
    mode: eff.mode || 'demo',
    adapter: eff.adapter || 'odata',
    odata_base_url: eff.odata_base_url || '',
    middleware_base_url: eff.middleware_base_url || '',
    gui_runner_url: eff.gui_runner_url || '',
    orders_path: eff.orders_path || '',
    operations_path: eff.operations_path || '',
    materials_path: eff.materials_path || '',
    client: eff.client || '',
    verify_ssl: eff.verify_ssl !== false,
  }
}

export default function SapConnection() {
  const { token, user, notify, refreshCore } = useApp()
  const [data, setData] = useState(null)
  const [form, setForm] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [formError, setFormError] = useState('')
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [saved, setSaved] = useState(false)
  const isAdmin = user?.role === 'admin'

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      const res = await apiFetch(token, '/api/sap/settings')
      setData(res)
      setForm(formFrom(res))
      refreshCore?.()
    } catch (e) {
      setError(e.message)
    } finally {
      if (!silent) setLoading(false)
    }
  }, [token, refreshCore])

  useEffect(() => { load() }, [load])

  const setF = (key, value) => { setSaved(false); setForm((f) => ({ ...f, [key]: value })) }

  const save = async () => {
    setFormError('')
    setSaved(false)
    if (!form) return
    if (form.mode === 'live' && !isAdmin) return
    setSaving(true)
    try {
      const res = await apiFetch(token, '/api/sap/settings', {
        method: 'PUT',
        body: {
          mode: form.mode,
          adapter: form.adapter,
          odata_base_url: form.odata_base_url,
          middleware_base_url: form.middleware_base_url,
          gui_runner_url: form.gui_runner_url,
          orders_path: form.orders_path,
          operations_path: form.operations_path,
          materials_path: form.materials_path,
          client: form.client,
          verify_ssl: Boolean(form.verify_ssl),
        },
      })
      setData(res)
      setForm(formFrom(res))
      setSaved(true)
      notify('SAP connection settings saved. Secrets stay on the server.', 'success')
      refreshCore?.()
    } catch (e) {
      setFormError(e.message)
    } finally {
      setSaving(false)
    }
  }

  const test = async () => {
    setTesting(true)
    try {
      const res = await apiFetch(token, '/api/sap/test', { method: 'POST' })
      setData((prev) => ({ ...prev, status: res }))
      if (res.mode === 'demo') notify('Demo adapter responds. Synthetic data only — no live SAP system is called.', 'info')
      else if (res.connected) notify('Live SAP connection check passed.', 'success')
      else notify(res.message || 'SAP connection check failed.', 'error')
      refreshCore?.()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setTesting(false)
    }
  }

  if (loading) return <PageLoader label="Loading SAP connection…" />
  if (error || !data) {
    return (
      <div>
        <PageHeader title="SAP Connection" subtitle="Connection mode, adapter and endpoint settings" />
        <AlertBanner tone="red" title="Could not load SAP connection settings" action={<Button size="sm" variant="secondary" icon={RefreshCw} onClick={() => load()}>Retry</Button>}>{error || 'No settings data.'}</AlertBanner>
      </div>
    )
  }

  const status = data.status || {}
  const demo = status.mode === 'demo'
  const missing = status.missing_config || []
  const secrets = data.secrets_set || {}

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Integration"
        title="SAP Connection"
        subtitle="Check the adapter status and set non-secret connection details. Credentials and tokens stay in backend/.env only."
        actions={(
          <>
            <Button variant="secondary" icon={RefreshCw} onClick={() => load(true)} disabled={saving || testing}>Refresh</Button>
            <Button variant="secondary" icon={PlugZap} onClick={test} loading={testing}>Test connection</Button>
          </>
        )}
      />

      <SectionCard title="Current connection status" subtitle="Read-only status from the active adapter. No secrets are shown." icon={Server}>
        <div className="flex flex-wrap items-center gap-2 mb-4">
          <Badge tone={demo ? 'violet' : status.connected ? 'green' : status.configured ? 'amber' : 'red'} dot>
            {demo ? 'SAP Demo Mode' : status.connected ? 'SAP Live Mode · connected' : status.configured ? 'SAP Live Mode · ready' : 'SAP Live Mode · configuration missing'}
          </Badge>
          <Badge tone="slate">{ADAPTER_LABEL[status.adapter] || status.adapter || '—'}</Badge>
          <Badge tone={status.configured ? 'green' : 'red'}>{status.configured ? 'Configuration present' : 'Configuration missing'}</Badge>
        </div>
        {demo ? (
          <AlertBanner tone="violet" icon={FlaskConical} title="Demo mode is active">
            All records are synthetic sample data. No live SAP system is contacted. Demo updates change only the local planner database and still need approval.
          </AlertBanner>
        ) : missing.length > 0 ? (
          <AlertBanner tone="amber" icon={AlertTriangle} title="Missing configuration">
            <div>{status.message}</div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {missing.map((m) => <span key={m} className="rounded-md bg-white px-2 py-0.5 font-mono text-[11px] text-amber-900 ring-1 ring-inset ring-amber-300">{m}</span>)}
            </div>
            <div className="mt-2 text-[11px]">Add missing credentials or tokens to <span className="font-mono">backend/.env</span>, then restart the backend.</div>
          </AlertBanner>
        ) : (
          <AlertBanner tone={status.connected ? 'green' : 'amber'} icon={status.connected ? CheckCircle2 : AlertTriangle} title={status.connected ? 'Live SAP adapter is connected' : 'Adapter is configured but not connected yet'}>
            {status.message || 'Press Test connection to verify the live adapter.'}
          </AlertBanner>
        )}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 mt-4 text-xs">
          <div className="rounded-xl border border-slate-200 bg-slate-50/60 px-3.5 py-3">
            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Last connection check</div>
            <div className="mt-0.5 font-semibold text-navy-950">{status.last_checked_at ? fmtDateTime(status.last_checked_at) : 'Not checked yet'}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50/60 px-3.5 py-3">
            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Last SAP sync</div>
            <div className="mt-0.5 font-semibold text-navy-950">{status.last_sync_at ? timeAgo(status.last_sync_at) : 'Never'}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50/60 px-3.5 py-3">
            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Last settings update</div>
            <div className="mt-0.5 font-semibold text-navy-950">{data.updated_at ? `${fmtDateTime(data.updated_at)}${data.updated_by ? ` by ${data.updated_by}` : ''}` : 'Environment defaults'}</div>
          </div>
        </div>
      </SectionCard>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <SectionCard className="xl:col-span-8" title="Non-secret connection settings" subtitle="Saved in the app database and audited. Empty URL or path fields fall back to backend/.env values." icon={ShieldCheck}
          action={<Badge tone="slate">Admin controlled</Badge>}
        >
          {!isAdmin ? (
            <AlertBanner tone="amber" title="Read-only for your role" className="mb-4">
              Only an administrator can change SAP connection settings. You can review the active values below.
            </AlertBanner>
          ) : null}
          {formError ? <AlertBanner tone="red" title="Could not save SAP settings" className="mb-4">{formError}</AlertBanner> : null}
          {saved ? <AlertBanner tone="green" title="SAP connection settings saved" icon={CheckCircle2} className="mb-4">Connection status was refreshed with the new settings.</AlertBanner> : null}

          <fieldset disabled={!isAdmin || saving} className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Field label="Mode" hint="Demo uses synthetic data. Live uses the configured adapter.">
                <select className={INPUT_CLASS} value={form.mode} onChange={(e) => setF('mode', e.target.value)}>
                  <option value="demo">Demo mode (synthetic data)</option>
                  <option value="live">Live SAP mode</option>
                </select>
              </Field>
              <Field label="Adapter" hint="Adapter used when mode is live.">
                <select className={INPUT_CLASS} value={form.adapter} onChange={(e) => setF('adapter', e.target.value)}>
                  <option value="odata">SAP S/4HANA OData API</option>
                  <option value="ecc_middleware">SAP ECC RFC/BAPI middleware</option>
                  <option value="gui_runner">Authorized Windows GUI runner</option>
                </select>
              </Field>
            </div>

            {form.adapter === 'odata' ? (
              <>
                <Field label="SAP OData base URL" hint="Example: https://sap-host:8443. Leave empty to use SAP_ODATA_BASE_URL from backend/.env.">
                  <input type="url" className={INPUT_CLASS} placeholder="https://sap-host:8443" value={form.odata_base_url} onChange={(e) => setF('odata_base_url', e.target.value)} />
                </Field>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <Field label="SAP client" hint="Client number, for example 100.">
                    <input type="text" className={INPUT_CLASS} value={form.client} onChange={(e) => setF('client', e.target.value)} />
                  </Field>
                  <Field label="Orders path" hint="OData path for production orders.">
                    <input type="text" className={INPUT_CLASS} value={form.orders_path} onChange={(e) => setF('orders_path', e.target.value)} />
                  </Field>
                  <Field label="Operations path" hint="OData path for production operations.">
                    <input type="text" className={INPUT_CLASS} value={form.operations_path} onChange={(e) => setF('operations_path', e.target.value)} />
                  </Field>
                  <Field label="Materials path" hint="Optional approved stock API path. Leave empty to disable material reads.">
                    <input type="text" className={INPUT_CLASS} value={form.materials_path} onChange={(e) => setF('materials_path', e.target.value)} />
                  </Field>
                </div>
                <label className="flex items-center gap-2 text-xs text-slate-600">
                  <input type="checkbox" checked={Boolean(form.verify_ssl)} onChange={(e) => setF('verify_ssl', e.target.checked)} />
                  Verify TLS certificate
                </label>
              </>
            ) : form.adapter === 'ecc_middleware' ? (
              <Field label="Middleware base URL" hint="Example: https://middleware.company.local. Leave empty to use SAP_ECC_MIDDLEWARE_URL.">
                <input type="url" className={INPUT_CLASS} placeholder="https://middleware.company.local" value={form.middleware_base_url} onChange={(e) => setF('middleware_base_url', e.target.value)} />
              </Field>
            ) : (
              <Field label="GUI runner URL" hint="Example: http://runner-pc:8081. Leave empty to use SAP_GUI_RUNNER_URL.">
                <input type="url" className={INPUT_CLASS} placeholder="http://runner-pc:8081" value={form.gui_runner_url} onChange={(e) => setF('gui_runner_url', e.target.value)} />
              </Field>
            )}
          </fieldset>

          {isAdmin ? (
            <div className="mt-5 pt-4 border-t border-slate-100 flex flex-wrap items-center justify-between gap-3">
              <div className="text-[11px] text-slate-400">Secrets never appear here. Use backend/.env for credentials and tokens.</div>
              <div className="flex items-center gap-2">
                <Button variant="secondary" onClick={() => { setForm(formFrom(data)); setFormError(''); setSaved(false) }} disabled={saving}>Reset to saved</Button>
                <Button icon={Save} onClick={save} loading={saving}>Save connection settings</Button>
              </div>
            </div>
          ) : null}
        </SectionCard>

        <div className="xl:col-span-4 space-y-4">
          <SectionCard title="Secret status" subtitle="Only whether each backend secret is set. Values are never sent to the browser." icon={ShieldCheck}>
            <div className="space-y-2 text-xs">
              {Object.entries(secrets).map(([name, isSet]) => (
                <div key={name} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                  <span className="font-mono text-[11px] text-slate-600">{name}</span>
                  <Badge tone={isSet ? 'green' : 'amber'}>{isSet ? 'Set on server' : 'Not set'}</Badge>
                </div>
              ))}
            </div>
            <p className="mt-3 text-[11px] text-slate-400 leading-relaxed">{data.secret_note}</p>
          </SectionCard>

          <SectionCard title="Write safety" subtitle="Safeguards that apply to live SAP." icon={ShieldCheck}>
            <ul className="space-y-2 text-[11.5px] text-slate-600 leading-relaxed">
              {[
                'Every SAP write creates an approval proposal first. Nothing is sent before approval.',
                'Live proposals are bound to the current SAP record and become invalid if it changes.',
                'Every approved write is read back from SAP and verified.',
                'Release, hold, cancel, close and delete status changes are blocked for live SAP.',
                'Credentials and tokens stay in backend/.env, never in the database or browser.',
              ].map((text) => (
                <li key={text} className="flex items-start gap-2"><CheckCircle2 className="w-3.5 h-3.5 mt-0.5 shrink-0 text-brand-600" /><span>{text}</span></li>
              ))}
            </ul>
          </SectionCard>
        </div>
      </div>
    </div>
  )
}
