import { fmtNum } from '../lib/format'
import { Card } from './ui'

export const CHART = {
  navy: '#10294b',
  navySoft: '#356195',
  teal: '#0e9f83',
  tealSoft: '#5eead4',
  amber: '#f59e0b',
  amberSoft: '#fcd34d',
  red: '#dc2626',
  sky: '#0284c7',
  violet: '#7c3aed',
  slate: '#94a3b8',
  grid: '#e2e8f0',
  tick: '#64748b',
}

export const STATUS_COLORS = {
  Completed: CHART.teal,
  'In Progress': CHART.sky,
  Delayed: CHART.red,
  'On Hold': CHART.amber,
  'Not Started': CHART.slate,
}

export const AXIS_TICK = { fontSize: 11, fill: '#64748b', fontWeight: 500 }
export const GRID_PROPS = { stroke: '#e2e8f0', strokeDasharray: '3 3', vertical: false }

export function ChartTooltip({ active, payload, label, labelFormatter }) {
  if (!active || !payload || !payload.length) return null
  return (
    <div className="rounded-xl border border-slate-200 bg-white/95 px-3.5 py-2.5 shadow-pop backdrop-blur text-xs min-w-[140px]">
      {label !== undefined && label !== '' ? (
        <div className="font-semibold text-navy-950 mb-1.5">{labelFormatter ? labelFormatter(label) : label}</div>
      ) : null}
      <div className="space-y-1">
        {payload.map((p, i) => (
          <div key={i} className="flex items-center justify-between gap-5">
            <span className="flex items-center gap-1.5 text-slate-500">
              <span className="h-2 w-2 rounded-full shrink-0" style={{ background: p.color || p.payload?.fill || CHART.navy }} />
              {p.name}
            </span>
            <span className="font-semibold text-navy-950 tabular">
              {typeof p.value === 'number' ? fmtNum(p.value, 2) : p.value}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

export function ChartCard({ title, subtitle, action, children, height = 260, className, bodyClassName }) {
  return (
    <Card className={`flex flex-col overflow-hidden ${className || ''}`}>
      <div className="flex items-start justify-between gap-3 px-5 pt-5 pb-2">
        <div className="min-w-0">
          <h3 className="font-display text-[15px] font-bold text-navy-950 tracking-tight">{title}</h3>
          {subtitle ? <p className="text-xs text-slate-500 mt-1 leading-relaxed">{subtitle}</p> : null}
        </div>
        {action ? <div className="shrink-0">{action}</div> : null}
      </div>
      <div className={`px-2 pb-4 flex-1 ${bodyClassName || ''}`} style={{ height }}>
        {children}
      </div>
    </Card>
  )
}

export function ChartEmpty({ text = 'No data yet.' }) {
  return (
    <div className="flex h-full items-center justify-center px-6 text-center text-sm text-slate-400">
      {text}
    </div>
  )
}

export function LegendList({ data, colors, valueKey = 'count', labelKey = 'name', total }) {
  const sum = total ?? data.reduce((acc, d) => acc + (Number(d[valueKey]) || 0), 0)
  return (
    <div className="space-y-2.5">
      {data.map((d) => {
        const val = Number(d[valueKey]) || 0
        const pct = sum > 0 ? (val / sum) * 100 : 0
        return (
          <div key={d[labelKey]} className="flex items-center gap-2.5 text-xs">
            <span className="h-2.5 w-2.5 rounded-[3px] shrink-0" style={{ background: colors[d[labelKey]] || CHART.slate }} />
            <span className="flex-1 text-slate-600 truncate">{d[labelKey]}</span>
            <span className="font-semibold text-navy-950 tabular">{fmtNum(val)}</span>
            <span className="w-10 text-right text-slate-400 tabular">{pct.toFixed(0)}%</span>
          </div>
        )
      })}
    </div>
  )
}
