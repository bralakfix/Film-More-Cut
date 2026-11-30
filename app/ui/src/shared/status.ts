import type { CapabilityStatus } from '../api/types'

export type ModuleStatus = 'planned' | 'in_development' | 'implemented' | 'tested' | 'blocked'

type Tone = 'ok' | 'warn' | 'off' | 'bad' | 'info'

export const CAPABILITY_LABEL: Record<CapabilityStatus, { text: string; tone: Tone }> = {
  available: { text: 'Disponible', tone: 'ok' },
  degraded: { text: 'Limitada', tone: 'warn' },
  missing_dependency: { text: 'Falta dependencia', tone: 'bad' },
  disabled: { text: 'Desactivada', tone: 'off' },
  planned: { text: 'Pendiente', tone: 'info' },
  error: { text: 'Error', tone: 'bad' },
}

export const MODULE_LABEL: Record<ModuleStatus, { text: string; tone: Tone }> = {
  planned: { text: 'Planificado', tone: 'info' },
  in_development: { text: 'En desarrollo', tone: 'warn' },
  implemented: { text: 'Implementado', tone: 'ok' },
  tested: { text: 'Probado', tone: 'ok' },
  blocked: { text: 'Bloqueado', tone: 'bad' },
}

/** Resumen del modo sin conexión: qué funciona ya y qué necesita instalar o descargar algo. */
export function summarize(statuses: CapabilityStatus[]) {
  const ready = statuses.filter((s) => s === 'available' || s === 'degraded').length
  return { ready, pending: statuses.length - ready, total: statuses.length }
}
