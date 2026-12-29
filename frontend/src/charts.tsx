// Small SVG charts: thin marks, one axis, a tooltip on hover and keyboard focus, and a table for every chart.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { count, day } from './format'

function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(600)
  useEffect(() => {
    const o = new ResizeObserver(([e]) => setW(Math.max(260, e.contentRect.width)))
    o.observe(ref.current!)
    return () => o.disconnect()
  }, [])
  return [ref, w] as const
}

export function AsTable({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <details className="as-table"><summary>Show as table</summary>
      <div className="table-wrap"><table>
        <thead><tr>{head.map((h, i) => <th key={h} className={i ? 'num' : ''}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r[0]}>{r.map((c, i) => <td key={i} className={i ? 'num' : ''}>{c}</td>)}</tr>)}</tbody>
      </table></div>
    </details>
  )
}

export function Panel({ title, sub, children, className = '' }: { title: string; sub?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}><h2>{title}</h2>{sub && <p className="quiet">{sub}</p>}{children}</section>
}

function niceMax(v: number) {
  const p = 10 ** Math.floor(Math.log10(Math.max(v, 1)))
  return Math.max(4, [1, 2, 4, 5, 10].map((m) => m * p).find((m) => m >= v)!)
}

export function LineChart({ data }: { data: { day: string; alerts: number }[] }) {
  const [ref, w] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const h = 220, left = 34, right = 12, top = 10, bottom = 26
  const max = niceMax(Math.max(...data.map((d) => d.alerts), 1))
  const x = (i: number) => left + (data.length < 2 ? 0 : (i * (w - left - right)) / (data.length - 1))
  const y = (v: number) => top + (1 - v / max) * (h - top - bottom)
  const line = data.map((d, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(d.alerts).toFixed(1)}`).join('')
  const step = Math.max(1, Math.ceil(data.length / Math.max(2, Math.floor(w / 90))))
  const total = data.reduce((s, d) => s + d.alerts, 0)
  const move = (clientX: number, box: DOMRect) => setAt(Math.min(data.length - 1, Math.max(0, Math.round(((clientX - box.left - left) / (w - left - right)) * (data.length - 1)))))
  return (
    <>
      <div className="chart" ref={ref}>
        <svg width={w} height={h} role="img" tabIndex={0} aria-label={`Alerts per day, ${count(total)} in ${data.length} days. Use the arrow keys to read single days.`}
          onPointerMove={(e) => move(e.clientX, e.currentTarget.getBoundingClientRect())} onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)}
          onKeyDown={(e) => { const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (d) { e.preventDefault(); setAt((i) => Math.min(data.length - 1, Math.max(0, (i ?? data.length - 1) + d))) } }}>
          {[0, 0.25, 0.5, 0.75, 1].map((f) => (
            <g key={f}><line x1={left} x2={w - right} y1={y(f * max)} y2={y(f * max)} className="grid" />
              <text x={left - 8} y={y(f * max) + 4} textAnchor="end">{f * max}</text></g>
          ))}
          {data.map((d, i) => (data.length - 1 - i) % step === 0 && <text key={d.day} x={x(i)} y={h - 6} textAnchor={i === data.length - 1 ? 'end' : i === 0 ? 'start' : 'middle'}>{day(d.day)}</text>)}
          <path d={`${line}L${x(data.length - 1)},${y(0)}L${x(0)},${y(0)}Z`} className="wash" />
          <path d={line} className="line" />
          {at !== null && <><line x1={x(at)} x2={x(at)} y1={top} y2={h - bottom} className="cross" /><circle cx={x(at)} cy={y(data[at].alerts)} r={5} className="dot" /></>}
        </svg>
        {at !== null && <div className="tip" role="status" style={{ left: Math.min(w - 120, Math.max(0, x(at) - 50)) }}><b>{count(data[at].alerts)}</b> alert{data[at].alerts === 1 ? '' : 's'}<br />{day(data[at].day)}</div>}
      </div>
      <AsTable head={['Day', 'Alerts']} rows={[...data].reverse().map((d) => [d.day, d.alerts])} />
    </>
  )
}

/** Horizontal bars with the value at the tip. */
export function Bars({ data, head, max, format = count, color }: { data: { label: string; value: number; key?: string }[]; head: string; max?: number; format?: (v: number) => string; color?: (key: string) => string }) {
  const top = max ?? Math.max(...data.map((d) => d.value), 1)
  if (!data.length) return <p className="quiet empty">No data yet.</p>
  return (
    <>
      <ul className="bars" aria-label={head}>{data.map((d) => (
        <li key={d.label} title={`${d.label}: ${format(d.value)}`}>
          <span>{d.label}</span>
          <div><i style={{ width: `${(d.value / top) * 82}%`, background: color?.(d.key ?? d.label) }} /><b>{format(d.value)}</b></div>
        </li>
      ))}</ul>
      <AsTable head={['', head]} rows={data.map((d) => [d.label, format(d.value)])} />
    </>
  )
}
