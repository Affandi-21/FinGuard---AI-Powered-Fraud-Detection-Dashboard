import { useState } from 'react'
import { useApi, type Customer, type Page } from '../api'
import { money, time } from '../format'
import { useFilters } from '../router'
import { ActionForm, Dialog, Field, LoadState, Notice, PageHead, Pager, PasswordInput, SearchField, send, Table } from '../ui'

const SIZE = 25
const PASSWORD_HINT = 'At least 8 characters, with a letter and a digit.'

function suggestPassword() {
  const letters = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ', digits = '23456789'
  const pick = (set: string, n: number) => Array.from(crypto.getRandomValues(new Uint32Array(n)), (v) => set[v % set.length]).join('')
  return `${pick(letters, 4)}-${pick(digits, 4)}-${pick(letters, 4)}`
}

type Open = { kind: 'new' } | { kind: 'password'; customer: Customer } | { kind: 'status'; customer: Customer; account: Customer['accounts'][number] }

export function Customers() {
  const f = useFilters('customers')
  const q = useApi<Page<Customer>>('/customers', { search: f.get('search'), limit: SIZE, offset: (f.page - 1) * SIZE })
  const [open, setOpen] = useState<Open | null>(null)
  const [done, setDone] = useState('')
  const close = () => setOpen(null)
  const finish = (message: string) => { setDone(message); close(); q.reload() }
  return (
    <>
      <PageHead title="Customers" sub="Only an admin can sign up customers and manage their accounts.">
        <button className="primary" onClick={() => { setDone(''); setOpen({ kind: 'new' }) }}>Sign up a customer</button>
      </PageHead>
      {done && <Notice kind="success">{done}</Notice>}
      <div className="filters"><SearchField label="Search name or email" value={f.get('search')} onChange={(v) => f.set('search', v)} /></div>
      <LoadState q={q} />
      {q.data && <><Table label="Customers" rows={q.data.items} id={(c) => c.user_id} empty="No customers match." columns={[
        { head: 'Customer', cell: (c) => <>{c.full_name}<small>{c.email}</small></> },
        { head: 'Customer since', cell: (c) => <span className="nowrap">{time(c.created_at).slice(0, 10)}</span> },
        { head: 'Accounts', cell: (c) => <ul className="accounts">{c.accounts.map((a) => (
          <li key={a.account_id}><span>ACC-{a.account_id}</span><span className="num">{a.currency} {money(a.balance)}</span>
            {a.status === 'closed' ? <span>Closed</span> : <><span className={a.status === 'frozen' ? 'frozen' : ''}>{a.status === 'frozen' ? '✕ Frozen' : 'Active'}</span>
              <button className="link" onClick={() => setOpen({ kind: 'status', customer: c, account: a })} aria-label={`${a.status === 'frozen' ? 'Reactivate' : 'Freeze'} account ${a.account_id}`}>{a.status === 'frozen' ? 'Reactivate' : 'Freeze'}</button></>}
          </li>))}</ul> },
        { head: '', cell: (c) => <button onClick={() => setOpen({ kind: 'password', customer: c })} aria-label={`Reset password of ${c.full_name}`}>Reset password</button> },
      ]} /><Pager page={f.page} size={SIZE} total={q.data.total} onPage={(p) => f.set('page', String(p))} /></>}
      {open?.kind === 'new' && <SignUp onClose={close} onDone={finish} />}
      {open?.kind === 'password' && <Reset customer={open.customer} onClose={close} onDone={finish} />}
      {open?.kind === 'status' && <Freeze {...open} onClose={close} onDone={finish} />}
    </>
  )
}

type Props = { onClose: () => void; onDone: (message: string) => void }

function SignUp({ onClose, onDone }: Props) {
  const [v, setV] = useState({ full_name: '', email: '', password: suggestPassword(), opening_balance: '0' })
  const set = (k: keyof typeof v) => (value: string) => setV((old) => ({ ...old, [k]: value }))
  const save = async () => {
    const r = await send<{ account_id: number; email: string }>('POST', '/customers', { ...v, opening_balance: v.opening_balance || '0' })
    onDone(`${v.full_name.trim()} is signed up with account ACC-${r.account_id}. They can log in with ${r.email} and the temporary password ${v.password}`)
  }
  return (
    <Dialog title="Sign up a customer" onClose={onClose}>
      <ActionForm submit="Sign up customer" action={save} onCancel={onClose}>
        <Field label="Full name">{(id) => <input id={id} required minLength={2} maxLength={100} autoComplete="off" value={v.full_name} onChange={(e) => set('full_name')(e.target.value)} />}</Field>
        <Field label="Email" hint="The customer logs in with this address.">{(id) => <input id={id} type="email" required maxLength={120} autoComplete="off" value={v.email} onChange={(e) => set('email')(e.target.value)} />}</Field>
        <Field label="Temporary password" hint={PASSWORD_HINT}>{(id) => <input id={id} required minLength={8} maxLength={72} autoComplete="off" value={v.password} onChange={(e) => set('password')(e.target.value)} />}</Field>
        <Field label="Opening balance (INR)" hint="Recorded as the first deposit.">{(id) => <input id={id} type="number" min={0} max={999999999999} step="0.01" value={v.opening_balance} onChange={(e) => set('opening_balance')(e.target.value)} />}</Field>
      </ActionForm>
    </Dialog>
  )
}

function Reset({ customer, onClose, onDone }: Props & { customer: Customer }) {
  const [password, setPassword] = useState(suggestPassword)
  return (
    <Dialog title={`Reset password of ${customer.full_name}`} onClose={onClose}>
      <ActionForm submit="Reset password" onCancel={onClose} action={async () => {
        await send('POST', `/customers/${customer.user_id}/password`, { password })
        onDone(`The new temporary password of ${customer.full_name} is ${password}`)
      }}>
        <p>The old password stops working at once.</p>
        <Field label="New temporary password" hint={PASSWORD_HINT}>{(id) => <input id={id} required minLength={8} maxLength={72} autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
      </ActionForm>
    </Dialog>
  )
}

function Freeze({ customer, account, onClose, onDone }: Props & { customer: Customer; account: Customer['accounts'][number] }) {
  const freeze = account.status !== 'frozen'
  return (
    <Dialog title={`${freeze ? 'Freeze' : 'Reactivate'} account ACC-${account.account_id}?`} onClose={onClose}>
      <ActionForm submit={freeze ? 'Freeze account' : 'Reactivate account'} danger={freeze} onCancel={onClose} action={async () => {
        await send('PATCH', `/accounts/${account.account_id}`, { status: freeze ? 'frozen' : 'active' })
        onDone(`Account ACC-${account.account_id} is ${freeze ? 'frozen' : 'active again'}.`)
      }}>
        <p>{freeze ? `${customer.full_name} will not be able to send or receive money with this account until you reactivate it.` : `${customer.full_name} will be able to send and receive money again.`}</p>
      </ActionForm>
    </Dialog>
  )
}

export function ChangePassword({ onClose, onDone }: Props) {
  const [current, setCurrent] = useState(''), [next, setNext] = useState(''), [repeat, setRepeat] = useState('')
  return (
    <Dialog title="Change password" onClose={onClose}>
      <ActionForm submit="Change password" onCancel={onClose} action={async () => {
        if (next !== repeat) throw new Error('The two new passwords are not the same.')
        await send('POST', '/me/password', { current_password: current, new_password: next })
        onDone('Your password is changed.')
      }}>
        <Field label="Current password">{(id) => <PasswordInput id={id} value={current} onChange={setCurrent} autoComplete="current-password" />}</Field>
        <Field label="New password" hint={PASSWORD_HINT}>{(id) => <PasswordInput id={id} value={next} onChange={setNext} autoComplete="new-password" />}</Field>
        <Field label="Repeat new password">{(id) => <PasswordInput id={id} value={repeat} onChange={setRepeat} autoComplete="new-password" />}</Field>
      </ActionForm>
    </Dialog>
  )
}
