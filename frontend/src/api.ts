// Everything that talks to the FastAPI backend.
import { useCallback, useEffect, useRef, useState } from 'react'

const BASE = import.meta.env.DEV ? '/api' : ''
const KEY = 'finguard-session'

export type Role = 'admin' | 'analyst' | 'customer'
export type Session = { token: string; user_id: number; full_name: string; role: Role }

// sessionStorage: every browser tab has its own login, so a customer and an analyst can be open side by side.
export function readSession(): Session | null {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) ?? 'null')
  } catch {
    return null
  }
}
export function saveSession(s: Session | null) {
  if (s) sessionStorage.setItem(KEY, JSON.stringify(s))
  else sessionStorage.removeItem(KEY)
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

let onExpired = () => {}
export const setExpiredHandler = (f: () => void) => { onExpired = f }

export type Params = Record<string, string | number | null | undefined>

export async function api<T>(method: string, path: string, opts: { params?: Params; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const query = new URLSearchParams()
  for (const [k, v] of Object.entries(opts.params ?? {})) if (v !== null && v !== undefined && v !== '') query.set(k, String(v))
  const token = readSession()?.token
  let res: Response
  try {
    res = await fetch(BASE + path + (query.size ? `?${query}` : ''), {
      method,
      signal: opts.signal,
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(opts.body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    })
  } catch (e) {
    if (opts.signal?.aborted) throw e
    throw new ApiError(0, 'FinGuard cannot be reached. Check that python run.py is still running.')
  }
  if (res.status === 401 && token) {
    onExpired()
    throw new ApiError(401, 'Your session has ended. Log in again.')
  }
  const data = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, readableError(res.status, data?.detail))
  return data as T
}

function readableError(status: number, detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((d) => {
      const field = String(d.loc?.at(-1) ?? '').replace(/_/g, ' ')
      if (d.type === 'string_pattern_mismatch') return `The ${field} is not valid.`
      const text = String(d.msg ?? '').replace(/^Value error, /, '')
      return `${field.charAt(0).toUpperCase()}${field.slice(1)}: ${text}.`
    }).join(' ')
  }
  return `Something went wrong (error ${status}). Try again.`
}

/** Loads data for a page. `every` (milliseconds) keeps it live; old data stays visible while new data loads. */
export function useApi<T>(path: string | null, params: Params = {}, every?: number) {
  const [state, setState] = useState<{ data?: T; error?: ApiError; loading: boolean; key?: string }>({ loading: true })
  const [round, setRound] = useState(0)
  const key = path === null ? '' : path + JSON.stringify(params)
  const latest = useRef({ path, params })
  latest.current = { path, params }

  useEffect(() => {
    if (!key) return
    const ctrl = new AbortController()
    let timer: number | undefined
    const load = async () => {
      try {
        const data = await api<T>('GET', latest.current.path!, { params: latest.current.params, signal: ctrl.signal })
        setState({ data, loading: false, key })
      } catch (e) {
        if (ctrl.signal.aborted) return
        setState((s) => ({ data: s.key === key ? s.data : undefined, error: e as ApiError, loading: false, key }))
      }
      if (every && !ctrl.signal.aborted) timer = window.setTimeout(load, every)
    }
    setState((s) => ({ ...s, loading: true }))
    load()
    return () => { ctrl.abort(); window.clearTimeout(timer) }
  }, [key, round, every])

  return { ...state, reload: useCallback(() => setRound((r) => r + 1), []) }
}

// ------------------------------------------------------------------ shapes of the answers
export type Page<T> = { total: number; items: T[] }
export type Account = { account_id: number; user_id: number; balance: number; currency: string; status: string }
export type Txn = { txn_id: number; account_id: number; txn_type: string; amount: number; city: string | null; device_id: string | null; txn_time: string; alerts?: number }
export type Status = 'open' | 'reviewing' | 'confirmed' | 'dismissed'
export type Severity = 'low' | 'medium' | 'high'
export type Alert = Txn & {
  alert_id: number; severity: Severity; status: Status; created_at: string; anomaly_score: number | null
  rule_name: string; customer_id: number; customer: string; recent_transactions?: Txn[]
}
export type Rule = { rule_id: number; rule_name: string; threshold: number; is_active: boolean; min: number; max: number; whole: boolean }
export type Customer = { user_id: number; full_name: string; email: string; created_at: string; accounts: { account_id: number; balance: string; currency: string; status: string }[] }
export type Stats = {
  cards: Record<'total_transactions' | 'transactions_today' | 'open_alerts' | 'high_open_alerts' | 'resolved_today' | 'resolved_alerts' | 'confirmed_fraud', number>
  alerts_by_rule: { rule: string; alerts: number }[]
  alerts_by_severity: { severity: Severity; alerts: number }[]
  alerts_by_status: { status: Status; alerts: number }[]
  alerts_per_day: { day: string; alerts: number }[]
}
