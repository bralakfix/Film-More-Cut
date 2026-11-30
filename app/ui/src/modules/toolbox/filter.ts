// Búsqueda, filtros y disponibilidad de la caja de herramientas (sin React, para poder probarlo).
import type { Requirement, Tool, ToolCategory, ToolStatus } from './catalog'

export interface ToolFilter {
  query: string
  category: ToolCategory | 'all'
  ai: 'all' | 'ai' | 'no-ai'
  /** «usable»: funcional o parcial (lo que ya se puede abrir y usar). */
  status: ToolStatus | 'all' | 'usable'
  favorites: boolean
}

export const NO_FILTER: ToolFilter = { query: '', category: 'all', ai: 'all', status: 'all', favorites: false }

/** Minúsculas y sin tildes: «traduccion» encuentra «Traducción». */
export const fold = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

export function matches(tool: Tool, f: ToolFilter, favorites: ReadonlySet<string>): boolean {
  if (f.category !== 'all' && tool.category !== f.category) return false
  if (f.ai === 'ai' && !tool.ai) return false
  if (f.ai === 'no-ai' && tool.ai) return false
  if (f.status === 'usable' ? !['ready', 'partial'].includes(tool.status) : f.status !== 'all' && tool.status !== f.status) return false
  if (f.favorites && !favorites.has(tool.id)) return false
  const words = fold(f.query).split(/\s+/).filter(Boolean)
  if (words.length === 0) return true
  const text = fold([tool.name, tool.description, ...(tool.keywords ?? [])].join(' '))
  return words.every((w) => text.includes(w))
}

export function filterTools(tools: Tool[], f: ToolFilter, favorites: ReadonlySet<string>): Tool[] {
  return tools.filter((t) => matches(t, f, favorites)).sort((a, b) => a.name.localeCompare(b.name, 'es'))
}

/** Lo que se sabe de los modelos de este equipo (de /api/models). */
export interface Availability {
  installed: ReadonlySet<string>
  names: ReadonlyMap<string, string>
  asr: boolean
  llm: boolean
}

export interface Unmet {
  label: string
  optional: boolean
}

export function unmetRequirements(tool: Tool, av: Availability | null): Unmet[] {
  if (!av) return []
  return (tool.requires ?? []).flatMap((r: Requirement): Unmet[] => {
    if ('model' in r) {
      return av.installed.has(r.model) ? [] : [{ label: `Modelo «${av.names.get(r.model) ?? r.model}»`, optional: !!r.optional }]
    }
    if (r.kind === 'asr') return av.asr ? [] : [{ label: 'Un modelo de voz (Whisper)', optional: !!r.optional }]
    return av.llm ? [] : [{ label: 'El modelo de lenguaje local', optional: !!r.optional }]
  })
}

/** Estados en que un modelo se puede usar: al día o en una versión anterior completa. */
export const USABLE: readonly string[] = ['installed', 'outdated']

export interface ModelListing {
  models: { id: string; name: string; kind: string; status: { state: string } }[]
  llm: { ready: boolean }
}

export function availabilityFrom(listing: ModelListing): Availability {
  // Una versión anterior completa (`outdated`) sigue funcionando: sus herramientas están disponibles (etapa 9).
  const installed = new Set(listing.models.filter((m) => USABLE.includes(m.status.state)).map((m) => m.id))
  return {
    installed,
    names: new Map(listing.models.map((m) => [m.id, m.name])),
    asr: listing.models.some((m) => m.kind === 'asr' && installed.has(m.id)),
    llm: listing.llm.ready,
  }
}
