import { AllCommunityModule, ModuleRegistry, type CellValueChangedEvent, type ColDef } from 'ag-grid-community'
import { AgGridReact } from 'ag-grid-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import type { View } from '../App'
import { api, can, type Row, type Session } from '../api'
import { Back, ErrorNote } from './common'

ModuleRegistry.registerModules([AllCommunityModule])

type Filter = 'OPEN' | 'ERROR' | 'WARN' | 'ALL'
type GridRow = Record<string, unknown> & { _id: number; _flag: string; _reasons: string; _decision: string | null }

function flatten(r: Row): GridRow {
  return { ...r.data, _id: r.id, row_no: r.row_no, _flag: r.flag, _reasons: r.reasons.join('; '), _decision: r.decision }
}

export function ExceptionGrid({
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
  const [rows, setRows] = useState<GridRow[]>([])
  const [fields, setFields] = useState<string[]>([])
  const [filter, setFilter] = useState<Filter>('OPEN')
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<GridRow | null>(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const editable = can.correctRows(session.role)

  // Fetch is pure; state is set only in the promise callback, never synchronously in the effect.
  const fetchData = useCallback(() => Promise.all([api.target(), api.allRows(fileId)]), [fileId])
  const apply = ([t, all]: Awaited<ReturnType<typeof fetchData>>) => {
    setFields(t.fields.map((f) => f.name))
    setRows(all.map(flatten))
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

  const visible = useMemo(
    () =>
      rows.filter((r) =>
        filter === 'ALL'
          ? true
          : filter === 'OPEN'
            ? r._flag === 'ERROR' || (r._flag === 'WARN' && !r._decision)
            : r._flag === filter,
      ),
    [rows, filter],
  )

  const columns = useMemo<ColDef<GridRow>[]>(
    () => [
      { field: 'row_no', headerName: '#', width: 70, pinned: 'left' },
      {
        field: '_flag',
        headerName: 'Flag',
        width: 90,
        pinned: 'left',
        cellClass: (p) => `flag-${String(p.value).toLowerCase()}`,
      },
      { field: '_reasons', headerName: 'Reasons', width: 340, tooltipField: '_reasons', pinned: 'left' },
      { field: '_decision', headerName: 'Decision', width: 110 },
      ...fields.map<ColDef<GridRow>>((f) => ({ field: f, headerName: f, editable, width: 140 })),
    ],
    [fields, editable],
  )

  const onEdit = async (e: CellValueChangedEvent<GridRow>) => {
    const field = e.colDef.field as string
    if (e.newValue === e.oldValue) return
    setError(null)
    try {
      const r = await api.correct(e.data._id, { [field]: e.newValue === '' ? null : String(e.newValue) }, note)
      setRows((all) =>
        all.map((x) =>
          x._id === e.data._id ? { ...x, ...r.data, _flag: r.flag, _reasons: r.reasons.join('; '), _decision: 'CORRECTED' } : x,
        ),
      )
      setNotice(`Row ${e.data.row_no}: ${field} saved, row is now ${r.flag}.`)
    } catch (err) {
      setError((err as Error).message)
      void load()
    }
  }

  const accept = async () => {
    if (!selected) return
    setError(null)
    try {
      await api.accept(selected._id, note)
      setRows((all) => all.map((x) => (x._id === selected._id ? { ...x, _decision: 'ACCEPTED' } : x)))
      setNotice(`Row ${String(selected.row_no)} accepted.`)
      setSelected(null)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  const counts = {
    ERROR: rows.filter((r) => r._flag === 'ERROR').length,
    WARN: rows.filter((r) => r._flag === 'WARN' && !r._decision).length,
  }

  return (
    <>
      <Back onClick={() => go({ name: 'case', caseId })} label="Back to case" />
      <h1>Exception review</h1>
      <p className="muted">
        {counts.ERROR} errors to correct · {counts.WARN} warnings to review · {rows.length} rows in file.
        {editable && ' Double-click a cell to correct it; the row is re-validated with the same rules on save.'}
      </p>
      <div className="toolbar">
        <div className="seg" role="group" aria-label="Filter by flag">
          {(['OPEN', 'ERROR', 'WARN', 'ALL'] as Filter[]).map((f) => (
            <button key={f} type="button" className={filter === f ? 'on' : ''} onClick={() => setFilter(f)}>
              {f === 'OPEN' ? 'Needs action' : f === 'ALL' ? 'All rows' : f}
            </button>
          ))}
        </div>
        <input
          placeholder="Search reasons or values, e.g. currency"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search rows"
        />
        {editable && (
          <>
            <input placeholder="Note for corrections / acceptance" value={note} onChange={(e) => setNote(e.target.value)} />
            <button
              type="button"
              disabled={!selected || selected._flag !== 'WARN' || !note.trim()}
              onClick={() => void accept()}
              title="Select a WARN row and write a note"
            >
              Accept selected warning
            </button>
          </>
        )}
      </div>
      <ErrorNote error={error} />
      {notice && <p className="ok-note">{notice}</p>}
      <div className="grid-wrap">
        <AgGridReact<GridRow>
          rowData={visible}
          columnDefs={columns}
          getRowId={(p) => String(p.data._id)}
          quickFilterText={search}
          rowSelection={{ mode: 'singleRow', enableClickSelection: true, checkboxes: false }}
          onSelectionChanged={(e) => setSelected(e.api.getSelectedRows()[0] ?? null)}
          onCellValueChanged={(e) => void onEdit(e)}
          tooltipShowDelay={300}
          overlayNoRowsTemplate="Nothing needs action in this view."
        />
      </div>
    </>
  )
}
