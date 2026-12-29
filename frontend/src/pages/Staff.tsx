import { useState } from 'react'
import { useApi, type Page, type Rule } from '../api'
import { Bars, Panel } from '../charts'
import { count, ruleName, time } from '../format'
import { useFilters } from '../router'
import { ActionForm, Field, LoadState, Notice, PageHead, Pager, SearchField, send, Table } from '../ui'

// ------------------------------------------------------------------ fraud rules
const MEANING: Record<string, [string, string]> = {
  RAPID_TRANSFERS: ['More than this many transfers out of one account within 10 minutes.', 'transfers'],
  UNUSUAL_AMOUNT: ["Amount above this many times the account's earlier average. Needs 5 earlier transactions.", 'times the average'],
  NEW_CITY_OR_DEVICE: ['City or device not used by the account in this many days. Needs 5 earlier transactions.', 'days'],
  DEPOSIT_THEN_DRAIN: ['At least this share of a deposit of INR 10,000 or more leaves within 30 minutes.', '% of the deposit'],
}

export function Rules({ admin }: { admin: boolean }) {
  const q = useApi<Rule[]>('/rules')
  const [saved, setSaved] = useState('')
  return (
    <>
      <PageHead title="Fraud rules" sub={admin ? 'A change applies to new transactions at once and is written to the audit log.' : 'Only an admin can change rules.'} />
      {saved && <Notice kind="success">{saved}</Notice>}
      <LoadState q={q} />
      <div className="rules">{q.data?.map((r) => (
        <section className="panel" key={r.rule_id}>
          <h2>{ruleName(r.rule_name)}</h2>
          <p>{MEANING[r.rule_name][0]}</p>
          {admin ? <RuleForm key={`${r.threshold}${r.is_active}`} rule={r} onSaved={() => { setSaved(`${ruleName(r.rule_name)} saved.`); q.reload() }} />
            : <p className="rule-value"><b>{r.threshold}</b> {MEANING[r.rule_name][1]}{r.is_active ? '' : '. Switched off'}</p>}
        </section>
      ))}</div>
    </>
  )
}

function RuleForm({ rule, onSaved }: { rule: Rule; onSaved: () => void }) {
  const [value, setValue] = useState(String(rule.threshold))
  const [active, setActive] = useState(rule.is_active)
  return (
    <ActionForm submit="Save rule" action={async () => { await send('PUT', `/rules/${rule.rule_id}`, { threshold: Number(value), is_active: active }); onSaved() }}>
      <Field label={`Threshold (${MEANING[rule.rule_name][1]})`} hint={`From ${rule.min} to ${rule.max}`}>{(id) =>
        <input id={id} type="number" required min={rule.min} max={rule.max} step={rule.whole ? 1 : 'any'} value={value} onChange={(e) => setValue(e.target.value)} />}</Field>
      <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Rule is switched on</label>
    </ActionForm>
  )
}

// ------------------------------------------------------------------ ML models
type Metrics = { trained_here?: boolean; label: string; precision: number; recall: number; f1: number; pr_auc: number; true_positives: number; false_positives: number; false_negatives: number }
type Run = { trained_at?: string; version: string; train_rows: number; test_rows: number; test_fraud: number; models: Record<string, Metrics> }
const COLORS: Record<string, string> = { isolation_forest: 'var(--series-1)', random_forest: 'var(--series-2)', xgboost: 'var(--series-3)' }
const pct = (v: number) => `${(v * 100).toFixed(1)}%`

export function Models() {
  const q = useApi<{ synthetic: Run | null; kaggle_ulb: Run | null }>('/models')
  return (
    <>
      <PageHead title="ML models" sub="How well each model finds fraud in transactions it was not trained on." />
      <LoadState q={q} />
      {q.data && <>
        <RunPanel title="Kaggle credit card benchmark" run={q.data.kaggle_ulb} missing="Not run yet: python app/ml/kaggle_benchmark.py"
          note="Real, anonymised card payments. This is the fairer comparison of the three models." />
        <RunPanel title="FinGuard's own transactions" run={q.data.synthetic} missing="Not tested on your data yet: python app/ml/train.py"
          note="Synthetic data whose fraud cases follow rules R1 to R4, so the two models that learn from labels have an easier task than in real life." />
        <Panel title="How to read this">
          <dl className="facts wide">
            <dt>Recall</dt><dd>Of all fraudulent transactions, the share the model caught.</dd>
            <dt>Precision</dt><dd>Of all transactions the model flagged, the share that really were fraud.</dd>
            <dt>F1</dt><dd>One number that is high only when both are high.</dd>
            <dt>Isolation Forest</dt><dd>Learns without fraud labels and always flags about 2% of transactions, so most of its flags are false alarms. It raises the live model alerts, with low or medium severity.</dd>
            <dt>Random Forest, XGBoost</dt><dd>Learn from labelled fraud. Their scores appear on each alert for comparison.</dd>
          </dl>
        </Panel>
      </>}
    </>
  )
}

function RunPanel({ title, run, note, missing }: { title: string; run: Run | null; note: string; missing: string }) {
  if (!run) return <Panel title={title}><p className="quiet">{missing}</p></Panel>
  const models = Object.entries(run.models)
  return (
    <Panel title={title} sub={note}>
      <div className="three">{(['recall', 'precision', 'f1'] as const).map((m) => (
        <div key={m}><h3>{m === 'f1' ? 'F1' : m[0].toUpperCase() + m.slice(1)}</h3>
          <Bars head={m} max={1} format={pct} color={(k) => COLORS[k]} data={models.map(([key, v]) => ({ key, label: v.label, value: v[m] }))} /></div>
      ))}</div>
      <Table label={title} rows={models} id={(m) => m[0]} columns={[
        { head: 'Model', cell: ([, m]) => m.label }, { head: 'Fraud caught', num: true, cell: ([, m]) => count(m.true_positives) },
        { head: 'Fraud missed', num: true, cell: ([, m]) => count(m.false_negatives) }, { head: 'False alarms', num: true, cell: ([, m]) => count(m.false_positives) },
      ]} />
      <p className="quiet">Tested on {count(run.test_rows)} transactions, {count(run.test_fraud)} of them fraudulent. {models.some(([, m]) => m.trained_here === false)
        ? `Delivered with the project already trained: ${models.filter(([, m]) => m.trained_here === false).map(([, m]) => m.label).join(', ')}. None of the models has seen the test accounts.`
        : `Trained on ${count(run.train_rows)} others.`}</p>
    </Panel>
  )
}

// ------------------------------------------------------------------ simulated e-mails
type Email = { alert_id: number; sent_at: string; to: string[]; subject: string; body: string }

export function Emails() {
  const f = useFilters('emails')
  const q = useApi<Page<Email>>('/logs/emails', { limit: 20, offset: (f.page - 1) * 20 }, 5000)
  return (
    <>
      <PageHead title="Email alerts" sub="Simulation: these messages are written for every new high-severity alert, but never sent." />
      <LoadState q={q} />
      {q.data?.items.length === 0 && <p className="quiet empty">No emails yet. One appears when a new transaction raises a high-severity alert.</p>}
      <div className="mails">{q.data?.items.map((m) => (
        <details key={m.alert_id} className="panel">
          <summary><b>{m.subject}</b><span>{time(m.sent_at, true)}</span></summary>
          <p className="quiet">To: {m.to.join(', ')}</p><pre>{m.body}</pre><a href={`#/alerts/${m.alert_id}`}>Open alert A-{m.alert_id}</a>
        </details>
      ))}</div>
      {q.data && <Pager page={f.page} size={20} total={q.data.total} onPage={(p) => f.set('page', String(p))} />}
    </>
  )
}

// ------------------------------------------------------------------ audit log
type Entry = { log_id: number; user_id: number | null; full_name: string | null; action: string; log_time: string }

export function Audit() {
  const f = useFilters('audit')
  const q = useApi<Page<Entry>>('/audit', { contains: f.get('text'), limit: 50, offset: (f.page - 1) * 50 })
  return (
    <>
      <PageHead title="Audit log" sub="Logins, transfers, alert reviews, rule changes and customer management." />
      <div className="filters"><SearchField label="Search actions" value={f.get('text')} onChange={(v) => f.set('text', v)} /></div>
      <LoadState q={q} />
      {q.data && <><Table label="Audit log" rows={q.data.items} id={(e) => e.log_id} empty="No entries match." columns={[
        { head: 'Time', cell: (e) => <span className="nowrap">{time(e.log_time, true)}</span> }, { head: 'User', cell: (e) => e.full_name ?? 'Nobody signed in' }, { head: 'Action', cell: (e) => e.action },
      ]} /><Pager page={f.page} size={50} total={q.data.total} onPage={(p) => f.set('page', String(p))} /></>}
    </>
  )
}
