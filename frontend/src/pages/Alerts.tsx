import { useState } from 'react'
import { useApi, type Alert, type Page, type Status, type Txn } from '../api'
import { Panel } from '../charts'
import { money, ruleName, RULES, time, TYPES } from '../format'
import { useFilters } from '../router'
import { type Column, ExportButton, LoadState, Notice, PageHead, Pager, SearchField, Select, send, SeverityTag, STATUS, StatusTag, Table } from '../ui'

export const alertColumns: Column<Alert>[] = [
  { head: 'Alert', cell: (a) => <span className="nowrap">A-{a.alert_id}</span> },
  { head: 'Account', cell: (a) => <><span className="nowrap">ACC-{a.account_id}</span><small>{a.customer}</small></> },
  { head: 'Amount (INR)', num: true, cell: (a) => money(a.amount) },
  { head: 'Rule', cell: (a) => ruleName(a.rule_name) },
  { head: 'Severity', cell: (a) => <SeverityTag s={a.severity} /> },
  { head: 'Status', cell: (a) => <StatusTag s={a.status} /> },
  { head: 'Transaction time', cell: (a) => <span className="nowrap">{time(a.txn_time)}</span> },
  { head: '', cell: (a) => <a className="button" href={`#/alerts/${a.alert_id}`} aria-label={`Review alert ${a.alert_id}`}>{a.status === 'open' || a.status === 'reviewing' ? 'Review' : 'View'}</a> },
]
const SIZE = 25

export function Alerts() {
  const f = useFilters('alerts')
  const params = { status: f.get('status'), severity: f.get('severity'), rule: f.get('rule'), account_id: f.get('account') }
  const q = useApi<Page<Alert>>('/alerts', { ...params, limit: SIZE, offset: (f.page - 1) * SIZE }, 5000)
  return (
    <>
      <PageHead title="Alerts" sub="Newest first. New alerts appear by themselves.">
        <ExportButton path="/alerts" params={params} total={q.data?.total ?? 0} name="finguard-alerts.csv" toRow={(a: Alert) => ({
          alert_id: a.alert_id, severity: a.severity, status: a.status, rule: ruleName(a.rule_name), customer: a.customer, account_id: a.account_id, transaction_id: a.txn_id,
          type: a.txn_type, amount: a.amount, city: a.city, device_id: a.device_id, transaction_time: time(a.txn_time, true), anomaly_score: a.anomaly_score })} />
      </PageHead>
      <div className="filters">
        <Select label="Status" value={f.get('status')} onChange={(v) => f.set('status', v)} options={[['', 'All'], ...Object.entries(STATUS)]} />
        <Select label="Severity" value={f.get('severity')} onChange={(v) => f.set('severity', v)} options={[['', 'All'], ['high', 'High'], ['medium', 'Medium'], ['low', 'Low']]} />
        <Select label="Rule" value={f.get('rule')} onChange={(v) => f.set('rule', v)} options={[['', 'All'], ...Object.entries(RULES)]} />
        <SearchField label="Account number" numeric value={f.get('account')} onChange={(v) => f.set('account', v)} />
      </div>
      <LoadState q={q} />
      {q.data && <><Table label="Alerts" rows={q.data.items} columns={alertColumns} id={(a) => a.alert_id} empty="No alerts match these filters." />
        <Pager page={f.page} size={SIZE} total={q.data.total} onPage={(p) => f.set('page', String(p))} /></>}
    </>
  )
}

type Log = { rules_fired_for_txn: string[]; status_history: { status: Status; at: string }[]; features: {
  amount_to_avg_ratio: number | null; txns_last_hour: number; transfers_last_10min: number; new_city: boolean; new_device: boolean; earlier_txn_count: number } }
type Scores = { scores: Record<string, { score: number; threshold: number; flagged: boolean }> }
const MODELS: [string, string][] = [['isolation_forest', 'Isolation Forest'], ['random_forest', 'Random Forest'], ['xgboost', 'XGBoost']]

export function AlertDetail({ id }: { id: string }) {
  const q = useApi<Alert>(`/alerts/${id}`, {})
  const log = useApi<Log>(`/logs/alerts/${id}`, {}, 5000)
  const scores = useApi<Scores>(q.data ? `/logs/scores/${q.data.txn_id}` : null, {}, 5000)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const a = q.data
  const set = async (status: Status) => {
    setBusy(true); setError('')
    try { await send('PATCH', `/alerts/${id}`, { status }) } catch (e) { setError((e as Error).message) }
    q.reload(); log.reload(); setBusy(false)
  }
  const f = log.data?.features
  return (
    <>
      <p><a href="#/alerts" onClick={(e) => { if (history.length > 1) { e.preventDefault(); history.back() } }}>← Back to alerts</a></p>
      <LoadState q={q} />
      {a && <>
        <PageHead title={`Alert A-${a.alert_id}: ${ruleName(a.rule_name)}`} sub={<><SeverityTag s={a.severity} /> <StatusTag s={a.status} /></>}>
          {(a.status === 'open' || a.status === 'reviewing') && <>
            {a.status === 'open' && <button disabled={busy} onClick={() => set('reviewing')}>Start review</button>}
            <button disabled={busy} onClick={() => set('dismissed')}>Dismiss as false alarm</button>
            <button className="primary danger" disabled={busy} onClick={() => set('confirmed')}>Confirm fraud</button>
          </>}
        </PageHead>
        {error && <Notice kind="error">{error}</Notice>}
        {(a.status === 'confirmed' || a.status === 'dismissed') && <Notice>This alert is closed and cannot be changed.</Notice>}
        <div className="two">
          <Panel title="Flagged transaction">
            <dl className="facts">
              <dt>Customer</dt><dd>{a.customer}</dd><dt>Account</dt><dd>ACC-{a.account_id}</dd>
              <dt>Type</dt><dd>{TYPES[a.txn_type]}</dd><dt>Amount</dt><dd>INR {money(a.amount)}</dd>
              <dt>City</dt><dd>{a.city ?? 'Not given'}</dd><dt>Device</dt><dd>{a.device_id ?? 'Not given'}</dd><dt>Time</dt><dd>{time(a.txn_time, true)}</dd>
            </dl>
          </Panel>
          <Panel title="Detection log">
            {f ? <dl className="facts">
              <dt>Amount compared with usual</dt><dd>{f.amount_to_avg_ratio ? `${f.amount_to_avg_ratio.toFixed(f.amount_to_avg_ratio < 1 ? 2 : 1)} times` : 'No history'}</dd>
              <dt>Transactions in the last hour</dt><dd>{f.txns_last_hour}</dd><dt>Transfers out in 10 minutes</dt><dd>{f.transfers_last_10min}</dd>
              <dt>New city</dt><dd>{f.new_city ? 'Yes' : 'No'}</dd><dt>New device</dt><dd>{f.new_device ? 'Yes' : 'No'}</dd>
              <dt>Detected by</dt><dd>{log.data!.rules_fired_for_txn.map(ruleName).join(', ')}</dd>
              <dt>History</dt><dd>{log.data!.status_history.map((h, i) => <span className="block" key={i}>{STATUS[h.status]}, {time(h.at)}</span>)}</dd>
            </dl> : <p className="quiet">{log.error?.message ?? 'Loading…'}</p>}
          </Panel>
        </div>
        <Panel title="What the models say" sub="A score at or above the limit counts as suspicious. Each model has its own scale. Only Isolation Forest raises alerts.">
          {scores.data ? <Table label="Model scores" rows={MODELS.filter(([m]) => scores.data!.scores[m])} id={(m) => m[0]} columns={[
            { head: 'Model', cell: (m) => m[1] },
            { head: 'Score', num: true, cell: ([m]) => scores.data!.scores[m].score.toFixed(3) },
            { head: 'Limit', num: true, cell: ([m]) => scores.data!.scores[m].threshold.toFixed(3) },
            { head: 'Result', cell: ([m]) => scores.data!.scores[m].flagged ? '▲ Suspicious' : 'Normal' },
          ]} /> : <p className="quiet">{scores.error?.message ?? 'Loading…'}</p>}
        </Panel>
        <Panel title="Account history" sub="The 10 most recent transactions up to the flagged one.">
          <Table<Txn> label="Account history" rows={a.recent_transactions ?? []} id={(t) => t.txn_id} columns={[
            { head: 'Transaction', cell: (t) => t.txn_id === a.txn_id ? <b>{t.txn_id} (flagged)</b> : t.txn_id }, { head: 'Type', cell: (t) => TYPES[t.txn_type] },
            { head: 'Amount (INR)', num: true, cell: (t) => money(t.amount) }, { head: 'City', cell: (t) => t.city ?? '-' }, { head: 'Device', cell: (t) => t.device_id ?? '-' },
            { head: 'Time', cell: (t) => <span className="nowrap">{time(t.txn_time, true)}</span> },
          ]} />
        </Panel>
      </>}
    </>
  )
}
