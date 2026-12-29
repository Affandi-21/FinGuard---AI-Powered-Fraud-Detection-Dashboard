import type { Page, Params } from './api'
import { api } from './api'

export const RULES: Record<string, string> = {
  RAPID_TRANSFERS: 'Rapid transfers', UNUSUAL_AMOUNT: 'Unusual amount', NEW_CITY_OR_DEVICE: 'New city or device',
  DEPOSIT_THEN_DRAIN: 'Deposit then drain', ML_MODEL: 'Isolation Forest model',
}
export const TYPES: Record<string, string> = {
  deposit: 'Deposit', withdrawal: 'Withdrawal', transfer_out: 'Transfer out', transfer_in: 'Transfer in',
}
export const ruleName = (r: string) => RULES[r] ?? r

const two = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const whole = new Intl.NumberFormat('en-IN')
export const money = (x: number | string) => two.format(Number(x))
export const count = (x: number) => whole.format(x)
// The API sends local times without a time zone, so they are shown as they are.
export const time = (t: string, seconds = false) => t.replace('T', ' ').slice(0, seconds ? 19 : 16)
export const day = (d: string) => new Date(d.slice(0, 10) + 'T12:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

/** Saves rows as a CSV file. Text that a spreadsheet would run as a formula is made harmless. */
export function downloadCsv(name: string, rows: Record<string, unknown>[]) {
  if (!rows.length) return
  const cell = (v: unknown) => {
    let s = v === null || v === undefined ? '' : String(v)
    if (typeof v === 'string' && /^[=+\-@\t\r]/.test(s)) s = `'${s}`
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const keys = Object.keys(rows[0])
  const text = [keys.join(','), ...rows.map((r) => keys.map((k) => cell(r[k])).join(','))].join('\r\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob(['\ufeff' + text], { type: 'text/csv' }))
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

export const EXPORT_LIMIT = 5000
/** All rows that match the filters, up to EXPORT_LIMIT. */
export async function fetchAll<T>(path: string, params: Params): Promise<T[]> {
  const rows: T[] = []
  for (;;) {
    const page = await api<Page<T>>('GET', path, { params: { ...params, limit: 500, offset: rows.length } })
    rows.push(...page.items)
    if (!page.items.length || rows.length >= Math.min(page.total, EXPORT_LIMIT)) return rows
  }
}
