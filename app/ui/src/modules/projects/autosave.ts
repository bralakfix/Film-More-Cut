// Copias automáticas (el «guardado automático» de la barra superior): textos y menú, sin React, para poder probarlos.
// El proyecto ya se guarda con cada cambio; esto añade copias de seguridad periódicas en backups\<proyecto>\automaticas.
import type { MenuEntry } from '../../shared/ContextMenu'

export interface AutosaveStatus {
  enabled: boolean
  minutes: number
  kept: number
  folder: string | null
  copies: number
  last_copy: { path: string; at: string } | null
  error: string | null
}

export const INTERVALS = [2, 5, 10, 15, 30]

export function ago(iso: string, now: number): string {
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000))
  if (s < 60) return 'hace menos de un minuto'
  const m = Math.floor(s / 60)
  if (m < 60) return `hace ${m} min`
  const h = Math.floor(m / 60)
  return h < 48 ? `hace ${h} h` : `hace ${Math.floor(h / 24)} días`
}

export function autosaveTitle(s: AutosaveStatus, now: number): string {
  return [
    s.enabled
      ? `Copias automáticas activadas: una cada ${s.minutes} min si hay cambios (se guardan las ${s.kept} últimas). Clic para desactivarlas.`
      : 'Copias automáticas desactivadas. Clic para activarlas.',
    s.last_copy ? `Última copia: ${ago(s.last_copy.at, now)}.` : 'Aún no hay copias automáticas de este proyecto.',
    s.error,
    'El proyecto se guarda solo con cada cambio; las copias sirven para volver a un estado anterior o si el archivo se daña.',
  ]
    .filter(Boolean)
    .join('\n')
}

export function autosaveMenu(
  s: AutosaveStatus,
  a: { setMinutes: (m: number) => void; copyNow: () => void; reveal: (() => void) | null },
): MenuEntry[] {
  return [
    ...INTERVALS.map((m) => ({ label: `Cada ${m} minutos`, checked: s.minutes === m, onSelect: () => a.setMinutes(m) })),
    'separator',
    { label: 'Hacer una copia ahora', onSelect: a.copyNow },
    { label: 'Abrir la carpeta de copias', disabled: !a.reveal || s.copies === 0, onSelect: () => a.reveal?.() },
  ]
}
