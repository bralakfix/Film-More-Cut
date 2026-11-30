import { useCallback, useEffect, useState } from 'react'
import { api } from '../api/client'

export function useApi<T>(path: string) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const load = useCallback(
    async (override?: string) => {
      setLoading(true)
      setError(null)
      try {
        setData(await api<T>(override ?? path))
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e))
      } finally {
        setLoading(false)
      }
    },
    [path],
  )

  useEffect(() => {
    void load()
  }, [load])

  return { data, error, loading, reload: load }
}
