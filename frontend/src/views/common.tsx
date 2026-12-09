export function Status({ value }: { value: string }) {
  return <span className={`badge s-${value.toLowerCase()}`}>{value.replaceAll('_', ' ')}</span>
}

export function ErrorNote({ error }: { error: string | null }) {
  return error ? (
    <p className="err" role="alert">
      {error}
    </p>
  ) : null
}


export function Back({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <button type="button" className="link back" onClick={onClick}>
      ← {label}
    </button>
  )
}
