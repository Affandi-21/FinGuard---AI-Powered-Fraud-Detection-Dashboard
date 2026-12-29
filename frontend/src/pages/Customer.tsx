import { useEffect, useState } from 'react'
import { api, useApi, type Account, type Page, type Txn } from '../api'
import { money } from '../format'
import { ActionForm, Dialog, Field, LoadState, Notice, PageHead, Select, send } from '../ui'

export function Accounts() {
  const q = useApi<Account[]>('/accounts', {}, 10000)
  return (
    <>
      <PageHead title="My accounts"><a className="button primary" href="#/transfer">Make a transfer</a></PageHead>
      <LoadState q={q} />
      <div className="account-cards">{q.data?.map((a) => (
        <section className="panel" key={a.account_id}>
          <h2>Account ACC-{a.account_id}</h2>
          <p className="balance">{a.currency} {money(a.balance)}</p>
          {a.status !== 'active' && <Notice kind="error">This account is {a.status}. Contact the bank.</Notice>}
          <a href={`#/transactions?account=${a.account_id}`}>See transactions</a>
        </section>
      ))}</div>
      {q.data?.length === 0 && <p className="quiet">You have no accounts yet.</p>}
    </>
  )
}

const CITIES = ['Mumbai', 'Delhi', 'Bengaluru', 'Hyderabad', 'Chennai', 'Kolkata', 'Pune', 'Ahmedabad', 'Jaipur', 'Lucknow', 'Chandigarh', 'Kochi', 'Dubai', 'Singapore', 'London']
type Result = { txn_id: number; new_balance: number }

export function Transfer() {
  const accounts = useApi<Account[]>('/accounts')
  const [v, setV] = useState({ from: '', to: '', amount: '', city: 'Mumbai', device: 'WEB-1' })
  const [confirm, setConfirm] = useState(false)
  const [done, setDone] = useState('')
  const set = (k: keyof typeof v) => (value: string) => { setDone(''); setV((old) => ({ ...old, [k]: value })) }
  const from = v.from || String(accounts.data?.find((a) => a.status === 'active')?.account_id ?? '')

  // A real bank app reads the place and the device by itself. Here they start as the ones last used on the account.
  useEffect(() => {
    if (!from) return
    let current = true
    api<Page<Txn>>('GET', '/transactions', { params: { account_id: from, limit: 50 } }).then((p) => {
      const last = p.items.find((t) => t.city && t.device_id)
      if (current && last) setV((old) => ({ ...old, city: last.city!, device: last.device_id! }))
    }).catch(() => {})
    return () => { current = false }
  }, [from])

  const transfer = (changes: object = {}) => send<Result>('POST', '/transfer', { from_account: Number(from), to_account: Number(v.to), amount: v.amount, city: v.city, device_id: v.device, ...changes })
  const pay = async () => {
    const r = await transfer()
    setConfirm(false)
    setV((old) => ({ ...old, amount: '' }))
    setDone(`Sent. Transaction ${r.txn_id}. Your new balance is INR ${money(r.new_balance)}.`)
    accounts.reload()
  }
  return (
    <>
      <PageHead title="Make a transfer" />
      <LoadState q={accounts} />
      {accounts.data && !from && <Notice>You have no active account to send money from.</Notice>}
      {accounts.data && from && <div className="narrow">
        {done && <Notice kind="success">{done}</Notice>}
        <section className="panel">
          <ActionForm submit="Continue" action={async () => { if (v.to === from) throw new Error('Choose a different account to send to.'); setDone(''); setConfirm(true) }}>
            <Select label="From" value={from} onChange={set('from')} options={accounts.data.filter((a) => a.status === 'active').map((a) => [String(a.account_id), `ACC-${a.account_id} (INR ${money(a.balance)})`])} />
            <Field label="To account number" hint="Digits only, for example 12.">{(id) => <input id={id} required inputMode="numeric" value={v.to} onChange={(e) => set('to')(e.target.value.replace(/\D/g, '').slice(0, 9))} />}</Field>
            <Field label="Amount (INR)">{(id) => <input id={id} type="number" required min="0.01" step="0.01" value={v.amount} onChange={(e) => set('amount')(e.target.value)} />}</Field>
            <div className="pair">
              <Select label="City" value={v.city} onChange={set('city')} options={[...new Set([...CITIES, v.city])].map((c) => [c, c])} />
              <Field label="Device">{(id) => <input id={id} required maxLength={30} value={v.device} onChange={(e) => set('device')(e.target.value)} />}</Field>
            </div>
          </ActionForm>
        </section>
        <DemoTools ready={Boolean(v.to) && v.to !== from} account={from} transfer={transfer} onSent={accounts.reload} />
      </div>}
      {confirm && <Dialog title="Send this transfer?" onClose={() => setConfirm(false)}>
        <ActionForm submit="Send money" action={pay} onCancel={() => setConfirm(false)}>
          <dl className="facts"><dt>From</dt><dd>ACC-{from}</dd><dt>To</dt><dd>ACC-{v.to}</dd><dt>Amount</dt><dd>INR {money(v.amount)}</dd></dl>
        </ActionForm>
      </Dialog>}
    </>
  )
}

/** For the presentation: real transfers that trigger one fraud rule each. */
function DemoTools({ ready, account, transfer, onSent }: { ready: boolean; account: string; transfer: (c: object) => Promise<Result>; onSent: () => void }) {
  const [state, setState] = useState<{ busy?: boolean; text?: string; bad?: boolean }>({})
  const run = (job: () => Promise<string>) => async () => {
    setState({ busy: true })
    try { setState({ text: await job() }) } catch (e) { setState({ text: (e as Error).message, bad: true }) }
    onSent()
  }
  const rapid = run(async () => { for (let i = 0; i < 7; i++) await transfer({ amount: '10.00' }); return 'Seven transfers sent. Rapid transfers should flag the 6th and 7th.' })
  const large = run(async () => {
    const sum: Txn[] = []
    let total = 1
    while (sum.length < total && sum.length < 5000) {
      const p = await api<Page<Txn>>('GET', '/transactions', { params: { account_id: account, limit: 500, offset: sum.length } })
      total = p.total; sum.push(...p.items)
      if (!p.items.length) break
    }
    if (sum.length < 5) throw new Error('The account needs at least 5 earlier transactions for this rule.')
    const amount = ((4 * sum.reduce((s, t) => s + Number(t.amount), 0)) / sum.length).toFixed(2)
    await transfer({ amount })
    return `INR ${money(amount)} sent, four times the account's average. Unusual amount should flag it.`
  })
  const city = run(async () => { await transfer({ amount: '50.00', city: 'Moscow', device_id: `D-${Date.now() % 100000}` }); return 'Sent from Moscow on an unknown device. New city or device should flag it.' })
  return (
    <details className="panel"><summary>Demo tools: trigger a fraud rule</summary>
      <p className="quiet">These send real transfers to the account number above. Then look at the alerts as an analyst.</p>
      <div className="form-actions">
        <button disabled={!ready || state.busy} onClick={rapid}>7 rapid transfers</button>
        <button disabled={!ready || state.busy} onClick={large}>Unusually large amount</button>
        <button disabled={!ready || state.busy} onClick={city}>New city and device</button>
      </div>
      {!ready && <p className="quiet">Enter an account number to send to first.</p>}
      {state.text && <Notice kind={state.bad ? 'error' : 'success'}>{state.text}</Notice>}
    </details>
  )
}
