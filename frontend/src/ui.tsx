import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, type ApiError, type Severity, type Status } from './api'
import { count, EXPORT_LIMIT, fetchAll, downloadCsv } from './format'
import type { Params } from './api'

export function PageHead({ title, children, sub }: { title: string; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div><h1>{title}</h1>{sub && <p>{sub}</p>}</div>
      {children && <div className="page-actions">{children}</div>}
    </header>
  )
}

export function Notice({ kind = 'info', children }: { kind?: 'info' | 'error' | 'success'; children: ReactNode }) {
  return <div className={`notice ${kind}`} role={kind === 'error' ? 'alert' : 'status'}>{children}</div>
}

/** Shows the error or the loading line of a request; the page shows its data itself. */
export function LoadState({ q }: { q: { data?: unknown; error?: ApiError; loading: boolean; reload: () => void } }) {
  if (q.error) return <Notice kind="error">{q.error.message} <button className="link" onClick={q.reload}>Try again</button></Notice>
  if (q.loading && !q.data) return <p className="quiet" role="status">Loading…</p>
  return null
}

const SEVERITY_ICON: Record<Severity, string> = { high: '▲', medium: '◆', low: '●' }
export const SeverityTag = ({ s }: { s: Severity }) => <span className={`tag sev-${s}`}><i aria-hidden>{SEVERITY_ICON[s]}</i>{s[0].toUpperCase() + s.slice(1)}</span>

export const STATUS: Record<Status, string> = { open: 'Open', reviewing: 'Reviewing', confirmed: 'Confirmed fraud', dismissed: 'Dismissed' }
const STATUS_ICON: Record<Status, string> = { open: '○', reviewing: '◐', confirmed: '✕', dismissed: '✓' }
export const StatusTag = ({ s }: { s: Status }) => <span className={`tag st-${s}`}><i aria-hidden>{STATUS_ICON[s]}</i>{STATUS[s]}</span>

export type Column<T> = { head: string; cell: (row: T) => ReactNode; num?: boolean }
export function Table<T>({ rows, columns, id, empty = 'Nothing to show.', label }: { rows: T[]; columns: Column<T>[]; id: (r: T) => string | number; empty?: string; label: string }) {
  if (!rows.length) return <p className="quiet empty">{empty}</p>
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={label}>
      <table>
        <thead><tr>{columns.map((c) => <th key={c.head} className={c.num ? 'num' : ''}>{c.head || <span className="sr">Action</span>}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={id(r)}>{columns.map((c) => <td key={c.head} className={c.num ? 'num' : ''}>{c.cell(r)}</td>)}</tr>)}</tbody>
      </table>
    </div>
  )
}

export function Pager({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size))
  useEffect(() => { if (page > pages) onPage(pages) }, [page, pages])
  if (total === 0) return null
  return (
    <nav className="pager" aria-label="Pages">
      <span>{count((page - 1) * size + 1)} to {count(Math.min(page * size, total))} of {count(total)}</span>
      <button onClick={() => onPage(page - 1)} disabled={page <= 1}>Previous</button>
      <button onClick={() => onPage(page + 1)} disabled={page >= pages}>Next</button>
    </nav>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId()
  return <div className="field"><label htmlFor={id}>{label}</label>{children(id)}{hint && <small>{hint}</small>}</div>
}

export function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return <Field label={label}>{(id) => (
    <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>{options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>
  )}</Field>
}

/** Text filter that waits until typing pauses before it reloads the list. */
export function SearchField({ label, value, onChange, numeric }: { label: string; value: string; onChange: (v: string) => void; numeric?: boolean }) {
  const [text, setText] = useState(value)
  useEffect(() => setText(value), [value])
  useEffect(() => {
    if (text === value) return
    const t = setTimeout(() => onChange(text.trim()), 350)
    return () => clearTimeout(t)
  }, [text])
  return <Field label={label}>{(id) => <input id={id} value={text} inputMode={numeric ? 'numeric' : undefined}
    onChange={(e) => setText(numeric ? e.target.value.replace(/\D/g, '').slice(0, 9) : e.target.value.slice(0, 50))} />}</Field>
}

export function PasswordInput(props: { id: string; value: string; onChange: (v: string) => void; autoComplete: string }) {
  const [show, setShow] = useState(false)
  return (
    <div className="password">
      <input id={props.id} type={show ? 'text' : 'password'} required value={props.value} autoComplete={props.autoComplete} onChange={(e) => props.onChange(e.target.value)} />
      <button type="button" className="link" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'}>{show ? 'Hide' : 'Show'}</button>
    </div>
  )
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose() }}>
      <h2 id={id}>{title}</h2>
      {children}
    </dialog>
  )
}

/** A form that sends one request, blocks double clicks and shows the error in place. */
export function ActionForm({ submit, action, children, onCancel, danger }: { submit: string; action: () => Promise<unknown>; children?: ReactNode; onCancel?: () => void; danger?: boolean }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const send = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    setBusy(true); setError('')
    try { await action() } catch (x) { if (alive.current) setError((x as Error).message) }
    if (alive.current) setBusy(false)
  }
  return (
    <form onSubmit={send}>
      {children}
      {error && <Notice kind="error">{error}</Notice>}
      <div className="form-actions">
        <button className={danger ? 'primary danger' : 'primary'} disabled={busy}>{busy ? 'Please wait…' : submit}</button>
        {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}
      </div>
    </form>
  )
}

export function ExportButton<T extends Record<string, unknown>>({ path, params, total, name, toRow }: { path: string; params: Params; total: number; name: string; toRow: (r: any) => T }) {
  const [state, setState] = useState<'idle' | 'busy' | string>('idle')
  const run = async () => {
    setState('busy')
    try { downloadCsv(name, (await fetchAll<unknown>(path, params)).map(toRow)); setState('idle') } catch (e) { setState((e as Error).message) }
  }
  return (
    <>
      <button onClick={run} disabled={state === 'busy' || !total}>{state === 'busy' ? 'Preparing…' : total > EXPORT_LIMIT ? `Export newest ${count(EXPORT_LIMIT)} as CSV` : 'Export CSV'}</button>
      {state !== 'idle' && state !== 'busy' && <span className="quiet" role="alert">{state}</span>}
    </>
  )
}

export const send = <T,>(method: string, path: string, body: unknown) => api<T>(method, path, { body })
