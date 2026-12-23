import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  AlertTriangle, ArrowUpRight, CheckCircle2, ClipboardList, FileSpreadsheet, FileText, Gauge, History,
  Layers, ListChecks, MessageSquare, Mic, MicOff, Paperclip, Plus, Send, ShieldCheck, Sparkles, X,
} from 'lucide-react'
import BlockRenderer from '../components/BlockRenderer'
import { Badge, Button, IconButton, Spinner } from '../components/ui'
import { useApp } from '../context/AppContext'
import { apiFetch } from '../lib/api'
import { cx, timeAgo } from '../lib/format'

const STARTERS = [
  { text: "Fetch today's production orders from SAP.", icon: ClipboardList },
  { text: "Show all pending production orders.", icon: Layers },
  { text: "Update today's production status in my tracker.", icon: FileSpreadsheet },
  { text: 'Find the last operation completed for each order.', icon: ListChecks },
  { text: "Calculate today's production achievement.", icon: Gauge },
  { text: "Generate today's production report.", icon: FileText },
]

const QUICK = [
  "Show today's production plan.",
  "Find duplicate order IDs in my tracker.",
  'Show details of order 10000401.',
  'Identify overdue production orders.',
  "Compare yesterday's and today's production.",
  'Show production KPIs and exceptions.',
  'Find the next pending operation for each order.',
  "Create a new production tracking workbook called Daily Tracker.",
]

function providerLabel(provider) {
  if (!provider) return 'Built-in intent engine'
  if (provider === 'local') return 'Built-in intent engine'
  if (provider === 'openai') return 'OpenAI-compatible LLM'
  if (provider === 'anthropic') return 'Anthropic LLM'
  return provider
}

function HistoryPanel({ conversations, loading, activeId, onSelect, onNew }) {
  return (
    <div className="flex h-full flex-col">
      <div className="p-3.5 border-b border-slate-100">
        <Button icon={Plus} onClick={onNew} className="w-full">New conversation</Button>
      </div>
      <div className="flex-1 overflow-y-auto p-2 space-y-1">
        {loading ? (
          <div className="p-2 space-y-2">{[1, 2, 3].map((i) => <div key={i} className="skeleton h-16 rounded-xl" />)}</div>
        ) : conversations.length === 0 ? (
          <div className="px-3 py-8 text-center">
            <MessageSquare className="w-6 h-6 text-slate-300 mx-auto" />
            <div className="mt-2 text-xs font-medium text-slate-500">No conversations yet</div>
            <div className="mt-1 text-[11px] text-slate-400 leading-relaxed">Your chat history with the agent appears here.</div>
          </div>
        ) : conversations.map((c) => (
          <button
            key={c.id}
            type="button"
            onClick={() => onSelect(c.id)}
            className={cx(
              'w-full text-left rounded-xl border px-3 py-2.5 transition-colors',
              c.id === activeId ? 'border-navy-200 bg-navy-50/70' : 'border-transparent hover:bg-slate-50',
            )}
          >
            <div className="text-xs font-semibold text-navy-950 truncate" title={c.title}>{c.title || 'New conversation'}</div>
            {c.preview ? <div className="mt-1 text-[11px] text-slate-500 line-clamp-2 leading-snug">{c.preview}</div> : null}
            <div className="mt-1.5 flex items-center justify-between gap-2 text-[10px] text-slate-400">
              <span>{timeAgo(c.last_message_at)}</span>
              <span>{c.message_count} message{c.message_count === 1 ? '' : 's'}</span>
            </div>
          </button>
        ))}
      </div>
      <div className="p-3 border-t border-slate-100">
        <div className="flex items-start gap-2 rounded-xl bg-slate-50 border border-slate-200/70 px-3 py-2.5 text-[11px] text-slate-500 leading-relaxed">
          <ShieldCheck className="w-3.5 h-3.5 mt-0.5 shrink-0 text-brand-600" />
          <span>The agent proposes SAP and Excel changes first. Nothing is written until you approve it.</span>
        </div>
      </div>
    </div>
  )
}

export default function Chat() {
  const { token, notify, refreshCore, sapStatus } = useApp()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const qParam = params.get('q')

  const [conversations, setConversations] = useState([])
  const [convLoading, setConvLoading] = useState(true)
  const [activeId, setActiveId] = useState(null)
  const [messages, setMessages] = useState([])
  const [loadingConv, setLoadingConv] = useState(false)
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [attachment, setAttachment] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [listening, setListening] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [dragOver, setDragOver] = useState(false)

  const scrollRef = useRef(null)
  const textareaRef = useRef(null)
  const fileRef = useRef(null)
  const recRef = useRef(null)
  const initialQHandled = useRef(false)

  const speechSupported = typeof window !== 'undefined' && !!(window.SpeechRecognition || window.webkitSpeechRecognition)
  const demo = sapStatus?.mode === 'demo'

  const refreshConversations = async () => {
    try {
      const res = await apiFetch(token, '/api/chat/conversations')
      setConversations(res.items || [])
    } catch { /* list refresh is not critical */ } finally {
      setConvLoading(false)
    }
  }

  useEffect(() => {
    refreshConversations()
    return () => { try { recRef.current?.stop() } catch { /* ignore */ } }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const el = scrollRef.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [messages, sending, loadingConv])

  useEffect(() => {
    if (textareaRef.current) textareaRef.current.focus()
  }, [activeId])

  const loadConversation = async (id) => {
    if (sending) return
    setLoadingConv(true)
    setHistoryOpen(false)
    try {
      const res = await apiFetch(token, `/api/chat/conversations/${id}`)
      setActiveId(res.id)
      setMessages(res.messages || [])
      setAttachment(null)
      setInput('')
      const next = new URLSearchParams(params)
      next.delete('q')
      setParams(next, { replace: true })
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setLoadingConv(false)
    }
  }

  const newChat = () => {
    if (sending) return
    setActiveId(null)
    setMessages([])
    setInput('')
    setAttachment(null)
    setHistoryOpen(false)
    setParams({}, { replace: true })
    setTimeout(() => textareaRef.current?.focus(), 0)
  }

  const handleUpload = async (file) => {
    if (!file || uploading) return
    const lower = file.name.toLowerCase()
    if (!['.xlsx', '.xls', '.csv'].some((ext) => lower.endsWith(ext))) {
      notify('Only XLSX, XLS and CSV files can be attached.', 'error')
      return
    }
    if (file.size > 25 * 1024 * 1024) {
      notify('The file is larger than the 25 MB limit.', 'error')
      return
    }
    setUploading(true)
    try {
      const form = new FormData()
      form.append('file', file)
      const res = await apiFetch(token, '/api/excel/upload', { method: 'POST', formData: form })
      setAttachment({ id: res.id, filename: res.filename, row_count: res.row_count, sheet: res.active_sheet })
      notify(`Attached ${res.filename} (${res.row_count} rows). Type a command or send it as is.`, 'success')
      setTimeout(() => textareaRef.current?.focus(), 0)
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setUploading(false)
    }
  }

  const sendMessage = async (overrideText) => {
    if (sending || uploading) return
    const raw = overrideText !== undefined ? overrideText : input
    const text = String(raw || '').trim()
    const att = attachment
    if (!text && !att) return

    const now = new Date().toISOString()
    setMessages((prev) => [...prev, {
      role: 'user', content: text || `Read the attached workbook ${att.filename}.`,
      attachment: att?.filename || null, created_at: now,
    }])
    setInput('')
    setAttachment(null)
    setSending(true)
    try {
      const res = await apiFetch(token, '/api/chat', {
        method: 'POST',
        body: {
          message: text,
          conversation_id: activeId || undefined,
          attachment_file_id: att?.id || undefined,
        },
      })
      setActiveId(res.conversation_id)
      setMessages((prev) => [...prev, {
        role: 'assistant', content: res.message || '', blocks: res.blocks || [],
        provider: res.provider, created_at: res.created_at || new Date().toISOString(),
        isError: (res.blocks || []).some((b) => b.type === 'note' && b.tone === 'error'),
      }])
      if ((res.blocks || []).some((b) => b.type === 'approval')) refreshCore?.()
      refreshConversations()
    } catch (e) {
      setMessages((prev) => [...prev, {
        role: 'assistant', content: '',
        blocks: [{ type: 'note', tone: 'error', title: 'The command could not be completed', text: `${e.message}\n\nNo change was made. Check the backend connection and try again.` }],
        isError: true, created_at: new Date().toISOString(),
      }])
    } finally {
      setSending(false)
      setTimeout(() => textareaRef.current?.focus(), 0)
    }
  }

  // Auto-send a command passed from another page, for example /chat?q=Show+order+details
  useEffect(() => {
    if (!qParam || initialQHandled.current) return
    initialQHandled.current = true
    const next = new URLSearchParams(params)
    next.delete('q')
    setParams(next, { replace: true })
    sendMessage(qParam)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qParam])

  const toggleVoice = () => {
    if (!speechSupported) {
      notify('Voice input is not supported in this browser. Use Chrome or Edge, or type your command.', 'info')
      return
    }
    if (listening) {
      try { recRef.current?.stop() } catch { /* ignore */ }
      setListening(false)
      return
    }
    try {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition
      const rec = new SR()
      rec.lang = navigator.language || 'en-US'
      rec.interimResults = false
      rec.continuous = false
      rec.onresult = (ev) => {
        const transcript = Array.from(ev.results || []).map((r) => r[0]?.transcript || '').join(' ').trim()
        if (transcript) {
          setInput((prev) => (prev ? `${prev.trim()} ${transcript}` : transcript))
          setTimeout(() => textareaRef.current?.focus(), 0)
        }
      }
      rec.onerror = (ev) => {
        setListening(false)
        if (!['no-speech', 'aborted'].includes(ev.error)) notify(`Voice input stopped: ${ev.error}. Check microphone permission.`, 'warning')
      }
      rec.onend = () => setListening(false)
      recRef.current = rec
      rec.start()
      setListening(true)
    } catch {
      setListening(false)
      notify('Could not start voice input in this browser.', 'warning')
    }
  }

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      sendMessage()
    }
  }

  const handleDrop = (e) => {
    e.preventDefault()
    setDragOver(false)
    const file = e.dataTransfer?.files?.[0]
    if (file) handleUpload(file)
  }

  const quickSuggestions = useMemo(() => QUICK.filter((q) => q !== 'Show details of order 10000401.' || true), [])
  const lastProvider = [...messages].reverse().find((m) => m.role === 'assistant' && m.provider)?.provider

  return (
    <div
      className="relative flex overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-card h-[calc(100vh-6.5rem)] lg:h-[calc(100vh-8.1rem)] min-h-[560px]"
      onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDragOver(false) }}
      onDrop={handleDrop}
    >
      {dragOver ? (
        <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center rounded-2xl border-2 border-dashed border-brand-500 bg-brand-50/80 backdrop-blur-sm">
          <div className="text-center">
            <FileSpreadsheet className="w-8 h-8 text-brand-600 mx-auto" />
            <div className="mt-2 text-sm font-bold text-navy-950">Drop the workbook to attach it</div>
            <div className="text-xs text-slate-500 mt-1">XLSX, XLSM, XLS or CSV · up to 25 MB</div>
          </div>
        </div>
      ) : null}

      {/* Desktop history */}
      <aside className="hidden lg:flex w-[262px] shrink-0 flex-col border-r border-slate-100 bg-slate-50/40">
        <HistoryPanel conversations={conversations} loading={convLoading} activeId={activeId} onSelect={loadConversation} onNew={newChat} />
      </aside>

      {/* Mobile history drawer */}
      {historyOpen ? (
        <div className="lg:hidden fixed inset-0 z-40">
          <div className="absolute inset-0 bg-navy-950/50 backdrop-blur-sm" onClick={() => setHistoryOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-[290px] max-w-[86vw] bg-white shadow-pop flex flex-col">
            <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100">
              <span className="font-display text-sm font-bold text-navy-950">Conversations</span>
              <IconButton icon={X} label="Close history" onClick={() => setHistoryOpen(false)} />
            </div>
            <div className="flex-1 min-h-0">
              <HistoryPanel conversations={conversations} loading={convLoading} activeId={activeId} onSelect={loadConversation} onNew={newChat} />
            </div>
          </div>
        </div>
      ) : null}

      {/* Chat area */}
      <div className="flex flex-1 flex-col min-w-0">
        <div className="flex items-center justify-between gap-3 px-4 sm:px-5 py-3 border-b border-slate-100 bg-white">
          <div className="flex items-center gap-3 min-w-0">
            <button type="button" onClick={() => setHistoryOpen(true)} className="lg:hidden flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-50" aria-label="Open conversation history">
              <History className="w-4 h-4" />
            </button>
            <div className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-navy-900 to-navy-700 text-brand-200">
              <Sparkles className="w-[18px] h-[18px]" />
              <span className="absolute -right-0.5 -bottom-0.5 h-2.5 w-2.5 rounded-full bg-emerald-400 ring-2 ring-white" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="font-display text-[15px] font-bold text-navy-950 leading-none">Production Agent</h1>
                {demo ? <Badge tone="violet">Demo data</Badge> : null}
              </div>
              <div className="mt-1 text-[11px] text-slate-400 truncate">
                {sending ? 'Working on your request…' : `${providerLabel(lastProvider)} · SAP, Excel, planning & reports`}
              </div>
            </div>
          </div>
          <Button size="sm" variant="secondary" icon={Plus} onClick={newChat} disabled={sending}>New chat</Button>
        </div>

        <div ref={scrollRef} className="chat-scroll flex-1 overflow-y-auto px-4 sm:px-6 py-5 bg-[#F8FAFC]">
          {loadingConv ? (
            <div className="flex flex-col items-center justify-center h-full text-slate-400">
              <Spinner className="w-6 h-6 text-navy-600" />
              <div className="mt-3 text-sm">Loading conversation…</div>
            </div>
          ) : messages.length === 0 ? (
            <div className="max-w-3xl mx-auto py-2 sm:py-5 animate-fade-up">
              <div className="text-center">
                <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-navy-900 text-brand-300 shadow-lg shadow-navy-900/20">
                  <Sparkles className="w-6 h-6" />
                </div>
                <h2 className="mt-4 font-display text-2xl font-extrabold tracking-tight text-navy-950">What should we plan today?</h2>
                <p className="mt-2 text-sm text-slate-500 max-w-xl mx-auto leading-relaxed">
                  Ask in plain language. One agent reads orders, tracks operations, works with Excel trackers, builds plans and reports — and asks for your approval before any company data changes.
                </p>
              </div>
              <div className="mt-6 grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {STARTERS.map((s) => (
                  <button
                    key={s.text}
                    type="button"
                    onClick={() => sendMessage(s.text)}
                    className="group flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-left shadow-sm hover:border-navy-300 hover:shadow-card transition-all"
                  >
                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700 group-hover:bg-navy-900 group-hover:text-brand-200 transition-colors">
                      <s.icon className="w-4 h-4" />
                    </span>
                    <span className="flex-1 text-[12.5px] font-medium text-slate-700 leading-snug">{s.text}</span>
                    <ArrowUpRight className="w-3.5 h-3.5 text-slate-300 group-hover:text-navy-700 shrink-0" />
                  </button>
                ))}
              </div>
              <div className="mt-5 flex flex-wrap items-center justify-center gap-x-4 gap-y-1.5 text-[11px] text-slate-400">
                <span className="inline-flex items-center gap-1.5"><Paperclip className="w-3 h-3" /> Attach an Excel or CSV file to read or update it</span>
                {speechSupported ? <span className="inline-flex items-center gap-1.5"><Mic className="w-3 h-3" /> Voice input is available in this browser</span> : null}
                <span className="inline-flex items-center gap-1.5"><ShieldCheck className="w-3 h-3" /> Every write needs approval</span>
              </div>
            </div>
          ) : (
            <div className="max-w-5xl mx-auto space-y-5">
              {messages.map((m, i) => {
                if (m.role === 'user') {
                  return (
                    <div key={m.id || i} className="flex flex-col items-end animate-fade-up">
                      <div className="max-w-[88%] sm:max-w-[78%] rounded-2xl rounded-br-md bg-navy-900 text-white px-4 py-2.5 shadow-sm">
                        {m.attachment ? (
                          <div className="mb-1.5 inline-flex max-w-full items-center gap-1.5 rounded-lg bg-white/10 px-2 py-1 text-[11px] text-brand-100">
                            <FileSpreadsheet className="w-3.5 h-3.5 shrink-0" /> <span className="truncate">{m.attachment}</span>
                          </div>
                        ) : null}
                        <div className="text-[13.5px] leading-relaxed whitespace-pre-line break-words">{m.content}</div>
                      </div>
                      {m.created_at ? <div className="mt-1 mr-1 text-[10px] text-slate-400">{timeAgo(m.created_at)}</div> : null}
                    </div>
                  )
                }
                const blocks = m.blocks || []
                return (
                  <div key={m.id || i} className="flex items-start gap-3 animate-fade-up">
                    <div className={cx(
                      'mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl shadow-sm',
                      m.isError ? 'bg-red-100 text-red-600' : 'bg-gradient-to-br from-navy-900 to-navy-700 text-brand-200',
                    )}>
                      {m.isError ? <AlertTriangle className="w-4 h-4" /> : <Sparkles className="w-[15px] h-[15px]" />}
                    </div>
                    <div className="min-w-0 flex-1 max-w-[94%]">
                      {m.content ? (
                        <div className="text-[13.5px] text-slate-700 leading-relaxed whitespace-pre-line break-words mb-2.5">{m.content}</div>
                      ) : null}
                      {blocks.length > 0 ? (
                        <div className="space-y-3">
                          {blocks.map((b, bi) => <BlockRenderer key={bi} block={b} onApprovalChanged={() => refreshCore?.()} />)}
                        </div>
                      ) : null}
                      {!m.content && blocks.length === 0 ? (
                        <div className="text-[13px] text-slate-400">The agent returned an empty response.</div>
                      ) : null}
                      <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[10.5px] text-slate-400">
                        <span>{providerLabel(m.provider)}</span>
                        <span>·</span>
                        <span>{timeAgo(m.created_at)}</span>
                        {!m.isError && blocks.some((b) => b.type === 'approval') ? (
                          <>
                            <span>·</span>
                            <button type="button" onClick={() => navigate('/approvals')} className="inline-flex items-center gap-1 font-semibold text-amber-700 hover:underline">
                              <ShieldCheck className="w-3 h-3" /> Review approvals
                            </button>
                          </>
                        ) : null}
                      </div>
                    </div>
                  </div>
                )
              })}

              {sending ? (
                <div className="flex items-start gap-3">
                  <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-navy-900 to-navy-700 text-brand-200 shadow-sm">
                    <Sparkles className="w-[15px] h-[15px]" />
                  </div>
                  <div className="rounded-2xl rounded-tl-md border border-slate-200 bg-white px-4 py-3 shadow-sm">
                    <div className="flex items-center gap-2">
                      <span className="flex items-end gap-1">
                        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-navy-700" style={{ animationDelay: '0ms' }} />
                        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-navy-700" style={{ animationDelay: '160ms' }} />
                        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-navy-700" style={{ animationDelay: '320ms' }} />
                      </span>
                      <span className="text-xs font-medium text-slate-600">Working on your request…</span>
                    </div>
                    <div className="mt-1 text-[11px] text-slate-400">Reading data, running tools and preparing the result.</div>
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </div>

        {/* Composer */}
        <div className="border-t border-slate-100 bg-white px-3 sm:px-6 pt-2.5 pb-3">
          {messages.length > 0 && !sending ? (
            <div className="max-w-5xl mx-auto flex gap-2 overflow-x-auto pb-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
              {quickSuggestions.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => sendMessage(q)}
                  disabled={uploading}
                  className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-[11.5px] font-medium text-slate-600 hover:border-navy-300 hover:bg-white hover:text-navy-950 transition-colors disabled:opacity-50"
                >
                  {q}
                </button>
              ))}
            </div>
          ) : null}

          <div className={cx('max-w-5xl mx-auto rounded-2xl border bg-white shadow-sm transition-all', dragOver ? 'border-brand-500 ring-2 ring-brand-500/15' : 'border-slate-300 focus-within:border-navy-500 focus-within:ring-2 focus-within:ring-navy-500/10')}>
            {attachment ? (
              <div className="flex items-center justify-between gap-3 mx-3 mt-3 rounded-xl border border-emerald-200 bg-emerald-50/70 px-3 py-2">
                <div className="flex items-center gap-2 min-w-0">
                  <FileSpreadsheet className="w-4 h-4 text-emerald-600 shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-navy-950 truncate">{attachment.filename}</div>
                    <div className="text-[10.5px] text-emerald-700">Attached · {attachment.row_count} rows · sheet "{attachment.sheet}"</div>
                  </div>
                </div>
                <button type="button" onClick={() => setAttachment(null)} className="p-1 text-slate-400 hover:text-slate-700 shrink-0" aria-label="Remove attachment" disabled={sending}>
                  <X className="w-4 h-4" />
                </button>
              </div>
            ) : null}
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKeyDown}
              disabled={sending || loadingConv}
              placeholder={attachment ? 'Describe what to do with the workbook, or press Send to read it…' : 'Ask the production agent… e.g. "Show all pending production orders."'}
              className="block w-full resize-none bg-transparent px-4 pt-3.5 pb-1.5 text-sm text-slate-900 placeholder:text-slate-400 outline-none border-0 max-h-40 disabled:opacity-60"
              aria-label="Message the production agent"
            />
            <div className="flex items-center justify-between gap-2 px-2.5 pb-2.5">
              <div className="flex items-center gap-1">
                <input
                  ref={fileRef}
                  type="file"
                  accept=".xlsx,.xls,.csv"
                  className="hidden"
                  onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) handleUpload(f) }}
                />
                <IconButton icon={Paperclip} label="Attach an Excel or CSV workbook" onClick={() => fileRef.current?.click()} loading={uploading} disabled={sending || uploading} />
                <IconButton
                  icon={listening ? MicOff : Mic}
                  label={speechSupported ? (listening ? 'Stop voice input' : 'Start voice input') : 'Voice input is not supported in this browser'}
                  onClick={toggleVoice}
                  disabled={sending || uploading}
                  className={cx(listening && '!bg-red-50 !text-red-600 !border-red-200 animate-pulse')}
                />
                <span className="ml-1.5 hidden md:inline text-[10.5px] text-slate-400">
                  {listening ? 'Listening… speak your command' : uploading ? 'Uploading workbook…' : speechSupported ? 'Voice ready' : 'Type your command'}
                </span>
              </div>
              <div className="flex items-center gap-2.5">
                <span className="hidden sm:inline text-[10.5px] text-slate-400">Enter to send · Shift+Enter for a new line</span>
                <Button
                  variant="primary"
                  size="md"
                  icon={Send}
                  loading={sending}
                  onClick={() => sendMessage()}
                  disabled={(!input.trim() && !attachment) || uploading || sending || loadingConv}
                  className="!rounded-xl"
                >
                  Send
                </Button>
              </div>
            </div>
          </div>
          <div className="max-w-5xl mx-auto mt-2 flex items-center justify-center gap-1.5 text-[10.5px] text-slate-400 text-center">
            <ShieldCheck className="w-3 h-3 shrink-0" />
            SAP and Excel changes are proposed first and run only after your approval. The agent never fakes a successful write.
          </div>
        </div>
      </div>
    </div>
  )
}
