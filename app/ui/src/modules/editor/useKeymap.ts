// Atajos en uso, compartidos por el manejador de teclado, los menús y la ventana de atajos. Se leen una vez del servicio
// y se guardan en él (solo los cambios); si el servicio no responde, quedan los de fábrica.
import { useEffect, useSyncExternalStore } from 'react'
import { api, put } from '../../api/client'
import { type Keymap, defaultKeymap, overridesOf, resolveKeymap } from './shortcuts'

let current: Keymap = defaultKeymap()
let loading: Promise<void> | null = null
const listeners = new Set<() => void>()

function set(map: Keymap): void {
  current = map
  for (const l of listeners) l()
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

export function useKeymap(): Keymap {
  useEffect(() => {
    loading ??= api<{ overrides: Record<string, string[]> }>('/api/shortcuts')
      .then((r) => set(resolveKeymap(r.overrides)))
      .catch(() => undefined)
  }, [])
  return useSyncExternalStore(subscribe, () => current)
}

/** Guarda el mapa (solo lo que difiere de fábrica) y lo pone en uso con lo que confirma el servicio. */
export async function saveKeymap(map: Keymap): Promise<void> {
  const r = await put<{ overrides: Record<string, string[]> }>('/api/shortcuts', { overrides: overridesOf(map) })
  set(resolveKeymap(r.overrides))
}
