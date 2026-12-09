import { useState } from 'react'
import type { View } from '../App'
import { api, can, type Session } from '../api'
import { ErrorNote, Status } from './common'
import { useLoad, when } from './lib'

export function CaseList({ session, go }: { session: Session; go: (v: View) => void }) {
  const { data: cases, error, setError } = useLoad(() => api.cases(), [])
  const [clientRef, setClientRef] = useState('')
  const [custodian, setCustodian] = useState('')

  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      const r = await api.createCase(clientRef.trim(), custodian.trim())
      go({ name: 'case', caseId: r.case_id })
    } catch (err) {
      setError((err as Error).message)
    }
  }

  return (
    <>
      <h1>Onboarding cases</h1>
      {can.upload(session.role) && (
        <form className="card row-form" onSubmit={create}>
          <label>
            Client reference
            <input value={clientRef} onChange={(e) => setClientRef(e.target.value)} placeholder="PENSION-001" required />
          </label>
          <label>
            Prior custodian
            <input value={custodian} onChange={(e) => setCustodian(e.target.value)} placeholder="Custodian A" required />
          </label>
          <button type="submit" className="primary">
            New case
          </button>
        </form>
      )}
      <ErrorNote error={error} />
      {cases && cases.length === 0 && <p className="muted">No cases yet.</p>}
      {cases && cases.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Client</th>
              <th>Prior custodian</th>
              <th>Files</th>
              <th>Status</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {cases.map((c) => (
              <tr key={c.id} className="clickable" onClick={() => go({ name: 'case', caseId: c.id })}>
                <td>
                  <button type="button" className="link">
                    {c.client_ref}
                  </button>
                </td>
                <td>{c.prior_custodian}</td>
                <td>{c.file_count}</td>
                <td>
                  <Status value={c.status} />
                </td>
                <td className="muted">
                  {when(c.created_at)} by {c.created_by}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
