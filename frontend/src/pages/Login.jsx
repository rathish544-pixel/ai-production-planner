import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ArrowRight, CheckCircle2, Eye, EyeOff, FlaskConical, Lock, ShieldCheck, Sparkles, User,
} from 'lucide-react'
import { BrandMark, BrandWordmark } from '../components/Brand'
import { AlertBanner, Button, Field, INPUT_CLASS } from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'

const FEATURE_NOTES = [
  { icon: Sparkles, title: 'One agent, every command', text: 'Orders, operations, Excel, planning and reports in one conversation.' },
  { icon: ShieldCheck, title: 'Approval before every write', text: 'Nothing changes in SAP or Excel without your explicit approval.' },
  { icon: FlaskConical, title: 'Demo mode is clearly labelled', text: 'Synthetic sample data now. Real SAP adapters are ready to configure.' },
]

function BarsVisual() {
  const bars = [38, 52, 44, 68, 58, 76, 64, 88, 72, 94, 82, 98]
  return (
    <div className="rounded-2xl border border-white/10 bg-white/[0.04] p-5 backdrop-blur-sm">
      <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-[0.14em] text-slate-300/60 mb-4">
        <span>Daily output vs plan</span>
        <span className="text-brand-300">+8.4%</span>
      </div>
      <div className="flex items-end gap-2 h-28">
        {bars.map((h, i) => (
          <div key={i} className="flex-1 flex flex-col justify-end gap-1 h-full">
            <div className="w-full rounded-t-md bg-white/10" style={{ height: `${Math.min(100, h + 6)}%` }}>
              <div className="w-full h-full rounded-t-md bg-gradient-to-t from-brand-500 to-brand-300 opacity-90" style={{ height: `${(h / (h + 6)) * 100}%`, marginTop: 'auto' }} />
            </div>
          </div>
        ))}
      </div>
      <div className="mt-3 flex items-center justify-between text-[10px] text-slate-400">
        <span>Shift A</span><span>Shift B</span><span>Shift C</span>
      </div>
    </div>
  )
}

export default function Login() {
  const { token, login } = useApp()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [demoEnabled, setDemoEnabled] = useState(false)
  const [demoUsers, setDemoUsers] = useState([])

  useEffect(() => {
    if (token) navigate('/dashboard', { replace: true })
  }, [token, navigate])

  useEffect(() => {
    let active = true
    apiFetch(null, '/api/auth/config')
      .then((cfg) => {
        if (!active || !cfg?.demo_enabled || !Array.isArray(cfg.demo_users) || !cfg.demo_users.length) return
        setDemoEnabled(true)
        setDemoUsers(cfg.demo_users)
        setEmail(cfg.demo_users[0].email)
        setPassword(cfg.demo_users[0].password)
      })
      .catch(() => { /* login still works; only demo shortcuts are hidden */ })
    return () => { active = false }
  }, [])

  const submit = async (e) => {
    e.preventDefault()
    if (!email.trim() || !password) { setError('Enter your email and password.'); return }
    setLoading(true)
    setError('')
    try {
      await login(email.trim(), password)
      navigate('/dashboard', { replace: true })
    } catch (err) {
      setError(err.message || 'Sign in failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex bg-canvas">
      <div className="hidden lg:flex lg:w-[46%] xl:w-[44%] sidebar-glow relative overflow-hidden flex-col justify-between p-10 xl:p-12 text-white">
        <div className="dot-grid absolute inset-0 opacity-60 pointer-events-none" />
        <div className="relative flex items-center gap-3">
          <BrandMark size={42} />
          <BrandWordmark dark />
        </div>

        <div className="relative max-w-md">
          <div className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/[0.06] px-3 py-1.5 text-[11px] font-semibold text-brand-100 mb-6">
            <span className="h-1.5 w-1.5 rounded-full bg-brand-300" />
            Intelligent Manufacturing Operations Assistant
          </div>
          <h1 className="font-display text-[38px] xl:text-[44px] font-extrabold leading-[1.08] tracking-tight">
            Run the factory day<br />
            <span className="bg-gradient-to-r from-brand-300 to-sky-300 bg-clip-text text-transparent">from one command line.</span>
          </h1>
          <p className="mt-4 text-[15px] text-slate-300/85 leading-relaxed">
            Read SAP orders, track operations, update Excel trackers and produce daily reports — with human approval on every change.
          </p>
          <div className="mt-8">
            <BarsVisual />
          </div>
        </div>

        <div className="relative space-y-3">
          {FEATURE_NOTES.map((f) => (
            <div key={f.title} className="flex items-start gap-3">
              <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/[0.07] text-brand-200">
                <f.icon className="w-4 h-4" />
              </div>
              <div>
                <div className="text-[13px] font-semibold text-white">{f.title}</div>
                <div className="text-[12px] text-slate-400 leading-relaxed">{f.text}</div>
              </div>
            </div>
          ))}
          <div className="pt-2 text-[11px] text-slate-500">SAP · Excel · Production Planning · Reports · Audit</div>
        </div>
      </div>

      <div className="flex-1 flex items-center justify-center p-5 sm:p-8 lg:p-10">
        <div className="w-full max-w-[420px]">
          <div className="lg:hidden flex items-center gap-3 mb-8">
            <BrandMark size={38} />
            <BrandWordmark />
          </div>

          <div className="rounded-2xl border border-slate-200/80 bg-white p-6 sm:p-8 shadow-card">
            <div className="mb-6">
              <h2 className="font-display text-2xl font-extrabold tracking-tight text-navy-950">Sign in</h2>
              <p className="mt-1.5 text-sm text-slate-500">Use your planner account to open the operations workspace.</p>
            </div>

            {error ? <AlertBanner tone="red" title="Sign in failed" className="mb-5">{error}</AlertBanner> : null}

            <form onSubmit={submit} className="space-y-4">
              <Field label="Work email">
                <div className="relative">
                  <User className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
                  <input
                    type="email"
                    autoComplete="username"
                    className={`${INPUT_CLASS} pl-10`}
                    placeholder="you@company.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>
              </Field>
              <Field label="Password">
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
                  <input
                    type={showPw ? 'text' : 'password'}
                    autoComplete="current-password"
                    className={`${INPUT_CLASS} pl-10 pr-11`}
                    placeholder="Enter your password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPw((v) => !v)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-slate-400 hover:text-slate-700"
                    aria-label={showPw ? 'Hide password' : 'Show password'}
                  >
                    {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </Field>
              <Button type="submit" size="lg" loading={loading} icon={ArrowRight} className="w-full mt-1">
                Sign in to workspace
              </Button>
            </form>

            {demoEnabled && demoUsers.length ? (
              <div className="mt-7">
                <div className="flex items-center gap-3 mb-3">
                  <div className="h-px flex-1 bg-slate-200" />
                  <span className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-400">Demo accounts</span>
                  <div className="h-px flex-1 bg-slate-200" />
                </div>
                <div className="space-y-2">
                  {demoUsers.map((u) => (
                    <button
                      key={u.email}
                      type="button"
                      onClick={() => { setEmail(u.email); setPassword(u.password); setError('') }}
                      className="w-full text-left rounded-xl border border-slate-200 px-3.5 py-2.5 hover:border-navy-300 hover:bg-slate-50/70 transition-colors group"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-xs font-semibold text-navy-950">{u.role} · {u.email}</div>
                          <div className="text-[11px] text-slate-500 mt-0.5">{u.note}</div>
                        </div>
                        <span className="text-[10px] font-mono text-slate-400 group-hover:text-navy-700 shrink-0">{u.password}</span>
                      </div>
                    </button>
                  ))}
                </div>
                <p className="mt-3 flex items-start gap-1.5 text-[11px] text-slate-400 leading-relaxed">
                  <CheckCircle2 className="w-3.5 h-3.5 mt-px shrink-0 text-brand-500" />
                  Demo mode uses synthetic sample data only. No live SAP system is connected and no real production data is stored.
                </p>
              </div>
            ) : (
              <p className="mt-6 text-[11px] text-slate-400 leading-relaxed">
                Use the administrator account configured on the server. No demo accounts are shown in production.
              </p>
            )}
          </div>

          <p className="mt-5 text-center text-[11px] text-slate-400">
            Session tokens are stored in this browser only. SAP credentials stay on the backend.
          </p>
        </div>
      </div>
    </div>
  )
}
