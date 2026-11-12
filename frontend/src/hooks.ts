import { useEffect, useState } from 'react'
import { api } from './api'

// GET `path` from the API, again whenever `path` changes, every `pollMs` while it is non-zero,
// and on reload(). The previous data stays on screen until the new answer arrives (`loading`).
export function useApi<T>(path: string | null, pollMs = 0) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [loadedPath, setLoadedPath] = useState<string | null>(null)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    if (!path) return
    let current = true
    api.get<T>(path)
      .then((d) => { if (current) { setData(d); setError('') } })
      .catch((e) => { if (current) setError(e.message) })
      .finally(() => { if (current) setLoadedPath(path) })
    return () => { current = false }
  }, [path, tick])

  useEffect(() => {
    if (!pollMs) return
    const id = setInterval(() => setTick((t) => t + 1), pollMs)
    return () => clearInterval(id)
  }, [pollMs])

  return { data, error, loading: path !== null && loadedPath !== path, reload: () => setTick((t) => t + 1) }
}
