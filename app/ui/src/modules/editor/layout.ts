// Disposición del editor (la habitual en los editores de vídeo): bibliotecas arriba a la izquierda, visor al centro, inspector según lo
// seleccionado a la derecha y línea de tiempo abajo. Aquí solo la lógica, sin React, para probarla suelta.
import type { Clip, MediaItem, Track } from '../../api/types'
import { RESOURCE_LABELS, type ResourceTab } from '../library/resources'

export type InspectorTab = 'project' | 'track' | 'graphic' | 'video' | 'audio' | 'color' | 'effects' | 'speed'
/** Pestañas de la biblioteca de recursos (R3-2). «graphics», de diseños guardados antes, pasa a «text». */
export type LibraryTab = ResourceTab
/** Paneles que no dependen de la selección: se abren desde los menús en el lado derecho y se cierran. */
export type ExtraPanel = 'ai' | 'comments' | 'versions' | 'profile' | 'memory' | 'jobs' | 'history'

export const INSPECTOR_LABELS: Record<InspectorTab, string> = {
  project: 'Proyecto', track: 'Pista', graphic: 'Gráfico', video: 'Vídeo', audio: 'Audio', color: 'Color', effects: 'Efectos',
  speed: 'Velocidad',
}
export const LIBRARY_LABELS: Record<LibraryTab, string> = RESOURCE_LABELS
export const PANEL_LABELS: Record<ExtraPanel, string> = {
  ai: 'Edición con IA', comments: 'Comentarios', versions: 'Versiones', profile: 'Perfil de edición', memory: 'Memoria de estilo',
  jobs: 'Tareas', history: 'Historial',
}

export interface SelectionSummary {
  kind: 'none' | 'track' | 'clips'
  /** Algún clip con imagen (vídeo o imagen en una pista de imagen, o un gráfico). */
  hasVisual: boolean
  /** Algún clip de vídeo o imagen (admiten color y efectos; los gráficos no). */
  hasVisualMedia: boolean
  hasAudio: boolean
  /** Todos son gráficos (escenas). */
  allScenes: boolean
  /** Un solo clip de vídeo o audio: tiene velocidad. */
  speedable: boolean
}

const SOUND = ['audio', 'music', 'voice']

/** Resumen de lo seleccionado, con las mismas reglas que el inspector (un vídeo en una pista de sonido es su audio). */
export function summarize(
  tracks: Track[], selection: ReadonlySet<string>, selectedTrackId: string | null, media: ReadonlyMap<string, MediaItem>,
): SelectionSummary {
  const items: { clip: Clip; track: Track }[] = tracks.flatMap((t) => t.clips.filter((c) => selection.has(c.id)).map((clip) => ({ clip, track: t })))
  const none = { hasVisual: false, hasVisualMedia: false, hasAudio: false, allScenes: false, speedable: false }
  if (items.length === 0) return { kind: selectedTrackId && tracks.some((t) => t.id === selectedTrackId) ? 'track' : 'none', ...none }
  const kindOf = (c: Clip) => media.get(c.media_id ?? '')?.kind
  const visualMedia = items.some(({ clip, track }) => !SOUND.includes(track.kind) && !clip.scene && ['video', 'image'].includes(kindOf(clip) ?? ''))
  // Un clip compuesto tiene imagen y sonido (los de su secuencia); su color y efectos se cambian en los clips de dentro.
  const hasAudio = items.some(({ clip }) => {
    if (clip.sequence) return true
    const m = media.get(clip.media_id ?? '')
    return !!m && (m.kind === 'audio' || (m.kind === 'video' && !!m.probe.audio))
  })
  const first = items[0].clip
  return {
    kind: 'clips',
    hasVisual: visualMedia || items.some(({ clip }) => !!clip.scene || !!clip.sequence),
    hasVisualMedia: visualMedia,
    hasAudio,
    allScenes: items.every(({ clip }) => !!clip.scene),
    speedable: items.length === 1 && (['video', 'audio'].includes(kindOf(first) ?? '') || !!first.sequence),
  }
}

/** Pestañas del inspector para lo seleccionado, en el orden en que se muestran. */
export function inspectorTabs(s: SelectionSummary): InspectorTab[] {
  if (s.kind === 'none') return ['project', 'audio']
  if (s.kind === 'track') return ['track']
  const tabs: InspectorTab[] = []
  if (s.allScenes) tabs.push('graphic')
  if (s.hasVisual) tabs.push('video')
  if (s.hasAudio) tabs.push('audio')
  if (s.hasVisualMedia) tabs.push('color', 'effects')
  if (s.speedable) tabs.push('speed')
  return tabs.length ? tabs : ['video']
}

/** La pestaña que queda abierta: la elegida si sigue existiendo para esta selección; si no, la primera. */
export function pickTab(tabs: InspectorTab[], wanted: InspectorTab | null): InspectorTab {
  return wanted && tabs.includes(wanted) ? wanted : tabs[0]
}

// ---- Tamaños de las zonas (separadores arrastrables) ---------------------------------------------

export interface Sizes {
  left: number
  right: number
  timeline: number
}
export const DEFAULT_SIZES: Sizes = { left: 300, right: 330, timeline: 300 }
const LIMITS: Record<keyof Sizes, [number, number]> = { left: [220, 520], right: [260, 560], timeline: [160, 620] }

/** Tamaño dentro de sus límites y sin dejar al visor por debajo de `minCenter` (ancho o alto disponible `available`). */
export function clampSize(key: keyof Sizes, value: number, sizes: Sizes, available: number, minCenter = 320): number {
  const [lo, hi] = LIMITS[key]
  const others = key === 'left' ? sizes.right : key === 'right' ? sizes.left : 0
  const room = key === 'timeline' ? available - 200 : available - others - minCenter
  return Math.round(Math.max(lo, Math.min(hi, room, value)))
}

/** Tamaños guardados (de una sesión anterior) o los de fábrica si faltan o no son válidos. */
export function parseSizes(raw: string | null): Sizes {
  try {
    const v = raw ? (JSON.parse(raw) as Partial<Sizes>) : {}
    const ok = (k: keyof Sizes) => (typeof v[k] === 'number' && Number.isFinite(v[k]) ? Math.round(v[k] as number) : DEFAULT_SIZES[k])
    return {
      left: Math.max(LIMITS.left[0], Math.min(LIMITS.left[1], ok('left'))),
      right: Math.max(LIMITS.right[0], Math.min(LIMITS.right[1], ok('right'))),
      timeline: Math.max(LIMITS.timeline[0], Math.min(LIMITS.timeline[1], ok('timeline'))),
    }
  } catch {
    return DEFAULT_SIZES
  }
}

// ---- Diseños de la interfaz (Fase 11) ------------------------------------------------------------
// Un diseño es la disposición del editor: tamaños de las zonas, qué zonas laterales se ven y qué pestañas se abren. Los de
// fábrica son fijos; los del usuario (hasta MAX_LAYOUTS) se guardan en este equipo.

export interface Layout {
  sizes: Sizes
  hideLeft: boolean
  hideRight: boolean
  library: LibraryTab
  /** Pestaña del inspector que se prefiere (si la selección la tiene); null: la que toque. */
  inspector: InspectorTab | null
}

export const BUILTIN_LAYOUTS: { id: string; label: string; hint: string; layout: Layout }[] = [
  { id: 'default', label: 'Predeterminado', hint: 'Bibliotecas, visor e inspector como al principio.',
    layout: { sizes: DEFAULT_SIZES, hideLeft: false, hideRight: false, library: 'media', inspector: null } },
  { id: 'edit', label: 'Edición', hint: 'Línea de tiempo alta para montar con muchas pistas.',
    layout: { sizes: { left: 260, right: 300, timeline: 460 }, hideLeft: false, hideRight: false, library: 'media', inspector: null } },
  { id: 'viewer', label: 'Visor grande', hint: 'Sin zonas laterales: el visor ocupa todo el ancho.',
    layout: { sizes: { ...DEFAULT_SIZES, timeline: 220 }, hideLeft: true, hideRight: true, library: 'media', inspector: null } },
  { id: 'color', label: 'Color', hint: 'Inspector ancho en la pestaña Color, con sitio para ruedas y monitores.',
    layout: { sizes: { left: 240, right: 460, timeline: 220 }, hideLeft: false, hideRight: false, library: 'media', inspector: 'color' } },
  { id: 'audio', label: 'Audio', hint: 'Inspector en la pestaña Audio (mezclador) y línea de tiempo alta.',
    layout: { sizes: { left: 240, right: 400, timeline: 400 }, hideLeft: false, hideRight: false, library: 'media', inspector: 'audio' } },
  { id: 'captions', label: 'Subtítulos', hint: 'Biblioteca de subtítulos ancha para revisar el texto.',
    layout: { sizes: { left: 440, right: 300, timeline: 260 }, hideLeft: false, hideRight: false, library: 'captions', inspector: null } },
]

export const MAX_LAYOUTS = 10
export interface SavedLayout {
  name: string
  layout: Layout
}

const LIBRARY_IDS = Object.keys(LIBRARY_LABELS) as LibraryTab[]
const INSPECTOR_IDS = Object.keys(INSPECTOR_LABELS) as InspectorTab[]

/** Un diseño leído de lo guardado, completado y dentro de los límites (o null si no lo es). */
export function cleanLayout(v: unknown): Layout | null {
  if (!v || typeof v !== 'object') return null
  const o = v as Record<string, unknown>
  return {
    sizes: parseSizes(JSON.stringify(o.sizes ?? {})),
    hideLeft: o.hideLeft === true,
    hideRight: o.hideRight === true,
    library: o.library === 'graphics' ? 'text' : LIBRARY_IDS.includes(o.library as LibraryTab) ? (o.library as LibraryTab) : 'media',
    inspector: INSPECTOR_IDS.includes(o.inspector as InspectorTab) ? (o.inspector as InspectorTab) : null,
  }
}

/** Diseños del usuario guardados (los dañados se descartan). */
export function parseLayouts(raw: string | null): SavedLayout[] {
  try {
    const list = raw ? (JSON.parse(raw) as unknown[]) : []
    const out: SavedLayout[] = []
    for (const item of Array.isArray(list) ? list : []) {
      const name = typeof (item as SavedLayout)?.name === 'string' ? (item as SavedLayout).name.trim().slice(0, 40) : ''
      const layout = cleanLayout((item as SavedLayout)?.layout)
      if (name && layout && !out.some((x) => x.name.toLowerCase() === name.toLowerCase())) out.push({ name, layout })
    }
    return out.slice(0, MAX_LAYOUTS)
  } catch {
    return []
  }
}

/** Guarda (o sustituye, si el nombre ya existe) un diseño. Error si se pasa del máximo. */
export function withLayout(list: SavedLayout[], name: string, layout: Layout): SavedLayout[] {
  const clean = name.trim().slice(0, 40)
  if (!clean) throw new Error('Ponle un nombre al diseño.')
  const rest = list.filter((x) => x.name.toLowerCase() !== clean.toLowerCase())
  if (rest.length >= MAX_LAYOUTS) throw new Error(`Caben ${MAX_LAYOUTS} diseños propios: borra alguno.`)
  return [...rest, { name: clean, layout }]
}

/** Columnas de la cuadrícula del editor con las zonas laterales que se ven. */
export function gridColumns(l: Pick<Layout, 'hideLeft' | 'hideRight'>): string {
  return `${l.hideLeft ? '0 0' : 'var(--left-w, 300px) 6px'} minmax(0, 1fr) ${l.hideRight ? '0 0' : '6px var(--right-w, 330px)'}`
}
