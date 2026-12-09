import { lazy, Suspense, useState } from 'react'
import './App.css'
import { api, loadSession, saveSession, type Role, type Session } from './api'
import { CaseList } from './views/CaseList'
import { CaseView } from './views/CaseView'
import { MappingReview } from './views/MappingReview'

// The grid library is large; load it only when someone opens the exception review.
const ExceptionGrid = lazy(() => import('./views/ExceptionGrid').then((m) => ({ default: m.ExceptionGrid })))

export type View =
  | { name: 'cases' }
  | { name: 'case'; caseId: string }
  | { name: 'mapping'; caseId: string; fileId: string }
  | { name: 'rows'; caseId: string; fileId: string }

const ROLES: { role: Role; hint: string }[] = [
  { role: 'ClientOps', hint: 'creates cases, uploads files' },
  { role: 'Analyst', hint: 'reviews mappings and exceptions' },
  { role: 'Lead', hint: 'approves mappings and go-live' },
  { role: 'Auditor', hint: 'read-only, audit log' },
]

export default function App() {
  const [session, setSession] = useState<Session | null>(loadSession())
  const [view, setView] = useState<View>({ name: 'cases' })

  const signOut = () => {
    saveSession(null)
    setSession(null)
  }

  return (
    <div className="app">
      <header className="top">
        <button type="button" className="brand" onClick={() => setView({ name: 'cases' })}>
          Client Onboarding Agent
        </button>
        {session && (
          <div className="who">
            <span>
              {session.user} · <strong>{session.role}</strong>
            </span>
            <button type="button" className="link" onClick={signOut}>
              Switch user
            </button>
          </div>
        )}
      </header>
      <main className="shell">
        {!session ? (
          <SignIn
            onSignedIn={(s) => {
              saveSession(s)
              setSession(s)
            }}
          />
        ) : view.name === 'cases' ? (
          <CaseList session={session} go={setView} />
        ) : view.name === 'case' ? (
          <CaseView key={view.caseId} session={session} caseId={view.caseId} go={setView} />
        ) : view.name === 'mapping' ? (
          <MappingReview session={session} caseId={view.caseId} fileId={view.fileId} go={setView} />
        ) : (
          <Suspense fallback={<p className="muted">Loading grid…</p>}>
            <ExceptionGrid session={session} caseId={view.caseId} fileId={view.fileId} go={setView} />
          </Suspense>
        )}
      </main>
    </div>
  )
}

function SignIn({ onSignedIn }: { onSignedIn: (s: Session) => void }) {
  const [user, setUser] = useState('')
  const [role, setRole] = useState<Role>('Analyst')
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    try {
      onSignedIn(await api.signIn(user.trim(), role))
    } catch (err) {
      setError((err as Error).message)
    }
  }

  return (
    <section className="card narrow">
      <h1>Sign in</h1>
      <p className="muted">
        Development sign-in: pick any name and a role. Production uses Entra ID. Sign in under different names to see
        maker-checker at work.
      </p>
      <form onSubmit={submit} className="stack">
        <label>
          Name
          <input
            value={user}
            onChange={(e) => setUser(e.target.value)}
            placeholder="e.g. ana"
            required
            pattern="[A-Za-z0-9._@\-]+"
          />
        </label>
        <fieldset className="roles">
          <legend>Role</legend>
          {ROLES.map((r) => (
            <label key={r.role} className="radio">
              <input type="radio" name="role" checked={role === r.role} onChange={() => setRole(r.role)} />
              <span>
                <strong>{r.role}</strong> <span className="muted">{r.hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <button type="submit" className="primary">
          Sign in
        </button>
        {error && <p className="err">{error}</p>}
      </form>
    </section>
  )
}
