import { useState } from 'react'
import { api, type Session } from '../api'
import { ActionForm, Field, Notice, PasswordInput } from '../ui'

const DEMO = [['Admin', 'admin@finguard.com', 'Admin@123'], ['Analyst', 'priya@finguard.com', 'Analyst@123'], ['Customer', 'customer@finguard.com', 'Customer@123']]

export function Login({ message, onLogin }: { message: string; onLogin: (s: Session) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const login = async () => {
    const r = await api<Session & { access_token: string }>('POST', '/login', { body: { email, password } })
    onLogin({ token: r.access_token, user_id: r.user_id, full_name: r.full_name, role: r.role })
  }
  return (
    <main className="login">
      <div className="login-card">
        <p className="brand big">FinGuard</p>
        <h1>Fraud Detection Dashboard</h1>
        {message && <Notice>{message}</Notice>}
        <ActionForm submit="Log in" action={login}>
          <Field label="Email">{(id) => <input id={id} type="email" required autoFocus autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
          <Field label="Password">{(id) => <PasswordInput id={id} value={password} onChange={setPassword} autoComplete="current-password" />}</Field>
        </ActionForm>
        <p className="quiet">New customers are registered by the bank's administrator.</p>
        <details><summary>Demo accounts</summary>
          <ul className="demo">{DEMO.map(([role, mail, pw]) => (
            <li key={role}><button type="button" onClick={() => { setEmail(mail); setPassword(pw) }}>Use {role.toLowerCase()}</button><span>{mail}</span></li>
          ))}</ul>
        </details>
      </div>
    </main>
  )
}
