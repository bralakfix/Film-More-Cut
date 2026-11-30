// Proyectos locales de la pantalla de inicio: tipos, búsqueda, orden y textos (sin React, para poder probarlo).
import { fold } from '../toolbox/filter'

export interface LocalProject {
  path: string
  name: string
  state: 'ok' | 'missing_media' | 'damaged' | 'missing'
  source: 'folder' | 'recent'
  is_open: boolean
  modified_at?: string
  opened_at?: string | null
  size_bytes?: number
  width?: number
  height?: number
  fps?: { num: number; den: number } | null
  duration_s?: number
  media_count?: number
  clip_count?: number
  missing_media?: number
  has_thumb: boolean
  thumb_kind?: string | null
}

export type ProjectSort = 'modified' | 'opened' | 'name' | 'duration'

export const SORT_LABELS: Record<ProjectSort, string> = {
  modified: 'Última modificación',
  opened: 'Última apertura',
  name: 'Nombre',
  duration: 'Duración',
}

export function filterProjects(list: LocalProject[], query: string): LocalProject[] {
  const words = fold(query).split(/\s+/).filter(Boolean)
  if (words.length === 0) return list
  return list.filter((p) => {
    const text = fold(`${p.name} ${p.path}`)
    return words.every((w) => text.includes(w))
  })
}

export function sortProjects(list: LocalProject[], by: ProjectSort): LocalProject[] {
  const desc = (a?: string | number | null, b?: string | number | null) => (a ?? '') < (b ?? '') ? 1 : (a ?? '') > (b ?? '') ? -1 : 0
  return [...list].sort((a, b) => {
    if (by === 'name') return a.name.localeCompare(b.name, 'es')
    if (by === 'duration') return (b.duration_s ?? -1) - (a.duration_s ?? -1)
    if (by === 'opened') return desc(a.opened_at, b.opened_at) || desc(a.modified_at, b.modified_at)
    return desc(a.modified_at, b.modified_at)
  })
}

export function formatDuration(seconds: number | undefined): string {
  if (seconds === undefined) return ''
  const s = Math.round(seconds)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = String(s % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

export function relativeDate(iso: string | null | undefined, now: number): string {
  if (!iso) return ''
  const s = Math.max(0, (now - Date.parse(iso)) / 1000)
  if (s < 60) return 'hace un momento'
  if (s < 3600) return `hace ${Math.floor(s / 60)} min`
  if (s < 86400) return `hace ${Math.floor(s / 3600)} h`
  const d = Math.floor(s / 86400)
  if (d < 7) return d === 1 ? 'ayer' : `hace ${d} días`
  return new Date(iso).toLocaleDateString('es-MX', { day: 'numeric', month: 'short', year: 'numeric' })
}

export function stateLabel(p: LocalProject): { text: string; tone: 'ok' | 'warn' | 'bad' | 'info' } | null {
  if (p.is_open) return { text: 'Abierto', tone: 'info' }
  if (p.state === 'missing') return { text: 'No encontrado', tone: 'bad' }
  if (p.state === 'damaged') return { text: 'No se puede leer', tone: 'bad' }
  if (p.state === 'missing_media') {
    const n = p.missing_media ?? 0
    return { text: `Falta${n === 1 ? '' : 'n'} ${n} medio${n === 1 ? '' : 's'}`, tone: 'warn' }
  }
  return null
}

// ---- Preferencias de la vista (solo comodidad de este equipo: si no hay almacenamiento, se usan las de por defecto) ----
export interface HomePrefs {
  view: 'grid' | 'list'
  sort: ProjectSort
}
const KEY = 'vedit.home.v1'
export const DEFAULT_PREFS: HomePrefs = { view: 'grid', sort: 'modified' }

export function parsePrefs(raw: string | null): HomePrefs {
  try {
    const p = JSON.parse(raw ?? '{}') as Partial<HomePrefs>
    return {
      view: p.view === 'list' ? 'list' : 'grid',
      sort: p.sort && p.sort in SORT_LABELS ? p.sort : DEFAULT_PREFS.sort,
    }
  } catch {
    return DEFAULT_PREFS
  }
}

export function loadPrefs(): HomePrefs {
  try {
    return parsePrefs(localStorage.getItem(KEY))
  } catch {
    return DEFAULT_PREFS
  }
}

export function savePrefs(p: HomePrefs): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(p))
  } catch {
    /* sin almacenamiento: no se recuerda */
  }
}
