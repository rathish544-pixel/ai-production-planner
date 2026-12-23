import { useEffect, useState } from 'react'
import { NavLink, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import {
  BarChart3, Bell, CalendarRange, ChevronRight, ClipboardList, Factory, FileSpreadsheet, FileText,
  History, LayoutDashboard, LogOut, Menu, Server, Settings, ShieldCheck, Sparkles, X,
} from 'lucide-react'
import { BrandMark, BrandWordmark } from './components/Brand'
import { Badge, ToastStack } from './components/ui'
import { useApp } from './context/AppContext'
import { cx, fmtDate, timeAgo } from './lib/format'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Chat from './pages/Chat'
import SapOrders from './pages/SapOrders'
import SapConnection from './pages/SapConnection'
import Operations from './pages/Operations'
import ExcelWorkspace from './pages/ExcelWorkspace'
import Planning from './pages/Planning'
import Analytics from './pages/Analytics'
import Reports from './pages/Reports'
import Approvals from './pages/Approvals'
import Audit from './pages/Audit'
import SettingsPage from './pages/Settings'

const NAV_GROUPS = [
  {
    label: 'Workspace',
    items: [
      { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
      { to: '/chat', label: 'AI Production Chat', icon: Sparkles, accent: true },
      { to: '/sap-connection', label: 'SAP Connection', icon: Server },
      { to: '/sap-orders', label: 'SAP Orders', icon: ClipboardList },
      { to: '/operations', label: 'Operation Tracking', icon: Factory },
      { to: '/excel', label: 'Excel Workspace', icon: FileSpreadsheet },
      { to: '/planning', label: 'Production Planning', icon: CalendarRange },
      { to: '/analytics', label: 'Analytics', icon: BarChart3 },
    ],
  },
  {
    label: 'Control',
    items: [
      { to: '/reports', label: 'Daily Reports', icon: FileText },
      { to: '/approvals', label: 'Approval Center', icon: ShieldCheck, badge: 'pending' },
      { to: '/audit', label: 'Audit History', icon: History },
      { to: '/settings', label: 'Settings & Integrations', icon: Settings },
    ],
  },
]

const PAGE_META = {
  '/dashboard': { title: 'Dashboard', sub: 'Production overview' },
  '/chat': { title: 'AI Production Chat', sub: 'One agent, every command' },
  '/sap-connection': { title: 'SAP Connection', sub: 'Mode, adapter and endpoint settings' },
  '/sap-orders': { title: 'SAP Orders', sub: 'Production orders' },
  '/operations': { title: 'Operation Tracking', sub: 'Operation-wise status' },
  '/excel': { title: 'Excel Workspace', sub: 'Read, map and update workbooks' },
  '/planning': { title: 'Production Planning', sub: 'Daily plan and priorities' },
  '/analytics': { title: 'Analytics', sub: 'Trends and performance' },
  '/reports': { title: 'Daily Reports', sub: 'Management-ready reports' },
  '/approvals': { title: 'Approval Center', sub: 'Human approval for every change' },
  '/audit': { title: 'Audit History', sub: 'Traceable change log' },
  '/settings': { title: 'Settings & Integrations', sub: 'SAP, AI and planning rules' },
}

function initials(name = '') {
  const parts = String(name).trim().split(/\s+/).filter(Boolean)
  if (!parts.length) return 'U'
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase()
}

function SidebarContent({ onNavigate }) {
  const { sapStatus, pendingCount, user, logout } = useApp()
  const demo = sapStatus?.mode === 'demo'
  const connected = sapStatus?.connected
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-3 px-5 pt-5 pb-5">
        <BrandMark size={38} />
        <BrandWordmark dark />
      </div>

      <nav className="flex-1 overflow-y-auto sidebar-scroll px-3 pb-4 space-y-6">
        {NAV_GROUPS.map((group) => (
          <div key={group.label}>
            <div className="px-3 mb-2 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400/70">{group.label}</div>
            <div className="space-y-0.5">
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  onClick={onNavigate}
                  className={({ isActive }) => cx(
                    'group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-medium transition-all duration-150',
                    isActive
                      ? 'bg-white/[0.09] text-white shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]'
                      : 'text-slate-300/80 hover:bg-white/[0.05] hover:text-white',
                  )}
                >
                  {({ isActive }) => (
                    <>
                      {isActive ? <span className="absolute left-0 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-r-full bg-brand-400" /> : null}
                      <item.icon className={cx('w-[18px] h-[18px] shrink-0 transition-colors', isActive ? 'text-brand-300' : 'text-slate-400 group-hover:text-slate-200')} />
                      <span className="flex-1 truncate">{item.label}</span>
                      {item.accent ? (
                        <span className="rounded-md bg-gradient-to-r from-brand-400/20 to-sky-400/20 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-brand-200 ring-1 ring-inset ring-brand-300/20">AI</span>
                      ) : null}
                      {item.badge === 'pending' && pendingCount > 0 ? (
                        <span className="min-w-[20px] rounded-full bg-amber-400 px-1.5 py-0.5 text-center text-[10px] font-bold text-navy-950 tabular">{pendingCount}</span>
                      ) : null}
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>

      <div className="px-3 pb-3">
        <NavLink to="/settings" onClick={onNavigate} className="block rounded-xl border border-white/10 bg-white/[0.04] px-3.5 py-3 hover:bg-white/[0.07] transition-colors">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <span className={cx('h-2 w-2 rounded-full shrink-0', connected ? (demo ? 'bg-violet-400' : 'bg-emerald-400') : 'bg-red-400')} />
              <span className="text-[11px] font-bold uppercase tracking-wider text-white/90 truncate">
                {demo ? 'SAP Demo Mode' : connected ? 'SAP Live Mode' : 'SAP Not Connected'}
              </span>
            </div>
            <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
          </div>
          <div className="mt-1.5 text-[11px] text-slate-400 leading-snug">
            {demo ? 'Synthetic sample data. No live SAP writes.' : sapStatus?.message || 'Live integration status'}
          </div>
          <div className="mt-1.5 text-[10.5px] text-slate-500">
            {sapStatus?.last_sync_at ? `Last sync ${timeAgo(sapStatus.last_sync_at)}` : 'Not synchronised yet'}
          </div>
        </NavLink>
      </div>

      <div className="border-t border-white/10 px-4 py-3.5">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-slate-500 to-slate-700 text-xs font-bold text-white ring-2 ring-white/10">
            {initials(user?.full_name || user?.email)}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-[12.5px] font-semibold text-white">{user?.full_name || 'User'}</div>
            <div className="truncate text-[11px] text-slate-400 capitalize">{user?.role || 'member'} · {user?.email}</div>
          </div>
          <button
            type="button"
            onClick={() => logout()}
            title="Sign out"
            aria-label="Sign out"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 hover:bg-white/10 hover:text-white transition-colors"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  )
}

function Layout() {
  const { sapStatus, pendingCount, user } = useApp()
  const location = useLocation()
  const navigate = useNavigate()
  const [mobileOpen, setMobileOpen] = useState(false)
  const meta = PAGE_META[location.pathname] || { title: 'AI Production Planner', sub: '' }
  const demo = sapStatus?.mode === 'demo'
  const connected = sapStatus?.connected

  useEffect(() => { setMobileOpen(false) }, [location.pathname])
  useEffect(() => { window.scrollTo(0, 0) }, [location.pathname])

  return (
    <div className="min-h-screen bg-canvas">
      <aside className="sidebar sidebar-glow fixed inset-y-0 left-0 z-50 hidden w-[260px] lg:block">
        <SidebarContent />
      </aside>

      {mobileOpen ? (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="absolute inset-0 bg-navy-950/60 backdrop-blur-sm" onClick={() => setMobileOpen(false)} />
          <aside className="sidebar sidebar-glow absolute inset-y-0 left-0 w-[270px] max-w-[85vw] shadow-pop flex flex-col">
            <button type="button" onClick={() => setMobileOpen(false)} className="absolute right-3 top-4 z-10 flex h-8 w-8 items-center justify-center rounded-lg text-slate-300 hover:bg-white/10 hover:text-white">
              <X className="w-4 h-4" />
            </button>
            <SidebarContent onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      ) : null}

      <div className="lg:pl-[260px] min-h-screen flex flex-col">
        <header className="topbar no-print sticky top-0 z-30 h-16 border-b border-slate-200/80 bg-white/85 backdrop-blur-md">
          <div className="flex h-full items-center justify-between gap-3 px-4 lg:px-7">
            <div className="flex items-center gap-3 min-w-0">
              <button type="button" onClick={() => setMobileOpen(true)} className="lg:hidden flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50" aria-label="Open navigation">
                <Menu className="w-5 h-5" />
              </button>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h2 className="font-display text-[15px] font-bold text-navy-950 truncate">{meta.title}</h2>
                  <span className="hidden sm:inline text-slate-300">/</span>
                  <span className="hidden sm:inline text-xs text-slate-500 truncate">{meta.sub}</span>
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5 hidden sm:block">
                  {fmtDate(new Date(), { weekday: 'long', day: '2-digit', month: 'long', year: 'numeric' })}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2 sm:gap-3">
              <button
                type="button"
                onClick={() => navigate('/settings')}
                className="hidden md:inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-600 hover:border-slate-300 transition-colors"
                title="Integration status"
              >
                <span className={cx('h-1.5 w-1.5 rounded-full', connected ? (demo ? 'bg-violet-500' : 'bg-emerald-500') : 'bg-red-500')} />
                {demo ? 'Demo data' : connected ? 'Live SAP' : 'SAP not configured'}
              </button>

              <button
                type="button"
                onClick={() => navigate('/approvals')}
                className="relative flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-500 hover:text-navy-900 hover:border-slate-300 transition-colors"
                aria-label="Pending approvals"
                title={`${pendingCount} pending approval${pendingCount === 1 ? '' : 's'}`}
              >
                <Bell className="w-[18px] h-[18px]" />
                {pendingCount > 0 ? (
                  <span className="absolute -right-1 -top-1 min-w-[18px] rounded-full bg-amber-400 px-1 py-px text-center text-[10px] font-bold text-navy-950 ring-2 ring-white tabular">
                    {pendingCount > 99 ? '99+' : pendingCount}
                  </span>
                ) : null}
              </button>

              <div className="hidden sm:flex items-center gap-2.5 pl-2 sm:border-l sm:border-slate-200">
                <div className="flex h-8 w-8 items-center justify-center rounded-full bg-navy-900 text-[11px] font-bold text-white">
                  {initials(user?.full_name || user?.email)}
                </div>
                <div className="hidden xl:block leading-tight">
                  <div className="text-xs font-semibold text-navy-950 max-w-[140px] truncate">{user?.full_name}</div>
                  <div className="text-[10.5px] text-slate-400 capitalize">{user?.role}</div>
                </div>
              </div>
            </div>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-7 max-w-[1700px] w-full mx-auto">
          <Outlet />
        </main>
      </div>
    </div>
  )
}

function ProtectedRoute({ children }) {
  const { token } = useApp()
  if (!token) return <Navigate to="/login" replace />
  return children
}

export default function App() {
  const { toasts, dismissToast } = useApp()
  return (
    <>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route
          path="/"
          element={(
            <ProtectedRoute>
              <Layout />
            </ProtectedRoute>
          )}
        >
          <Route index element={<Navigate to="/dashboard" replace />} />
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="chat" element={<Chat />} />
          <Route path="sap-connection" element={<SapConnection />} />
          <Route path="sap-orders" element={<SapOrders />} />
          <Route path="operations" element={<Operations />} />
          <Route path="excel" element={<ExcelWorkspace />} />
          <Route path="planning" element={<Planning />} />
          <Route path="analytics" element={<Analytics />} />
          <Route path="reports" element={<Reports />} />
          <Route path="approvals" element={<Approvals />} />
          <Route path="audit" element={<Audit />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Routes>
      <ToastStack toasts={toasts} onDismiss={dismissToast} />
    </>
  )
}
