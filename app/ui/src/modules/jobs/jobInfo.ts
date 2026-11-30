// Textos del estado de un trabajo, compartidos por Tareas y los paneles que lanzan trabajos (comentarios…).
import type { Job } from '../../api/types'

const ACTIVE = ['queued', 'running', 'cancelling']
const FINAL_MESSAGES = ['Completado', 'Falló', 'Cancelado']

export const isActive = (job: Job) => ACTIVE.includes(job.status)

export function labelOf(job: Job): string {
  const p = job.params as { label?: string; path?: string }
  if (p.label) return p.label
  const kind = { 'media.thumbs': 'Miniaturas', 'media.waveform': 'Forma de onda', 'media.proxy': 'Proxy' }[job.type]
  return p.path ? `${kind ?? job.type}: ${p.path.split(/[\\/]/).pop() ?? ''}` : job.type
}

/** Trabajos en marcha que hacen esperar a uno en cola (la cola reparte CPU y GPU; ver jobs/queue.py). */
export function blockersOf(job: Job, jobs: Job[]): Job[] {
  if (job.status !== 'queued') return []
  return jobs.filter((j) => j.id !== job.id && j.status === 'running')
}

/** Una línea legible: «En cola: espera a «Separando hablantes» (64 %)», «Exportando… 40 %», «Listo»… */
export function statusLine(job: Job, jobs: Job[]): string {
  if (job.status === 'queued') {
    const [first, ...rest] = blockersOf(job, jobs)
    if (!first) return 'En cola: empieza en un momento'
    const more = rest.length ? ` y ${rest.length} más` : ''
    return `En cola: espera a «${labelOf(first)}» (${Math.round(first.progress * 100)} %)${more}`
  }
  if (job.status === 'running') {
    const msg = job.message && !FINAL_MESSAGES.includes(job.message) ? job.message : 'En marcha'
    return `${msg} · ${Math.round(job.progress * 100)} %`
  }
  if (job.status === 'cancelling') return 'Cancelando…'
  if (job.status === 'done') return 'Listo'
  if (job.status === 'cancelled') return 'Cancelado'
  return job.error?.user_message ?? 'Falló'
}

// ---- Seguimiento (etapa 1 del plan A–H) ----------------------------------------------------------------------------

/** Tareas automáticas o cortas que no abren la ventana de Tareas: derivados al importar, vista previa y estimación. */
export const QUIET_TYPES = ['media.thumbs', 'media.waveform', 'media.proxy', 'render.preview', 'render.estimate']

export const isLongJob = (job: Job) => !QUIET_TYPES.includes(job.type)

/** «45 s», «3 min 05 s», «1 h 02 min». */
export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s} s`
  if (s < 3600) return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`
  return `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, '0')} min`
}

/** Segundos desde que empezó (hasta que terminó, si ya terminó); null si no ha empezado o la fecha no se entiende. */
export function elapsedSeconds(job: Job, nowMs: number): number | null {
  const start = job.started_at ? Date.parse(job.started_at) : NaN
  if (Number.isNaN(start)) return null
  const end = job.finished_at ? Date.parse(job.finished_at) : nowMs
  return Number.isNaN(end) ? null : Math.max(0, (end - start) / 1000)
}

const RESOURCE_NAMES: Record<string, string> = { gpu: 'GPU', cpu_heavy: 'CPU pesada', disk_io: 'Disco' }

/** Lo que la tarea reserva en la cola (jobs/queue.py), legible: «GPU · CPU pesada ×2». */
export function resourcesLabel(resources: Job['resources']): string {
  return Object.entries(resources ?? {})
    .filter(([k, v]) => RESOURCE_NAMES[k] && typeof v === 'number' && v > 0)
    .map(([k, v]) => (v! > 1 ? `${RESOURCE_NAMES[k]} ×${v}` : RESOURCE_NAMES[k]))
    .join(' · ')
}

/** Tareas largas nuevas (creadas desde `sinceMs`, en cola o en marcha) que todavía no se han anunciado. */
export function newLongJobs(jobs: Job[], sinceMs: number, announced: ReadonlySet<string>): Job[] {
  return jobs.filter((j) => {
    if (announced.has(j.id) || !isLongJob(j) || !['queued', 'running'].includes(j.status)) return false
    const created = Date.parse(j.created_at)
    return !Number.isNaN(created) && created >= sinceMs - 2000 // margen por redondeos entre reloj del servicio y de la UI
  })
}

/** La ventana se puede plegar sola: todas las seguidas terminaron sin fallar (o el usuario las canceló). */
export function allSettledOk(jobs: Job[], ids: ReadonlySet<string>): boolean {
  const tracked = jobs.filter((j) => ids.has(j.id))
  return tracked.length > 0 && tracked.every((j) => j.status === 'done' || j.status === 'cancelled')
}

/** Si se puede reintentar: null = sí (botón); si no, el motivo para mostrar. Solo para fallidas o canceladas. */
export function retryBlock(job: Job): string | null {
  if (job.status !== 'failed' && job.status !== 'cancelled') return 'Solo se reintentan las tareas que fallaron o se cancelaron.'
  if (job.retried_by) return 'Ya se reintentó: sigue la tarea nueva.'
  if (!job.retryable) return 'Esta tarea no se reintenta desde aquí: vuelve a lanzarla desde su panel.'
  return null
}

/** Aviso del botón Reintentar: qué se vuelve a hacer exactamente. */
export function retryHint(job: Job): string {
  if (job.type === 'render.export') {
    return 'Exporta otra vez el montaje tal como estaba al pedirlo (no los cambios posteriores). Antes comprueba que los archivos de medios no hayan cambiado y que haya espacio; nunca sobrescribe un archivo.'
  }
  return 'Vuelve a pedir la tarea con las mismas opciones, comprobando otra vez el proyecto, los archivos y los modelos.'
}

const when = (iso: string | null | undefined) => {
  if (!iso) return '—'
  const t = Date.parse(iso)
  return Number.isNaN(t) ? iso : new Date(t).toLocaleString('es-ES')
}

/** Detalles de la tarea (también es el texto de «Copiar informe»). No incluye los parámetros: pueden llevar el montaje
 *  entero (exportar) o rutas privadas. */
export function detailLines(job: Job, nowMs: number): [string, string][] {
  const elapsed = elapsedSeconds(job, nowMs)
  const lines: [string, string][] = [
    ['Tarea', labelOf(job)],
    ['Tipo', job.type],
    ['Identificador', job.id],
    ['Estado', statusLine(job, [])],
    ['Creada', when(job.created_at)],
    ['Empezó', when(job.started_at)],
    ['Terminó', when(job.finished_at)],
  ]
  if (elapsed != null) lines.push(['Duración', formatDuration(elapsed)])
  lines.push(['Recursos', resourcesLabel(job.resources) || 'ninguno reservado'])
  if (job.message && !FINAL_MESSAGES.includes(job.message)) lines.push(['Mensaje', job.message])
  if (job.error) {
    lines.push(['Error', `${job.error.user_message} (${job.error.code})`])
    if (job.error.detail) lines.push(['Detalle técnico', job.error.detail])
  }
  if (job.retry_of) lines.push(['Reintento de', job.retry_of])
  if (job.retried_by) lines.push(['Reintentada en', job.retried_by])
  return lines
}

export function jobReport(job: Job, nowMs: number): string {
  return detailLines(job, nowMs)
    .map(([k, v]) => `${k}: ${v}`)
    .join('\n')
}
