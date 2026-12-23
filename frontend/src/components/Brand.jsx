export function BrandMark({ size = 38, className = '' }) {
  return (
    <div className={`inline-flex shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-sky-500 text-white shadow-lg shadow-brand-900/20 ${className}`} style={{ width: size, height: size }}>
      <svg viewBox="0 0 32 32" width={size * 0.62} height={size * 0.62} fill="none" aria-hidden="true">
        <path d="M4 24V13.5l6.5 4.2v-4.2l6.5 4.2v-4.2L27 8v16H4z" fill="currentColor" opacity="0.95" />
        <rect x="9" y="25.5" width="14" height="2.5" rx="1" fill="currentColor" />
        <circle cx="23.5" cy="12.5" r="2.2" fill="#0B1F3A" opacity="0.35" />
      </svg>
    </div>
  )
}

export function BrandWordmark({ dark = false, compact = false }) {
  return (
    <div className="min-w-0">
      <div className={`font-display font-extrabold tracking-tight leading-none ${dark ? 'text-white' : 'text-navy-950'} ${compact ? 'text-[15px]' : 'text-[17px]'}`}>
        AI Production Planner
      </div>
      {!compact ? (
        <div className={`mt-1 text-[10.5px] font-semibold uppercase tracking-[0.14em] ${dark ? 'text-slate-300/70' : 'text-slate-400'}`}>
          Manufacturing Operations
        </div>
      ) : null}
    </div>
  )
}
