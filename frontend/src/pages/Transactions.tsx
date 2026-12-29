import { useApi, type Account, type Page, type Txn } from '../api'
import { money, time, TYPES } from '../format'
import { useFilters } from '../router'
import { type Column, ExportButton, Field, LoadState, PageHead, Pager, SearchField, Select, Table } from '../ui'

const SIZE = 25

export function Transactions({ customer }: { customer: boolean }) {
  const f = useFilters('transactions')
  const params = { account_id: f.get('account'), txn_type: f.get('type'), min_amount: f.get('min'), date_from: f.get('from'), date_to: f.get('to') }
  const q = useApi<Page<Txn>>('/transactions', { ...params, limit: SIZE, offset: (f.page - 1) * SIZE })
  const mine = useApi<Account[]>(customer ? '/accounts' : null)
  const columns: Column<Txn>[] = [
    { head: 'Transaction', cell: (t) => t.txn_id }, { head: 'Account', cell: (t) => `ACC-${t.account_id}` },
    { head: 'Type', cell: (t) => TYPES[t.txn_type] }, { head: 'Amount (INR)', num: true, cell: (t) => money(t.amount) },
    { head: 'City', cell: (t) => t.city ?? '-' }, { head: 'Device', cell: (t) => t.device_id ?? '-' },
    { head: 'Time', cell: (t) => <span className="nowrap">{time(t.txn_time, true)}</span> },
  ]
  if (!customer) columns.push({ head: 'Alerts', cell: (t) => t.alerts ? <a href={`#/alerts?account=${t.account_id}`}>▲ {t.alerts}</a> : '' })
  return (
    <>
      <PageHead title={customer ? 'My transactions' : 'Transactions'}>
        <ExportButton path="/transactions" params={params} total={q.data?.total ?? 0} name="finguard-transactions.csv" toRow={(t: Txn) => ({ ...t, txn_time: time(t.txn_time, true) })} />
      </PageHead>
      <div className="filters">
        {customer
          ? <Select label="Account" value={f.get('account')} onChange={(v) => f.set('account', v)} options={[['', 'All'], ...(mine.data ?? []).map((a) => [String(a.account_id), `ACC-${a.account_id}`] as [string, string])]} />
          : <SearchField label="Account number" numeric value={f.get('account')} onChange={(v) => f.set('account', v)} />}
        <Select label="Type" value={f.get('type')} onChange={(v) => f.set('type', v)} options={[['', 'All'], ...Object.entries(TYPES)]} />
        <SearchField label="Minimum amount" numeric value={f.get('min')} onChange={(v) => f.set('min', v)} />
        <Field label="From">{(id) => <input id={id} type="date" value={f.get('from')} max={f.get('to') || undefined} onChange={(e) => f.set('from', e.target.value)} />}</Field>
        <Field label="To">{(id) => <input id={id} type="date" value={f.get('to')} min={f.get('from') || undefined} onChange={(e) => f.set('to', e.target.value)} />}</Field>
      </div>
      <LoadState q={q} />
      {q.data && <><Table label="Transactions" rows={q.data.items} columns={columns} id={(t) => t.txn_id} empty="No transactions match these filters." />
        <Pager page={f.page} size={SIZE} total={q.data.total} onPage={(p) => f.set('page', String(p))} /></>}
    </>
  )
}
