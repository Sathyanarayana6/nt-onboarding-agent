import { useEffect, useRef, useState } from 'react'
import type { View } from '../App'
import { api, can, type AuditEvent, type Session } from '../api'
import { Back, ErrorNote, Status } from './common'
import { useLoad, when } from './lib'

// Files in these states are waiting for the worker; the page polls until they settle.
const BUSY = new Set(['RECEIVED', 'PROFILED', 'MAPPING_APPROVED'])

export function CaseView({ session, caseId, go }: { session: Session; caseId: string; go: (v: View) => void }) {
  const { data: c, error, setError, reload } = useLoad(() => api.getCase(caseId), [caseId])
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const role = session.role

  // Poll while the worker has something to do: a file in flight, or an approved case exporting.
  const working = (c?.files.some((f) => BUSY.has(f.status)) || c?.status === 'APPROVED') ?? false
  useEffect(() => {
    if (!working) return
    const t = setInterval(() => void reload(), 2000)
    return () => clearInterval(t)
  }, [working, reload])

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await action()
      await reload()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const upload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) void run(() => api.upload(caseId, file))
    e.target.value = ''
  }

  if (!c) return <ErrorNote error={error} />
  const open = c.status === 'OPEN'

  return (
    <>
      <Back onClick={() => go({ name: 'cases' })} label="All cases" />
      <div className="title-row">
        <h1>{c.client_ref}</h1>
        <Status value={c.status} />
      </div>
      <p className="muted">
        From {c.prior_custodian} · created {when(c.created_at)} by {c.created_by}
        {c.submitted_by && ` · submitted by ${c.submitted_by}`}
      </p>
      <ErrorNote error={error} />

      <section className="card">
        <div className="title-row">
          <h2>Files</h2>
          {open && can.upload(role) && (
            <>
              <input ref={fileInput} type="file" accept=".csv,.xlsx,.txt" hidden onChange={upload} />
              <button type="button" disabled={busy} onClick={() => fileInput.current?.click()}>
                Upload file
              </button>
            </>
          )}
        </div>
        {c.files.length === 0 ? (
          <p className="muted">No files yet. Upload a custodian export (CSV or XLSX).</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>File</th>
                <th>Rows</th>
                <th>Status</th>
                <th>Exceptions</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {c.files.map((f) => (
                <tr key={f.id}>
                  <td>{f.filename}</td>
                  <td>{f.row_count ?? '…'}</td>
                  <td>
                    <Status value={f.status} />
                    {BUSY.has(f.status) && <span className="muted"> working…</span>}
                    {f.mapping_reused && (
                      <div className="small muted" title="An approved mapping for this file layout already existed">
                        Reused approved mapping v{f.mapping_version}, no model call
                      </div>
                    )}
                  </td>
                  <td>
                    {f.rows ? (
                      <span>
                        <span className={f.rows.open_errors ? 'pill error' : 'pill'}>
                          {f.rows.open_errors} errors open
                        </span>{' '}
                        <span className={f.rows.open_warnings ? 'pill warn' : 'pill'}>
                          {f.rows.open_warnings} warnings open
                        </span>{' '}
                        <span className="muted">{f.rows.ok} OK</span>
                      </span>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td className="actions">
                    {f.status !== 'RECEIVED' && f.status !== 'PROFILED' && (
                      <button type="button" onClick={() => go({ name: 'mapping', caseId, fileId: f.id })}>
                        Mapping
                      </button>
                    )}
                    {f.rows && (
                      <button type="button" onClick={() => go({ name: 'rows', caseId, fileId: f.id })}>
                        Review rows
                      </button>
                    )}
                    {f.export_sha256 && (
                      <>
                        <button type="button" className="primary" onClick={() => void run(() => api.download(f.id, 'csv'))}>
                          Download CSV
                        </button>
                        <button type="button" onClick={() => void run(() => api.download(f.id, 'manifest'))}>
                          Manifest
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card">
        <h2>Go-live</h2>
        {open && can.correctRows(role) && (
          <p>
            When every file is in review, all errors are corrected and every warning is accepted or corrected, submit
            the case for a lead's approval.{' '}
            <button type="button" className="primary" disabled={busy} onClick={() => void run(() => api.submit(caseId))}>
              Submit for approval
            </button>
          </p>
        )}
        {c.status === 'READY_FOR_APPROVAL' && can.approveGoLive(role) && (
          <div className="stack">
            <p className="muted">
              Maker-checker: you can approve only if you did not work on this case (mapping, rows or submission).
            </p>
            <label>
              Comment (required to reject)
              <input value={comment} onChange={(e) => setComment(e.target.value)} />
            </label>
            <div className="actions">
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => void run(() => api.decide(caseId, 'APPROVED', comment))}
              >
                Approve go-live
              </button>
              <button type="button" disabled={busy} onClick={() => void run(() => api.decide(caseId, 'REJECTED', comment))}>
                Send back
              </button>
            </div>
          </div>
        )}
        {c.status === 'READY_FOR_APPROVAL' && !can.approveGoLive(role) && <p>Waiting for a lead's decision.</p>}
        {c.status === 'APPROVED' && <p>Approved for go-live. Writing the standard-format export…</p>}
        {c.status === 'EXPORTED' && (
          <p>
            Approved and exported. Each file has a standard-format CSV and a manifest with its row count and SHA-256
            checksum{c.files[0]?.export_sha256 && <> (first file: <code>{c.files[0].export_sha256.slice(0, 16)}…</code>)</>}.
          </p>
        )}
        {c.approvals.length > 0 && (
          <ul className="plain">
            {c.approvals.map((a) => (
              <li key={a.at}>
                <Status value={a.decision} /> by {a.approver}, {when(a.at)}
                {a.comment && <> — “{a.comment}”</>}
              </li>
            ))}
          </ul>
        )}
      </section>

      {can.readAudit(role) && <AuditTimeline caseId={caseId} version={c} />}
    </>
  )
}

function AuditTimeline({ caseId, version }: { caseId: string; version: unknown }) {
  const { data, error } = useLoad(() => api.audit(caseId), [caseId, version])
  return (
    <section className="card">
      <div className="title-row">
        <h2>Audit timeline</h2>
        {data &&
          (data.chain_broken_at === null ? (
            <span className="pill ok">hash chain intact</span>
          ) : (
            <span className="pill error">chain broken at event {data.chain_broken_at}</span>
          ))}
      </div>
      <ErrorNote error={error} />
      <ol className="timeline">
        {data?.events.map((e) => (
          <li key={e.id}>
            <span className="muted">{when(e.at)}</span> <strong>{e.action.replaceAll('_', ' ')}</strong> by {e.actor}
            <Detail e={e} />
          </li>
        ))}
      </ol>
    </section>
  )
}

function Detail({ e }: { e: AuditEvent }) {
  const p = e.payload
  const bits: string[] = []
  for (const k of ['filename', 'rows', 'ok', 'warn', 'error', 'version', 'row_no', 'flag_before', 'flag_after', 'comment', 'note', 'reason']) {
    if (p[k] !== undefined && p[k] !== '') bits.push(`${k.replace('_', ' ')}: ${String(p[k])}`)
  }
  return bits.length ? <div className="muted small">{bits.join(' · ')}</div> : null
}
