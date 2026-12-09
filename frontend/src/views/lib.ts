import { useCallback, useEffect, useState } from 'react'

export function when(iso: string) {
  return new Date(iso).toLocaleString()
}

/** Load data, expose reload, and keep the last error. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  // The caller lists what `load` depends on, like a useEffect dependency list.
  // eslint-disable-next-line react-hooks/exhaustive-deps, react/use-memo
  const reload = useCallback(() => load().then(setData, (e: Error) => setError(e.message)), deps)
  useEffect(() => {
    void reload()
  }, [reload])
  return { data, error, setError, reload }
}
