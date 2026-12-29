import { useState } from 'react'
import { useApi, type Alert, type Page, type Stats } from '../api'
import { Bars, LineChart, Panel } from '../charts'
import { count, money, ruleName } from '../format'
import { LoadState, PageHead, STATUS, Table } from '../ui'
import { alertColumns } from './Alerts'

type Summary = { documents: number; by_rule: { rule: string; alerts: number; avg_amount: number | null; avg_amount_to_avg_ratio: number | null; max_transfers_last_10min: number | null; confirmed_fraud: number }[] }

export function Overview() {
  const [days, setDays] = useState(30)
  const stats = useApi<Stats>('/stats', { days }, 5000)
  const latest = useApi<Page<Alert>>('/alerts', { status: 'open', limit: 8 }, 5000)
  const mongo = useApi<Summary>('/logs/summary', {}, 30000)
  const s = stats.data
  return (
    <>
      <PageHead title="Overview" sub="Updates every 5 seconds." />
      <LoadState q={stats} />
      {s && <>
        <dl className="cards">
          <div><dt>Transactions today</dt><dd>{count(s.cards.transactions_today)}</dd><small>{count(s.cards.total_transactions)} in total</small></div>
          <div><dt>Open alerts</dt><dd>{count(s.cards.open_alerts)}</dd><small>Open or under review</small></div>
          <div><dt>High severity</dt><dd>{count(s.cards.high_open_alerts)}</dd><small>Of the open alerts</small></div>
          <div><dt>Resolved today</dt><dd>{count(s.cards.resolved_today)}</dd><small>{count(s.cards.resolved_alerts)} in total, {count(s.cards.confirmed_fraud)} confirmed fraud</small></div>
        </dl>
        <div className="two wide-left">
          <Panel title="Alerts over time" sub="By transaction date. Model alerts cover only the days since the model started.">
            <div className="segments" role="group" aria-label="Period">{[7, 30, 60].map((d) => <button key={d} aria-pressed={d === days} onClick={() => setDays(d)}>{d} days</button>)}</div>
            <LineChart data={s.alerts_per_day} />
          </Panel>
          <Panel title="Alerts by rule"><Bars head="Alerts" data={s.alerts_by_rule.map((r) => ({ label: ruleName(r.rule), value: r.alerts }))} /></Panel>
        </div>
      </>}
      <Panel title="Latest open alerts">
        <LoadState q={latest} />
        {latest.data && <Table label="Latest open alerts" rows={latest.data.items} columns={alertColumns} id={(a) => a.alert_id} empty="No open alerts." />}
      </Panel>
      {s && <div className="two">
        <Panel title="Alerts by severity"><Bars head="Alerts" data={(['high', 'medium', 'low'] as const).flatMap((k) => s.alerts_by_severity.filter((r) => r.severity === k)).map((r) => ({ label: r.severity[0].toUpperCase() + r.severity.slice(1), value: r.alerts }))} /></Panel>
        <Panel title="Alerts by status"><Bars head="Alerts" data={s.alerts_by_status.map((r) => ({ label: STATUS[r.status], value: r.alerts }))} /></Panel>
      </div>}
      <Panel title="What the alerts look like" sub={mongo.data ? `Calculated by MongoDB from ${count(mongo.data.documents)} detection logs.` : undefined}>
        <LoadState q={mongo} />
        {mongo.data && <Table label="Alert analytics by rule" rows={mongo.data.by_rule} id={(r) => r.rule} empty="No detection logs yet. The background worker writes them." columns={[
          { head: 'Rule', cell: (r) => ruleName(r.rule) },
          { head: 'Alerts', num: true, cell: (r) => count(r.alerts) },
          { head: 'Average amount (INR)', num: true, cell: (r) => r.avg_amount === null ? '-' : money(r.avg_amount) },
          { head: 'Times the usual amount', num: true, cell: (r) => r.avg_amount_to_avg_ratio?.toFixed(1) ?? '-' },
          { head: 'Most transfers in 10 min', num: true, cell: (r) => r.max_transfers_last_10min ?? '-' },
          { head: 'Confirmed fraud', num: true, cell: (r) => count(r.confirmed_fraud) },
        ]} />}
      </Panel>
    </>
  )
}
