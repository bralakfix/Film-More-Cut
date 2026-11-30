import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { Effective } from '../api/phase7'
import { useProject } from '../state/project'

/** Valores habituales del usuario (memoria + perfil del proyecto) por clave de ajuste; se vuelven a leer al cambiar el proyecto. */
export function useDefaults(): Record<string, unknown> {
  const { project } = useProject()
  const [defaults, setDefaults] = useState<Record<string, unknown>>({})
  const version = project?.version
  useEffect(() => {
    let live = true
    api<Effective>('/api/memory/effective')
      .then((e) => live && setDefaults(Object.fromEntries(Object.entries(e.settings).map(([k, v]) => [k, v.value]))))
      .catch(() => live && setDefaults({}))
    return () => {
      live = false
    }
  }, [version])
  return defaults
}
