export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

function messageFromDetail(data, fallback) {
  if (!data) return fallback
  const d = data.detail ?? data.message ?? data
  if (typeof d === 'string') return d
  if (d && typeof d === 'object') {
    if (d.message) return d.message
    if (Array.isArray(d)) return d.map((x) => x.msg || JSON.stringify(x)).join('; ')
  }
  return fallback
}

export async function apiFetch(token, path, { method = 'GET', body, formData, signal } = {}) {
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined && !formData) headers['Content-Type'] = 'application/json'
  let res
  try {
    res = await fetch(path, {
      method,
      headers,
      body: formData || (body !== undefined ? JSON.stringify(body) : undefined),
      signal,
    })
  } catch (e) {
    if (e.name === 'AbortError') throw e
    throw new ApiError('Cannot reach the server. Check that the backend is running.', 0, null)
  }
  let data = null
  const text = await res.text()
  if (text) {
    try { data = JSON.parse(text) } catch { data = { message: text } }
  }
  if (!res.ok) {
    if (res.status === 401 && !path.includes('/api/auth/login')) {
      window.dispatchEvent(new CustomEvent('planner:unauthorized'))
    }
    const msg = messageFromDetail(data, `Request failed (HTTP ${res.status}).`)
    throw new ApiError(msg, res.status, data?.detail)
  }
  return data
}

function filenameFromDisposition(header, fallback) {
  if (!header) return fallback
  const star = /filename\*=UTF-8''([^;]+)/i.exec(header)
  if (star) {
    try { return decodeURIComponent(star[1]) } catch { /* ignore */ }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header)
  return plain ? plain[1] : fallback
}

export async function downloadWithAuth(token, path, fallbackName = 'download') {
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`
  let res
  try {
    res = await fetch(path, { headers })
  } catch {
    throw new ApiError('Cannot reach the server for the download.', 0, null)
  }
  if (!res.ok) {
    if (res.status === 401) window.dispatchEvent(new CustomEvent('planner:unauthorized'))
    let data = null
    try { data = await res.json() } catch { /* ignore */ }
    throw new ApiError(messageFromDetail(data, `Download failed (HTTP ${res.status}).`), res.status, data?.detail)
  }
  const blob = await res.blob()
  const name = filenameFromDisposition(res.headers.get('Content-Disposition'), fallbackName)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 4000)
  return name
}
