// Thin API client. The server enforces every permission; the UI only hides buttons.

export type Role = 'ClientOps' | 'Analyst' | 'Lead' | 'Auditor' | 'Admin'
export type Session = { user: string; role: Role; token: string }
export type Flag = 'OK' | 'WARN' | 'ERROR'

export type FileRows = { ok: number; warn: number; error: number; open_errors: number; open_warnings: number }
export type CaseFile = {
  id: string
  filename: string
  kind: string
  status: string
  row_count: number | null
  mapping_id: string | null
  mapping_version: number | null
  mapping_reused: boolean
  export_sha256: string | null
  export_rows: number | null
  rows: FileRows | null
}
export type Approval = { approver: string; decision: string; comment: string; at: string }
export type Case = {
  id: string
  client_ref: string
  prior_custodian: string
  status: string
  created_by: string
  created_at: string
  submitted_by: string | null
  file_count?: number
  files: CaseFile[]
  approvals: Approval[]
}
export type Op = { op: string; [param: string]: unknown }
export type FieldSpec = { source: string | null; ops: Op[]; confidence?: number; rationale?: string }
export type Mapping = {
  id: string
  version: number
  status: string
  body: Record<string, FieldSpec>
  preview: { rows: { row_no: number; output: Record<string, string | null>; errors: Record<string, string> }[]; warnings: string[] } | null
  model: string | null
  prompt_version: string | null
  proposed_by: string
  approved_by: string | null
}
export type TargetField = { name: string; type: string; required: boolean; values?: string[]; description: string }
export type Row = {
  id: number
  row_no: number
  data: Record<string, string | null>
  flag: Flag
  reasons: string[]
  decision: string | null
}
export type AuditEvent = {
  id: number
  actor: string
  action: string
  entity: string
  entity_id: string
  payload: Record<string, unknown>
  at: string
}

const KEY = 'onboarding.session'

export function loadSession(): Session | null {
  const raw = sessionStorage.getItem(KEY)
  return raw ? (JSON.parse(raw) as Session) : null
}

export function saveSession(s: Session | null) {
  if (s) sessionStorage.setItem(KEY, JSON.stringify(s))
  else sessionStorage.removeItem(KEY)
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function call<T>(method: string, path: string, body?: unknown, form?: FormData): Promise<T> {
  const s = loadSession()
  const headers: Record<string, string> = {}
  if (s) headers.Authorization = `Bearer ${s.token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const r = await fetch(`/api/v1${path}`, {
    method,
    headers,
    body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
  })
  if (!r.ok) {
    let detail = `HTTP ${r.status}`
    try {
      const j = await r.json()
      detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, detail)
  }
  return (await r.json()) as T
}

export const api = {
  signIn: async (user: string, role: Role): Promise<Session> => {
    const r = await call<{ token: string }>('POST', '/dev/token', { user, role })
    return { user, role, token: r.token }
  },
  cases: () => call<Case[]>('GET', '/cases'),
  createCase: (client_ref: string, prior_custodian: string) =>
    call<{ case_id: string }>('POST', '/cases', { client_ref, prior_custodian }),
  getCase: (id: string) => call<Case>('GET', `/cases/${id}`),
  upload: (caseId: string, file: File) => {
    const f = new FormData()
    f.append('file', file)
    return call<{ file_id: string }>('POST', `/cases/${caseId}/files`, undefined, f)
  },
  target: () => call<{ fields: TargetField[] }>('GET', '/target-schema'),
  profile: (fileId: string) => call<{ columns: { name: string }[] }>('GET', `/files/${fileId}/profile`),
  mapping: (fileId: string) => call<Mapping>('GET', `/files/${fileId}/mapping`),
  editMapping: (fileId: string, fields: Record<string, FieldSpec>) =>
    call<{ mapping_id: string; warnings: string[] }>('PUT', `/files/${fileId}/mapping`, { fields }),
  approveMapping: (id: string) => call<{ files_queued: string[] }>('POST', `/mappings/${id}/approve`),
  rows: (fileId: string, flag?: Flag, offset = 0) =>
    call<Row[]>('GET', `/files/${fileId}/rows?limit=500&offset=${offset}${flag ? `&flag=${flag}` : ''}`),
  /** Every row of a file, 500 per request, so nothing past the first page is hidden. */
  allRows: async (fileId: string): Promise<Row[]> => {
    const out: Row[] = []
    for (;;) {
      const page = await api.rows(fileId, undefined, out.length)
      out.push(...page)
      if (page.length < 500) return out
    }
  },
  correct: (rowId: number, changes: Record<string, string | null>, note = '') =>
    call<{ flag: Flag; reasons: string[]; data: Record<string, string | null> }>('POST', `/rows/${rowId}/correct`, {
      changes,
      note,
    }),
  accept: (rowId: number, note: string) => call<{ decision: string }>('POST', `/rows/${rowId}/accept`, { note }),
  submit: (caseId: string) => call<{ status: string }>('POST', `/cases/${caseId}/submit`),
  decide: (caseId: string, decision: 'APPROVED' | 'REJECTED', comment: string) =>
    call<{ status: string }>('POST', `/cases/${caseId}/decision`, { decision, comment }),
  /** Fetch an export with the auth header, then hand it to the browser as a download. */
  download: async (fileId: string, part: 'csv' | 'manifest') => {
    const s = loadSession()
    const r = await fetch(`/api/v1/files/${fileId}/export?part=${part}`, {
      headers: s ? { Authorization: `Bearer ${s.token}` } : {},
    })
    if (!r.ok) throw new ApiError(r.status, `download failed: HTTP ${r.status}`)
    const name = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') ?? '')?.[1] ?? `export.${part}`
    const url = URL.createObjectURL(await r.blob())
    const a = document.createElement('a')
    a.href = url
    a.download = name
    a.click()
    URL.revokeObjectURL(url)
  },
  audit: (caseId: string) =>
    call<{ events: AuditEvent[]; chain_broken_at: number | null }>('GET', `/audit?case_id=${caseId}`),
}

export const can = {
  upload: (r: Role) => r === 'ClientOps' || r === 'Analyst',
  editMapping: (r: Role) => r === 'Analyst',
  approveMapping: (r: Role) => r === 'Analyst' || r === 'Lead',
  correctRows: (r: Role) => r === 'Analyst',
  approveGoLive: (r: Role) => r === 'Lead',
  readAudit: (r: Role) => r === 'Lead' || r === 'Auditor' || r === 'Admin',
}
