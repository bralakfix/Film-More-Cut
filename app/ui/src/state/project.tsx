// Estado del proyecto abierto en la UI. La fuente de verdad es el backend; la UI se
// resincroniza al recibir eventos (cambios de proyecto y progreso de trabajos).
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, del, eventsUrl, post } from '../api/client'
import type { EditResponse, ImportResult, Job, MediaItem, ProjectDocument, ProjectState, ServerEvent } from '../api/types'
import type { Sequence } from '../render/nested'
import { jobsLostOnLeave, leaveWarning } from './leaving'

interface ProjectStore {
  /** Proyecto abierto. Dentro de un clip compuesto, `document.timeline` son las pistas de su secuencia (sin marcadores):
   *  todos los paneles editan lo de dentro. */
  project: ProjectState | null
  /** El documento completo (la línea de tiempo principal y todas las secuencias). */
  fullDocument: ProjectDocument | null
  /** Clips compuestos abiertos, del más externo al actual (vacío = montaje principal). */
  scope: Sequence[]
  enterSequence: (id: string) => void
  /** Vuelve a un nivel: 0 = montaje principal. */
  leaveSequence: (depth: number) => void
  media: MediaItem[]
  jobs: Job[]
  loading: boolean
  error: string | null
  connected: boolean
  setError: (e: string | null) => void
  /** `settings`: resolución y fps de partida (la relación de aspecto es su ancho × alto). */
  createProject: (name: string, settings?: { width: number; height: number; fps: { num: number; den: number } }) => Promise<void>
  openProject: (path: string) => Promise<void>
  closeProject: () => Promise<void>
  importMedia: (paths: string[]) => Promise<ImportResult>
  removeMedia: (id: string) => Promise<void>
  retryMedia: (id: string) => Promise<void>
  cancelJob: (id: string) => Promise<void>
  /** Reintenta una tarea fallida o cancelada (el servicio la revalida; si no se puede, muestra el motivo). */
  retryJob: (id: string) => Promise<void>
  undo: () => Promise<void>
  redo: () => Promise<void>
  refresh: () => Promise<void>
  /** Operación de la línea de tiempo; si el backend la rechaza, muestra su mensaje y no cambia nada. */
  edit: (op: Record<string, unknown>) => Promise<EditResponse | null>
  /** Varias operaciones como un solo paso deshacible (p. ej. el mismo efecto en varios clips). */
  editBatch: (ops: Record<string, unknown>[], label: string) => Promise<EditResponse | null>
}

const Ctx = createContext<ProjectStore | null>(null)

export function useProject(): ProjectStore {
  const store = useContext(Ctx)
  if (!store) throw new Error('useProject fuera de ProjectProvider')
  return store
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** Operaciones que valen dentro de un clip compuesto (las de clips y pistas); las demás son del proyecto. */
const SCOPED_OPS = ['clip.', 'track.', 'timeline.', 'transition.', 'graphic.', 'scene.']

/** Secuencias abiertas que siguen existiendo (tras deshacer, una puede haber desaparecido: se vuelve hasta donde se pueda). */
export function openSequences(doc: ProjectDocument | undefined, path: string[]): Sequence[] {
  const byId = new Map((doc?.sequences ?? []).map((s) => [s.id, s]))
  const out: Sequence[] = []
  for (const id of path) {
    const seq = byId.get(id)
    if (!seq) break
    out.push(seq)
  }
  return out
}

/** El estado del proyecto visto desde dentro de una secuencia. */
export function scopedProject(project: ProjectState, scope: Sequence[]): ProjectState {
  const seq = scope[scope.length - 1]
  if (!seq) return project
  return { ...project, document: { ...project.document, timeline: { tracks: seq.tracks, markers: [] } } }
}

export function ProjectProvider({ children }: { children: ReactNode }) {
  const [project, setProject] = useState<ProjectState | null>(null)
  const [media, setMedia] = useState<MediaItem[]>([])
  const [jobs, setJobs] = useState<Job[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [connected, setConnected] = useState(false)
  const [scopePath, setScopePath] = useState<string[]>([])
  const refreshTimer = useRef<number | null>(null)

  const refresh = useCallback(async () => {
    try {
      const { current } = await api<{ current: ProjectState | null }>('/api/projects')
      setProject(current)
      if (current) {
        const [m, j] = await Promise.all([
          api<{ media: MediaItem[] }>('/api/project/media'),
          api<{ jobs: Job[] }>('/api/jobs'),
        ])
        setMedia(m.media)
        setJobs(j.jobs)
      } else {
        setMedia([])
        setJobs([])
      }
    } catch (e) {
      setError(message(e))
    } finally {
      setLoading(false)
    }
  }, [])

  // Agrupa ráfagas de eventos de progreso en una sola recarga.
  const scheduleRefresh = useCallback(() => {
    if (refreshTimer.current !== null) return
    refreshTimer.current = window.setTimeout(() => {
      refreshTimer.current = null
      void refresh()
    }, 250)
  }, [refresh])

  useEffect(() => {
    void refresh()
    let ws: WebSocket | null = null
    let retry: number | undefined
    let closed = false
    const connect = () => {
      ws = new WebSocket(eventsUrl())
      ws.onopen = () => setConnected(true)
      ws.onclose = () => {
        setConnected(false)
        if (!closed) retry = window.setTimeout(connect, 2000)
      }
      ws.onmessage = (msg) => {
        const event = JSON.parse(msg.data) as ServerEvent
        if (event.type === 'job') {
          setJobs((prev) => {
            const i = prev.findIndex((j) => j.id === event.job.id)
            if (i === -1) return [event.job, ...prev]
            const next = [...prev]
            next[i] = event.job
            return next
          })
          if (event.job.status !== 'running') scheduleRefresh()
          else setMedia((prev) => prev.map((m) => withJobProgress(m, event.job)))
        } else if (event.type === 'project') {
          scheduleRefresh()
        }
      }
    }
    connect()
    return () => {
      closed = true
      window.clearTimeout(retry)
      ws?.close()
    }
  }, [refresh, scheduleRefresh])

  const run = useCallback(
    async <T,>(fn: () => Promise<T>): Promise<T> => {
      setError(null)
      try {
        const result = await fn()
        await refresh()
        return result
      } catch (e) {
        setError(message(e))
        throw e
      }
    },
    [refresh],
  )

  /** Antes de cerrar o cambiar de proyecto: si se cancelarían trabajos en curso, se pide confirmación. */
  const mayLeave = useCallback(() => {
    const warning = leaveWarning(jobsLostOnLeave(jobs, project?.document.id))
    return warning === null || window.confirm(warning)
  }, [jobs, project])

  const projectId = project?.document.id
  useEffect(() => setScopePath([]), [projectId])
  const scope = useMemo(() => openSequences(project?.document, scopePath), [project, scopePath])
  const current = scope[scope.length - 1]?.id ?? null

  const store = useMemo<ProjectStore>(
    () => ({
      project: project && scopedProject(project, scope),
      fullDocument: project?.document ?? null,
      scope,
      enterSequence: (id) => setScopePath([...scope.map((s) => s.id), id]),
      leaveSequence: (depth) => setScopePath(scope.slice(0, Math.max(0, depth)).map((s) => s.id)),
      media, jobs, loading, error, connected, setError, refresh,
      createProject: async (name, settings) => {
        if (mayLeave()) await run(() => post('/api/projects', { name, settings }))
      },
      openProject: async (path) => {
        if (mayLeave()) await run(() => post('/api/projects/open', { path }))
      },
      closeProject: async () => {
        if (mayLeave()) await run(() => post('/api/projects/close'))
      },
      importMedia: (paths) => run(() => post<ImportResult>('/api/project/media/import', { paths })),
      removeMedia: (id) => run(() => del(`/api/project/media/${id}`)).then(() => undefined),
      retryMedia: (id) => run(() => post(`/api/project/media/${id}/retry`)).then(() => undefined),
      cancelJob: (id) => run(() => post(`/api/jobs/${id}/cancel`)).then(() => undefined),
      retryJob: (id) => run(() => post(`/api/jobs/${id}/retry`)).then(() => undefined),
      undo: () => run(() => post('/api/project/undo')).then(() => undefined),
      redo: () => run(() => post('/api/project/redo')).then(() => undefined),
      edit: (op) => {
        const name = String(op.op ?? '')
        if (current && name.startsWith('marker.')) {
          setError('Los marcadores son del montaje principal: vuelve a él para añadirlos o cambiarlos.')
          return Promise.resolve(null)
        }
        const body = current && SCOPED_OPS.some((p) => name.startsWith(p)) ? { ...op, sequence: current } : op
        return run(() => post<EditResponse>('/api/project/edit', body)).catch(() => null)
      },
      editBatch: (ops, label) => {
        const edits = ops.map((op) => (current && SCOPED_OPS.some((p) => String(op.op ?? '').startsWith(p)) ? { ...op, sequence: current } : op))
        return run(() => post<EditResponse>('/api/project/edit-batch', { edits, label })).catch(() => null)
      },
    }),
    [project, scope, current, media, jobs, loading, error, connected, refresh, run, mayLeave],
  )

  return <Ctx.Provider value={store}>{children}</Ctx.Provider>
}

const JOB_KIND: Record<string, 'thumbs' | 'waveform' | 'proxy'> = {
  'media.thumbs': 'thumbs',
  'media.waveform': 'waveform',
  'media.proxy': 'proxy',
}

function withJobProgress(item: MediaItem, job: Job): MediaItem {
  const kind = JOB_KIND[job.type]
  if (!kind || (job.params as { media_id?: string }).media_id !== item.id) return item
  return { ...item, derived: { ...item.derived, [kind]: { state: 'running', progress: job.progress, job_id: job.id } } }
}
