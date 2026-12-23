import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { apiFetch } from '../lib/api'

const AppContext = createContext(null)
const TOKEN_KEY = 'planner_token'
const USER_KEY = 'planner_user'

export function AppProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY) || '')
  const [user, setUser] = useState(() => {
    try { return JSON.parse(localStorage.getItem(USER_KEY) || 'null') } catch { return null }
  })
  const [sapStatus, setSapStatus] = useState(null)
  const [pendingApprovals, setPendingApprovals] = useState([])
  const [toasts, setToasts] = useState([])
  const toastSeq = useRef(0)

  const dismissToast = useCallback((id) => {
    setToasts((list) => list.filter((t) => t.id !== id))
  }, [])

  const notify = useCallback((message, tone = 'success') => {
    const id = ++toastSeq.current
    setToasts((list) => [...list.slice(-3), { id, message: String(message || ''), tone }])
    setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 5200)
  }, [])

  const logout = useCallback((message = '') => {
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(USER_KEY)
    setToken('')
    setUser(null)
    setSapStatus(null)
    setPendingApprovals([])
    if (message) notify(message, 'warning')
  }, [notify])

  const login = useCallback(async (email, password) => {
    const data = await apiFetch(null, '/api/auth/login', { method: 'POST', body: { email, password } })
    localStorage.setItem(TOKEN_KEY, data.access_token)
    localStorage.setItem(USER_KEY, JSON.stringify(data.user))
    setToken(data.access_token)
    setUser(data.user)
    return data.user
  }, [])

  const refreshCore = useCallback(async () => {
    if (!token) return
    try {
      const [sap, appr] = await Promise.all([
        apiFetch(token, '/api/sap/status'),
        apiFetch(token, '/api/approvals?status=pending'),
      ])
      setSapStatus(sap)
      setPendingApprovals(appr.items || [])
    } catch (e) {
      if (e.status !== 401) console.warn('Core refresh failed:', e.message)
    }
  }, [token])

  useEffect(() => {
    if (!token) return undefined
    refreshCore()
    const timer = setInterval(refreshCore, 45000)
    return () => clearInterval(timer)
  }, [token, refreshCore])

  useEffect(() => {
    const onUnauthorized = () => logout('Your session expired. Sign in again.')
    window.addEventListener('planner:unauthorized', onUnauthorized)
    return () => window.removeEventListener('planner:unauthorized', onUnauthorized)
  }, [logout])

  const value = {
    token, user, login, logout, sapStatus, setSapStatus, pendingApprovals, pendingCount: pendingApprovals.length,
    refreshCore, notify, toasts, dismissToast,
  }
  return <AppContext.Provider value={value}>{children}</AppContext.Provider>
}

export function useApp() {
  const ctx = useContext(AppContext)
  if (!ctx) throw new Error('useApp must be used inside AppProvider')
  return ctx
}
