import '@fontsource-variable/public-sans'
import './style.css'
import { StrictMode, useEffect, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { readSession, saveSession, setExpiredHandler, type Role, type Session } from './api'
import { AlertDetail, Alerts } from './pages/Alerts'
import { Accounts, Transfer } from './pages/Customer'
import { ChangePassword, Customers } from './pages/Customers'
import { Login } from './pages/Login'
import { Overview } from './pages/Overview'
import { Audit, Emails, Models, Rules } from './pages/Staff'
import { Transactions } from './pages/Transactions'
import { go, useRoute } from './router'
import { Notice } from './ui'

const PAGES: { path: string; name: string; roles: Role[]; view: (role: Role) => ReactNode }[] = [
  { path: 'overview', name: 'Overview', roles: ['analyst', 'admin'], view: () => <Overview /> },
  { path: 'alerts', name: 'Alerts', roles: ['analyst', 'admin'], view: () => <Alerts /> },
  { path: 'accounts', name: 'My accounts', roles: ['customer'], view: () => <Accounts /> },
  { path: 'transfer', name: 'Make a transfer', roles: ['customer'], view: () => <Transfer /> },
  { path: 'transactions', name: 'Transactions', roles: ['customer', 'analyst', 'admin'], view: (r) => <Transactions customer={r === 'customer'} /> },
  { path: 'rules', name: 'Fraud rules', roles: ['analyst', 'admin'], view: (r) => <Rules admin={r === 'admin'} /> },
  { path: 'models', name: 'ML models', roles: ['analyst', 'admin'], view: () => <Models /> },
  { path: 'emails', name: 'Email alerts', roles: ['analyst', 'admin'], view: () => <Emails /> },
  { path: 'customers', name: 'Customers', roles: ['admin'], view: () => <Customers /> },
  { path: 'audit', name: 'Audit log', roles: ['admin'], view: () => <Audit /> },
]

function App() {
  const [session, setSession] = useState<Session | null>(readSession)
  const [message, setMessage] = useState('')
  const [password, setPassword] = useState(false)
  const [notice, setNotice] = useState('')
  const { parts } = useRoute()
  const leave = (text: string) => { saveSession(null); setSession(null); setPassword(false); setNotice(''); setMessage(text) }
  useEffect(() => setExpiredHandler(() => leave('Your session has ended. Log in again.')), [])
  const allowed = session ? PAGES.filter((p) => p.roles.includes(session.role)) : []
  const page = allowed.find((p) => p.path === parts[0]) ?? allowed[0]
  useEffect(() => { document.title = page ? `${page.name} - FinGuard` : 'FinGuard - Fraud Detection'; scrollTo(0, 0); setNotice('') }, [page, parts[1]])

  if (!session) return <Login message={message} onLogin={(s) => { saveSession(s); setMessage(''); setSession(s); go(PAGES.find((p) => p.roles.includes(s.role))!.path) }} />
  return (
    <div className="shell">
      <aside>
        <p className="brand">FinGuard</p>
        <nav aria-label="Main">{allowed.map((p) => <a key={p.path} href={`#/${p.path}`} aria-current={p === page ? 'page' : undefined}>{p.name}</a>)}</nav>
        <div className="who">
          <b>{session.full_name}</b><span>{session.role[0].toUpperCase() + session.role.slice(1)}</span>
          <button className="link" onClick={() => setPassword(true)}>Change password</button>
          <button className="link" onClick={() => leave('')}>Log out</button>
        </div>
      </aside>
      <main key={page.path + (parts[1] ?? '')}>
        {notice && <Notice kind="success">{notice}</Notice>}
        {page.path === 'alerts' && /^\d+$/.test(parts[1] ?? '') ? <AlertDetail id={parts[1]} /> : page.view(session.role)}
      </main>
      {password && <ChangePassword onClose={() => setPassword(false)} onDone={(t) => { setPassword(false); setNotice(t) }} />}
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
