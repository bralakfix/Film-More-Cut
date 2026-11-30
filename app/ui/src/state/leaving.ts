// Qué se pierde al cerrar o cambiar de proyecto. Los cambios no: cada operación se guarda al instante. Lo que se pierde
// son los trabajos en curso del proyecto, que el servicio cancela al cerrarlo (workspace._close). Las miniaturas, formas
// de onda y proxies no cuentan: se vuelven a generar solos al reabrir.
import type { Job } from '../api/types'

const ACTIVE = new Set<Job['status']>(['queued', 'running', 'cancelling'])
const REGENERATED = new Set(['media.thumbs', 'media.waveform', 'media.proxy'])

export function jobsLostOnLeave(jobs: Job[], projectId: string | null | undefined): Job[] {
  if (!projectId) return []
  return jobs.filter((j) => j.project_id === projectId && ACTIVE.has(j.status) && !REGENERATED.has(j.type))
}

/** Texto de confirmación, o null si no se pierde nada. */
export function leaveWarning(lost: Job[]): string | null {
  if (lost.length === 0) return null
  const names = lost.slice(0, 4).map((j) => `• ${(j.params as { label?: string }).label ?? j.type}`)
  if (lost.length > 4) names.push(`• y ${lost.length - 4} más`)
  const what = lost.length === 1 ? 'Hay un trabajo en curso' : `Hay ${lost.length} trabajos en curso`
  return `${what} en este proyecto y se cancelará${lost.length === 1 ? '' : 'n'} si sigues:\n${names.join('\n')}\n\nLos cambios del proyecto ya están guardados. ¿Continuar?`
}
