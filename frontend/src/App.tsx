import { useEffect, useState } from 'react'
import './App.css'

type Health = { status: string; env: string; llm: string }

export default function App() {
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetch('/api/v1/health')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setHealth)
      .catch((e: Error) => setError(e.message))
  }, [])

  return (
    <main className="shell">
      <h1>Client Onboarding Agent</h1>
      <p className="sub">Custodian files in, validated standard-format data out.</p>
      <section className="status" aria-live="polite">
        {health && (
          <p>
            API is <strong>{health.status}</strong> · env {health.env} · LLM {health.llm}
          </p>
        )}
        {error && <p className="err">API not reachable: {error}</p>}
        {!health && !error && <p>Checking API…</p>}
      </section>
    </main>
  )
}
