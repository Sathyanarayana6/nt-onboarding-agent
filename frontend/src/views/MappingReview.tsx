import { useCallback, useEffect, useState } from 'react'
import type { View } from '../App'
import { api, ApiError, can, type FieldSpec, type Mapping, type Session, type TargetField } from '../api'
import { Back, ErrorNote, Status } from './common'

type Draft = Record<string, { source: string; ops: string; rationale: string }>

function describe(op: Record<string, unknown>): string {
  const { op: name, ...params } = op
  if (name === 'lookup') {
    const t = params.table as Record<string, string>
    return `lookup ${Object.entries(t)
      .map(([k, v]) => `${k}→${v}`)
      .join(', ')}`
  }
  const p = Object.entries(params)
    .map(([k, v]) => `${k}=${JSON.stringify(v)}`)
    .join(' ')
  return p ? `${String(name)}(${p})` : String(name)
}

export function MappingReview({
  session,
  caseId,
  fileId,
  go,
}: {
  session: Session
  caseId: string
  fileId: string
  go: (v: View) => void
}) {
  const [target, setTarget] = useState<TargetField[]>([])
  const [columns, setColumns] = useState<string[]>([])
  const [mapping, setMapping] = useState<Mapping | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const editable = can.editMapping(session.role)

  // Fetch is pure; state is set only after it resolves, never synchronously in the effect.
  const fetchData = useCallback(async () => {
    const [t, p] = await Promise.all([api.target(), api.profile(fileId)])
    let m: Mapping | null = null
    try {
      m = await api.mapping(fileId)
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 404)) throw e
    }
    return { t, p, m }
  }, [fileId])

  const apply = ({ t, p, m }: Awaited<ReturnType<typeof fetchData>>) => {
    setTarget(t.fields)
    setColumns(p.columns.map((c) => c.name))
    setMapping(m)
    const d: Draft = {}
    for (const f of t.fields) {
      const spec = m?.body[f.name]
      d[f.name] = {
        source: spec?.source ?? '',
        ops: JSON.stringify(spec?.ops ?? []),
        rationale: spec?.rationale ?? '',
      }
    }
    setDraft(d)
  }

  const load = () => fetchData().then(apply)

  useEffect(() => {
    let alive = true
    fetchData().then(
      (d) => {
        if (alive) apply(d)
      },
      (e: Error) => setError(e.message),
    )
    return () => {
      alive = false
    }
  }, [fetchData])

  const save = async () => {
    if (!draft) return
    setError(null)
    setNotice(null)
    const fields: Record<string, FieldSpec> = {}
    try {
      for (const [name, d] of Object.entries(draft)) {
        fields[name] = { source: d.source || null, ops: JSON.parse(d.ops || '[]'), rationale: d.rationale }
      }
    } catch {
      setError('One of the ops cells is not valid JSON.')
      return
    }
    setBusy(true)
    try {
      const r = await api.editMapping(fileId, fields)
      setNotice(`Saved as a new version. Another person must approve it.${r.warnings.length ? ` Warnings: ${r.warnings.join('; ')}` : ''}`)
      await load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const approve = async () => {
    if (!mapping) return
    setBusy(true)
    setError(null)
    try {
      await api.approveMapping(mapping.id)
      go({ name: 'case', caseId })
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const set = (name: string, key: 'source' | 'ops' | 'rationale', value: string) =>
    setDraft((d) => (d ? { ...d, [name]: { ...d[name], [key]: value } } : d))

  return (
    <>
      <Back onClick={() => go({ name: 'case', caseId })} label="Back to case" />
      <div className="title-row">
        <h1>Mapping review</h1>
        {mapping ? <Status value={mapping.status} /> : <Status value="NO_MAPPING" />}
      </div>
      {mapping ? (
        <p className="muted">
          Version {mapping.version} · proposed by {mapping.proposed_by}
          {mapping.model && mapping.model !== 'human' && ` (model ${mapping.model}, prompt ${mapping.prompt_version})`}
          {mapping.approved_by && ` · approved by ${mapping.approved_by}`}
        </p>
      ) : (
        <p className="muted">
          The model could not propose a mapping for this file. Map it by hand: choose a source column and operations
          for each field.
        </p>
      )}
      <ErrorNote error={error} />
      {notice && <p className="ok-note">{notice}</p>}
      {mapping?.preview?.warnings && mapping.preview.warnings.length > 0 && (
        <div className="card warn-box">
          <strong>Check before approving:</strong>
          <ul className="plain">
            {mapping.preview.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      {draft && (
        <table className="table mapping">
          <thead>
            <tr>
              <th>Target field</th>
              <th>Source column</th>
              <th>Operations</th>
              <th>Confidence</th>
              <th>Rationale</th>
            </tr>
          </thead>
          <tbody>
            {target.map((f) => {
              const spec = mapping?.body[f.name]
              const conf = spec?.confidence
              return (
                <tr key={f.name}>
                  <td>
                    <strong>{f.name}</strong>
                    {f.required && <span className="muted"> *</span>}
                    <div className="muted small">{f.type}</div>
                  </td>
                  <td>
                    {editable ? (
                      <select value={draft[f.name].source} onChange={(e) => set(f.name, 'source', e.target.value)}>
                        <option value="">(constant / none)</option>
                        {columns.map((c) => (
                          <option key={c}>{c}</option>
                        ))}
                      </select>
                    ) : (
                      (spec?.source ?? <span className="muted">constant</span>)
                    )}
                  </td>
                  <td>
                    {spec && <div className="small">{spec.ops.map(describe).join(' → ') || 'as is'}</div>}
                    {editable && (
                      <input
                        className="mono"
                        value={draft[f.name].ops}
                        onChange={(e) => set(f.name, 'ops', e.target.value)}
                        aria-label={`${f.name} operations as JSON`}
                      />
                    )}
                  </td>
                  <td>
                    {conf !== undefined && <span className={conf < 0.7 ? 'pill warn' : 'pill ok'}>{conf.toFixed(2)}</span>}
                  </td>
                  <td className="small">
                    {editable ? (
                      <input value={draft[f.name].rationale} onChange={(e) => set(f.name, 'rationale', e.target.value)} />
                    ) : (
                      spec?.rationale
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}

      {mapping?.preview && mapping.preview.rows.length > 0 && (
        <section className="card">
          <h2>Preview: first {mapping.preview.rows.length} rows after mapping</h2>
          <div className="scroll">
            <table className="table small">
              <thead>
                <tr>
                  <th>#</th>
                  {target.map((f) => (
                    <th key={f.name}>{f.name}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {mapping.preview.rows.map((r) => (
                  <tr key={r.row_no}>
                    <td>{r.row_no}</td>
                    {target.map((f) => (
                      <td key={f.name} className={r.errors[f.name] ? 'cell-error' : ''} title={r.errors[f.name]}>
                        {r.output[f.name] ?? ''}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <div className="actions sticky">
        {editable && (
          <button type="button" disabled={busy} onClick={() => void save()}>
            Save as new version
          </button>
        )}
        {mapping?.status === 'PROPOSED' && can.approveMapping(session.role) && (
          <button type="button" className="primary" disabled={busy} onClick={() => void approve()}>
            Approve mapping
          </button>
        )}
      </div>
    </>
  )
}
