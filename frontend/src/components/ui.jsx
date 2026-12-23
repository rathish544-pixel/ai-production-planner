import { useEffect } from 'react'
import { createPortal } from 'react-dom'
import {
  AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle,
} from 'lucide-react'
import { cx, fmtNum, statusTone } from '../lib/format'

export function Spinner({ className = 'w-4 h-4' }) {
  return <Loader2 className={cx('animate-spin', className)} />
}

const BTN_VARIANTS = {
  primary: 'bg-navy-900 text-white hover:bg-navy-800 active:bg-navy-950 shadow-sm disabled:bg-slate-300',
  secondary: 'bg-white text-slate-700 border border-slate-300 hover:bg-slate-50 hover:border-slate-400 shadow-sm disabled:text-slate-400',
  ghost: 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 disabled:text-slate-300',
  success: 'bg-brand-600 text-white hover:bg-brand-700 shadow-sm disabled:bg-slate-300',
  danger: 'bg-red-600 text-white hover:bg-red-700 shadow-sm disabled:bg-slate-300',
  'danger-outline': 'bg-white text-red-600 border border-red-200 hover:bg-red-50 hover:border-red-300',
  amber: 'bg-amber-400 text-navy-950 hover:bg-amber-300 font-semibold shadow-sm',
  'navy-soft': 'bg-navy-100 text-navy-900 hover:bg-navy-100/70',
}
const BTN_SIZES = {
  xs: 'h-7 px-2.5 text-xs gap-1.5 rounded-lg',
  sm: 'h-8 px-3 text-xs gap-1.5 rounded-lg',
  md: 'h-10 px-4 text-sm gap-2 rounded-xl',
  lg: 'h-11 px-5 text-sm gap-2 rounded-xl',
}

export function Button({ variant = 'primary', size = 'md', loading = false, icon: Icon, children, className, disabled, ...rest }) {
  return (
    <button
      type="button"
      className={cx(
        'inline-flex items-center justify-center font-medium transition-all duration-150 outline-none focus-visible:ring-2 focus-visible:ring-navy-500/40 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-70 whitespace-nowrap',
        BTN_VARIANTS[variant] || BTN_VARIANTS.primary,
        BTN_SIZES[size] || BTN_SIZES.md,
        className,
      )}
      disabled={disabled || loading}
      {...rest}
    >
      {loading ? <Spinner className={size === 'sm' || size === 'xs' ? 'w-3.5 h-3.5' : 'w-4 h-4'} /> : Icon ? <Icon className={size === 'sm' || size === 'xs' ? 'w-3.5 h-3.5' : 'w-4 h-4'} /> : null}
      {children}
    </button>
  )
}

export function IconButton({ icon: Icon, label, onClick, className, variant = 'ghost', disabled, loading }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled || loading}
      className={cx(
        'inline-flex h-9 w-9 items-center justify-center rounded-xl transition-colors disabled:opacity-50 disabled:cursor-not-allowed',
        variant === 'ghost' ? 'text-slate-500 hover:bg-slate-100 hover:text-slate-800' : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-50',
        className,
      )}
    >
      {loading ? <Spinner /> : <Icon className="w-[18px] h-[18px]" />}
    </button>
  )
}

export function Card({ children, className, as: As = 'div', ...rest }) {
  return (
    <As className={cx('rounded-2xl bg-white border border-slate-200/80 shadow-card', className)} {...rest}>
      {children}
    </As>
  )
}

export function PageHeader({ eyebrow, title, subtitle, actions, children }) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between mb-6">
      <div className="min-w-0">
        {eyebrow ? <div className="text-[11px] font-bold uppercase tracking-[0.14em] text-brand-600 mb-1.5">{eyebrow}</div> : null}
        <h1 className="font-display text-[26px] lg:text-[30px] leading-tight font-extrabold tracking-tight text-navy-950">{title}</h1>
        {subtitle ? <p className="mt-1.5 text-sm text-slate-500 max-w-3xl leading-relaxed">{subtitle}</p> : null}
        {children}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2 shrink-0">{actions}</div> : null}
    </div>
  )
}

export function SectionCard({ title, subtitle, action, children, className, bodyClassName, icon: Icon }) {
  return (
    <Card className={cx('flex flex-col overflow-hidden', className)}>
      {(title || action) && (
        <div className="flex items-start justify-between gap-3 px-5 pt-5 pb-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              {Icon ? <Icon className="w-4 h-4 text-brand-600 shrink-0" /> : null}
              <h3 className="font-display text-[15px] font-bold text-navy-950 tracking-tight">{title}</h3>
            </div>
            {subtitle ? <p className="text-xs text-slate-500 mt-1 leading-relaxed">{subtitle}</p> : null}
          </div>
          {action ? <div className="shrink-0 flex items-center gap-2">{action}</div> : null}
        </div>
      )}
      <div className={cx('flex-1 min-h-0', title ? cx('px-5 pb-5', bodyClassName) : cx('p-5', bodyClassName))}>{children}</div>
    </Card>
  )
}

const BADGE_TONES = {
  green: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  red: 'bg-red-50 text-red-700 ring-red-600/20',
  amber: 'bg-amber-50 text-amber-800 ring-amber-600/25',
  blue: 'bg-sky-50 text-sky-700 ring-sky-600/20',
  violet: 'bg-violet-50 text-violet-700 ring-violet-600/20',
  slate: 'bg-slate-100 text-slate-600 ring-slate-500/20',
  navy: 'bg-navy-100 text-navy-900 ring-navy-600/20',
}
const DOT_TONES = {
  green: 'bg-emerald-500', red: 'bg-red-500', amber: 'bg-amber-500', blue: 'bg-sky-500',
  violet: 'bg-violet-500', slate: 'bg-slate-400', navy: 'bg-navy-700',
}

export function Badge({ tone = 'slate', children, dot = false, pulse = false, className }) {
  return (
    <span className={cx('inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset whitespace-nowrap', BADGE_TONES[tone] || BADGE_TONES.slate, className)}>
      {dot ? <span className={cx('h-1.5 w-1.5 rounded-full', DOT_TONES[tone] || DOT_TONES.slate, pulse && 'animate-pulse')} /> : null}
      {children}
    </span>
  )
}

export function StatusBadge({ status, tone, dot = true, className }) {
  const t = tone || statusTone(status)
  return <Badge tone={t} dot={dot} className={className}>{status}</Badge>
}

const KPI_TONES = {
  navy: { tile: 'bg-navy-900 text-white', bar: 'bg-navy-800', value: 'text-navy-950', sub: 'text-slate-500' },
  teal: { tile: 'bg-brand-50 text-brand-700', bar: 'bg-brand-500', value: 'text-navy-950', sub: 'text-slate-500' },
  green: { tile: 'bg-emerald-50 text-emerald-600', bar: 'bg-emerald-500', value: 'text-navy-950', sub: 'text-slate-500' },
  amber: { tile: 'bg-amber-50 text-amber-600', bar: 'bg-amber-500', value: 'text-navy-950', sub: 'text-slate-500' },
  red: { tile: 'bg-red-50 text-red-600', bar: 'bg-red-500', value: 'text-navy-950', sub: 'text-slate-500' },
  blue: { tile: 'bg-sky-50 text-sky-600', bar: 'bg-sky-500', value: 'text-navy-950', sub: 'text-slate-500' },
}

export function KpiCard({ label, value, sub, icon: Icon, tone = 'navy', progress, compact = false }) {
  const t = KPI_TONES[tone] || KPI_TONES.navy
  return (
    <div className="relative overflow-hidden rounded-2xl bg-white border border-slate-200/80 shadow-card p-4 lg:p-5">
      <div className={cx('absolute left-0 top-0 h-full w-[3px]', t.bar, 'opacity-80')} />
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[11px] font-semibold uppercase tracking-[0.09em] text-slate-500">{label}</div>
          <div className={cx('mt-1.5 font-display font-extrabold tracking-tight tabular leading-none', compact ? 'text-xl' : 'text-[26px] lg:text-[28px]', t.value)}>{value}</div>
          {sub ? <div className={cx('mt-2 text-xs leading-snug', t.sub)}>{sub}</div> : null}
        </div>
        {Icon ? (
          <div className={cx('shrink-0 h-9 w-9 rounded-xl flex items-center justify-center', t.tile)}>
            <Icon className="w-[18px] h-[18px]" />
          </div>
        ) : null}
      </div>
      {typeof progress === 'number' ? (
        <div className="mt-3 h-1.5 w-full rounded-full bg-slate-100 overflow-hidden">
          <div className={cx('h-full rounded-full transition-all duration-700', t.bar)} style={{ width: `${Math.max(0, Math.min(100, progress))}%` }} />
        </div>
      ) : null}
    </div>
  )
}

export function ProgressBar({ value, tone = 'bg-brand-500', className, trackClassName }) {
  const pct = Math.max(0, Math.min(100, Number(value) || 0))
  return (
    <div className={cx('h-1.5 w-full rounded-full bg-slate-100 overflow-hidden', trackClassName, className)}>
      <div className={cx('h-full rounded-full transition-all duration-500', tone)} style={{ width: `${pct}%` }} />
    </div>
  )
}

export function EmptyState({ icon: Icon, title, text, action, className }) {
  return (
    <div className={cx('flex flex-col items-center justify-center text-center py-12 px-4', className)}>
      {Icon ? (
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
          <Icon className="w-6 h-6" />
        </div>
      ) : null}
      <h3 className="font-display text-base font-bold text-navy-950">{title}</h3>
      {text ? <p className="mt-1.5 text-sm text-slate-500 max-w-md leading-relaxed">{text}</p> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  )
}

export function AlertBanner({ tone = 'amber', title, children, icon: Icon, action, className }) {
  const tones = {
    amber: { box: 'bg-amber-50/80 border-amber-200 text-amber-900', icon: 'text-amber-600', t: 'text-amber-950' },
    red: { box: 'bg-red-50/80 border-red-200 text-red-900', icon: 'text-red-600', t: 'text-red-950' },
    blue: { box: 'bg-sky-50/80 border-sky-200 text-sky-900', icon: 'text-sky-600', t: 'text-sky-950' },
    violet: { box: 'bg-violet-50/80 border-violet-200 text-violet-900', icon: 'text-violet-600', t: 'text-violet-950' },
    green: { box: 'bg-emerald-50/80 border-emerald-200 text-emerald-900', icon: 'text-emerald-600', t: 'text-emerald-950' },
    slate: { box: 'bg-slate-50 border-slate-200 text-slate-700', icon: 'text-slate-500', t: 'text-slate-900' },
  }
  const s = tones[tone] || tones.amber
  const FallbackIcon = tone === 'red' ? XCircle : tone === 'blue' ? Info : tone === 'green' ? CheckCircle2 : AlertTriangle
  const I = Icon || FallbackIcon
  return (
    <div className={cx('flex items-start gap-3 rounded-xl border px-4 py-3 text-sm', s.box, className)}>
      <I className={cx('w-4 h-4 mt-0.5 shrink-0', s.icon)} />
      <div className="min-w-0 flex-1 leading-relaxed">
        {title ? <div className={cx('font-semibold', s.t)}>{title}</div> : null}
        {children ? <div className={cx(title && 'mt-0.5', 'text-[13px] opacity-90')}>{children}</div> : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  )
}

export function DataTable({ columns, rows, rowKey = 'id', onRowClick, empty, loading, compact = false, rowClass, className, maxHeight }) {
  if (loading) {
    return (
      <div className="space-y-2 py-2">
        {Array.from({ length: 5 }).map((_, i) => <div key={i} className="skeleton h-9 w-full rounded-lg" />)}
      </div>
    )
  }
  if (!rows || rows.length === 0) {
    return empty || <EmptyState title="No records" text="There is nothing to show for this selection." />
  }
  const keyFor = (row, i) => (typeof rowKey === 'function' ? rowKey(row, i) : row[rowKey] ?? i)
  return (
    <div className={cx('overflow-auto rounded-xl border border-slate-200/80', className)} style={maxHeight ? { maxHeight } : undefined}>
      <table className="w-full border-collapse text-left">
        <thead className="sticky top-0 z-10">
          <tr className="bg-slate-50/95 backdrop-blur">
            {columns.map((c) => (
              <th
                key={c.key}
                className={cx(
                  'border-b border-slate-200 px-3.5 py-2.5 text-[10.5px] font-bold uppercase tracking-[0.08em] text-slate-500 whitespace-nowrap',
                  c.align === 'right' && 'text-right', c.align === 'center' && 'text-center', c.headerClassName,
                )}
                style={c.width ? { width: c.width } : undefined}
              >
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 bg-white">
          {rows.map((row, i) => (
            <tr
              key={keyFor(row, i)}
              onClick={onRowClick ? () => onRowClick(row, i) : undefined}
              className={cx(
                'transition-colors',
                onRowClick && 'cursor-pointer hover:bg-slate-50/80',
                compact ? 'text-xs' : 'text-[13px]',
                typeof rowClass === 'function' ? rowClass(row) : rowClass,
              )}
            >
              {columns.map((c) => (
                <td
                  key={c.key}
                  className={cx(
                    'px-3.5 align-middle text-slate-700',
                    compact ? 'py-2' : 'py-2.5',
                    c.align === 'right' && 'text-right tabular',
                    c.align === 'center' && 'text-center',
                    c.className,
                  )}
                >
                  {c.render ? c.render(row) : (row[c.key] === null || row[c.key] === undefined || row[c.key] === '' ? <span className="text-slate-300">—</span> : row[c.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Modal({ open, onClose, title, subtitle, children, footer, size = 'md' }) {
  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => { if (e.key === 'Escape') onClose?.() }
    document.addEventListener('keydown', onKey)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = prev
    }
  }, [open, onClose])
  if (!open) return null
  const sizes = { sm: 'max-w-md', md: 'max-w-xl', lg: 'max-w-3xl', xl: 'max-w-5xl' }
  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-end sm:items-center justify-center p-0 sm:p-6">
      <div className="absolute inset-0 bg-navy-950/50 backdrop-blur-[2px]" onClick={onClose} />
      <div className={cx('relative w-full bg-white shadow-pop sm:rounded-2xl rounded-t-2xl max-h-[92vh] flex flex-col animate-fade-up border border-slate-200', sizes[size] || sizes.md)}>
        <div className="flex items-start justify-between gap-4 px-5 sm:px-6 py-4 border-b border-slate-100">
          <div className="min-w-0">
            <h2 className="font-display text-lg font-bold text-navy-950 tracking-tight">{title}</h2>
            {subtitle ? <p className="text-xs text-slate-500 mt-1">{subtitle}</p> : null}
          </div>
          <IconButton icon={X} label="Close" onClick={onClose} className="-mr-1.5 -mt-1" />
        </div>
        <div className="px-5 sm:px-6 py-5 overflow-y-auto flex-1">{children}</div>
        {footer ? <div className="px-5 sm:px-6 py-4 border-t border-slate-100 bg-slate-50/60 rounded-b-2xl flex flex-wrap items-center justify-end gap-2">{footer}</div> : null}
      </div>
    </div>,
    document.body,
  )
}

export function Field({ label, hint, children, className }) {
  return (
    <label className={cx('block', className)}>
      <span className="block text-xs font-semibold text-slate-600 mb-1.5">{label}</span>
      {children}
      {hint ? <span className="block text-[11px] text-slate-400 mt-1">{hint}</span> : null}
    </label>
  )
}

export const INPUT_CLASS = 'w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 outline-none transition focus:border-navy-500 focus:ring-2 focus:ring-navy-500/15 disabled:bg-slate-50 disabled:text-slate-400'

export function SegmentedTabs({ options, value, onChange, className }) {
  return (
    <div className={cx('inline-flex flex-wrap items-center gap-1 rounded-xl bg-slate-100 p-1', className)}>
      {options.map((opt) => (
        <button
          key={opt.value}
          type="button"
          onClick={() => onChange(opt.value)}
          className={cx(
            'inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all whitespace-nowrap',
            value === opt.value ? 'bg-white text-navy-950 shadow-sm' : 'text-slate-500 hover:text-slate-800',
          )}
        >
          {opt.label}
          {opt.count !== undefined ? (
            <span className={cx('rounded-full px-1.5 py-px text-[10px] font-bold tabular', value === opt.value ? 'bg-navy-900 text-white' : 'bg-slate-200 text-slate-600')}>
              {opt.count}
            </span>
          ) : null}
        </button>
      ))}
    </div>
  )
}

export function PageLoader({ label = 'Loading…' }) {
  return (
    <div className="flex flex-col items-center justify-center py-24 text-slate-400">
      <Spinner className="w-6 h-6 text-navy-600" />
      <div className="mt-3 text-sm">{label}</div>
    </div>
  )
}

const TOAST_STYLES = {
  success: { box: 'border-emerald-200 bg-white', icon: 'text-emerald-600', Icon: CheckCircle2 },
  error: { box: 'border-red-200 bg-white', icon: 'text-red-600', Icon: XCircle },
  warning: { box: 'border-amber-200 bg-white', icon: 'text-amber-600', Icon: AlertTriangle },
  info: { box: 'border-sky-200 bg-white', icon: 'text-sky-600', Icon: Info },
}

export function ToastStack({ toasts, onDismiss }) {
  return (
    <div className="fixed top-4 right-4 z-[80] flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2 pointer-events-none">
      {toasts.map((t) => {
        const s = TOAST_STYLES[t.tone] || TOAST_STYLES.info
        return (
          <div key={t.id} className={cx('pointer-events-auto flex items-start gap-3 rounded-xl border bg-white px-4 py-3 shadow-pop animate-fade-up', s.box)}>
            <s.Icon className={cx('w-[18px] h-[18px] shrink-0 mt-0.5', s.icon)} />
            <div className="flex-1 min-w-0 text-[13px] text-slate-700 leading-relaxed whitespace-pre-line break-words">{t.message}</div>
            <button type="button" onClick={() => onDismiss(t.id)} className="text-slate-400 hover:text-slate-600 shrink-0 -mr-1 -mt-0.5 p-1">
              <X className="w-4 h-4" />
            </button>
          </div>
        )
      })}
    </div>
  )
}

export function MiniStat({ label, value, tone = 'slate', hint }) {
  const color = {
    green: 'text-emerald-700', red: 'text-red-600', amber: 'text-amber-700', blue: 'text-sky-700',
    navy: 'text-navy-950', slate: 'text-slate-800', violet: 'text-violet-700',
  }[tone] || 'text-slate-800'
  return (
    <div className="rounded-xl border border-slate-200/80 bg-slate-50/50 px-3.5 py-3">
      <div className="text-[10.5px] font-semibold uppercase tracking-[0.08em] text-slate-500">{label}</div>
      <div className={cx('mt-1 font-display text-lg font-extrabold tabular leading-none', color)}>{value}</div>
      {hint ? <div className="mt-1.5 text-[11px] text-slate-400 leading-snug">{hint}</div> : null}
    </div>
  )
}

export function numOrDash(v, digits = 0) {
  return fmtNum(v, digits)
}
