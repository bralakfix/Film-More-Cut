// Estado compartido del editor: reproductor, selección, zoom e imán, y las acciones que usan a la vez
// la barra de herramientas, la línea de tiempo y los atajos de teclado.
import { createContext, useContext, useSyncExternalStore } from 'react'
import type { CaptionsOverview, Clip, ColorParams, CommentItem, FontFamily, MediaItem, ProjectDocument, Track } from '../../api/types'
import type { PlayerSnapshot, TimelinePlayer } from '../../render/player'
import type { Rate } from '../../shared/timebase'
import type { InspectorTab, LibraryTab } from './layout'

/** Clic del cuentagotas sobre el lienzo de la vista previa: posición en píxeles dentro del lienzo y su tamaño. */
export interface PreviewClick {
  px: number
  py: number
  box: { w: number; h: number }
}

/** Color en edición (aún sin confirmar): la vista previa lo muestra mientras se arrastran los deslizadores. */
export interface ColorDraft {
  clipIds: string[]
  color: ColorParams
}

export interface AiCut {
  id: string
  start: number
  end: number
  accepted: boolean
}

/** Comentario abierto en el editor flotante de la franja de comentarios: uno existente (`id`) o uno nuevo en `time`. */
export interface CommentEditorTarget {
  id: string | null
  time: number
  /** Comentario nuevo sobre un tramo (arrastrando en la franja), en flicks. */
  duration?: number
}

/** Cómo se coloca lo que se añade o se pega: sin pisar nada, abriendo hueco o sustituyendo lo que haya. */
export type PlaceMode = 'normal' | 'insert' | 'overwrite'

/** Grupos de atributos que se pueden pegar de un clip a otros (como `ATTR_GROUPS` del motor). */
export const ATTRIBUTE_GROUPS = [
  {
    id: 'transform', label: 'Transformación (posición, escala, rotación, volteo, recorte, anclaje, zoom)',
    keys: ['scale', 'x', 'y', 'rotation', 'flip_h', 'flip_v', 'crop_left', 'crop_top', 'crop_right', 'crop_bottom', 'anchor_x', 'anchor_y', 'zoom', 'focus_x', 'focus_y'],
  },
  { id: 'opacity', label: 'Opacidad y fusión', keys: ['opacity', 'blend_mode'] },
  { id: 'fades', label: 'Fundidos', keys: ['fade_in', 'fade_out'] },
  { id: 'color', label: 'Color', keys: ['color'] },
  { id: 'effects', label: 'Efectos', keys: ['effects'] },
  { id: 'mask', label: 'Máscara', keys: ['mask'] },
  {
    id: 'audio', label: 'Audio (volumen y procesamiento)',
    keys: ['volume_db', 'highpass_hz', 'lowpass_hz', 'hum_hz', 'hum_harmonics', 'denoise_db', 'denoise_floor_db', 'eq_low_db', 'eq_mid_db', 'eq_high_db',
      'eq_bands', 'comp_ratio', 'comp_threshold_db', 'comp_attack_ms', 'comp_release_ms', 'comp_makeup_db', 'pan', 'voice_fx'],
  },
] as const
export type AttributeGroup = (typeof ATTRIBUTE_GROUPS)[number]['id']

/** Lo copiado: los clips con la pista de la que salieron. */
export interface ClipboardItem {
  track_id: string
  clip: Clip
}

/** Marcador de la línea de tiempo: un instante con nombre, color y comentario. */
export type Marker = NonNullable<ProjectDocument['timeline']['markers']>[number]
export type MarkerColor = Marker['color']
export const MARKER_COLORS: { id: MarkerColor; label: string; css: string }[] = [
  { id: 'red', label: 'Rojo', css: '#e5534b' },
  { id: 'orange', label: 'Naranja', css: '#e0823a' },
  { id: 'yellow', label: 'Amarillo', css: '#d8c03a' },
  { id: 'green', label: 'Verde', css: '#3fb67b' },
  { id: 'cyan', label: 'Cian', css: '#39b8c9' },
  { id: 'blue', label: 'Azul', css: '#4a7fe0' },
  { id: 'purple', label: 'Morado', css: '#9a6ad6' },
  { id: 'gray', label: 'Gris', css: '#8a8f98' },
]

/** Marcador al que lleva «siguiente» (dir 1) o «anterior» (dir −1) desde `time`, o null si no hay. */
export function neighbourMarker(markers: Marker[], time: number, dir: 1 | -1): Marker | null {
  const sorted = [...markers].sort((a, b) => a.time - b.time)
  return (dir > 0 ? sorted.find((m) => m.time > time) : sorted.reverse().find((m) => m.time < time)) ?? null
}

export const SOUND_TRACKS = ['audio', 'music', 'voice']
export const isSoundTrack = (track: Track): boolean => SOUND_TRACKS.includes(track.kind)

export interface EditorActions {
  split: () => void
  deleteSelected: (ripple: boolean) => void
  /** Copia los clips seleccionados (y, con `cut`, los quita del montaje). */
  copy: (cut?: boolean) => void
  paste: (mode: PlaceMode) => void
  /** Pega en los clips seleccionados los grupos de atributos del primer clip copiado. */
  pasteAttributes: (groups: AttributeGroup[]) => void
  /** Coloca el medio elegido en la biblioteca en el cabezal, insertando o sobrescribiendo. */
  placeSource: (mode: PlaceMode) => void
  detachAudio: () => void
  link: () => void
  unlink: () => void
  group: () => void
  ungroup: () => void
  /** Convierte la selección en un clip compuesto (secuencia anidada). */
  compound: () => void
  /** Abre un clip compuesto para editar lo de dentro en la línea de tiempo. */
  openCompound: (clipId: string) => void
  /** Devuelve a la línea de tiempo los clips de un clip compuesto. */
  uncompound: (clipId: string) => void
  addMedia: (mediaId: string, start?: number, trackId?: string) => void
  addTrack: (kind: 'video' | 'audio' | 'music' | 'voice' | 'graphics') => void
  selectAll: () => void
  stepFrames: (frames: number) => void
  seek: (t: number) => void
  /** Abre en la franja de comentarios el editor de un comentario nuevo en el cabezal («+» o el menú de la franja). */
  addCommentAtPlayhead: () => void
  /** Muestra el panel lateral de comentarios (interpretarlos con la IA y aplicar lotes). */
  openCommentsPanel: () => void
  /** Muestra el inspector en esa pestaña (cierra el panel extra que hubiera abierto). */
  openInspector: (tab: InspectorTab) => void
  /** Muestra esa biblioteca (arriba a la izquierda). */
  openLibrary: (tab: LibraryTab) => void
  /** Muestra el visor del medio original (secciones y momentos destacados). */
  openSource: () => void
  /** Selecciona un subtítulo, lo muestra en el panel y (por defecto) lleva el cabezal a su inicio. */
  selectCue: (id: string | null, seek?: boolean) => void
  /** Añade un marcador en el cabezal (si ya hay uno ahí, lo abre para editarlo). */
  addMarker: () => void
  /** Lleva el cabezal al marcador siguiente (1) o anterior (−1). */
  jumpMarker: (dir: 1 | -1) => void
  /** Abre (id) o cierra (null) el diálogo de un marcador. */
  editMarker: (id: string | null) => void
}

/** Vista previa renderizada: archivo, tramo (flicks) y versión del proyecto con la que se pidió. */
export interface PreviewRender {
  key: string
  range: [number, number]
  version: number
}

export interface EditorState {
  player: TimelinePlayer | null
  /** Último tramo renderizado (se ve en la pestaña «Renderizado»). */
  previewRender: PreviewRender | null
  showPreviewRender: (r: PreviewRender) => void
  tracks: Track[]
  media: MediaItem[]
  mediaById: Map<string, MediaItem>
  comments: CommentItem[]
  commentEditor: CommentEditorTarget | null
  setCommentEditor: (target: CommentEditorTarget | null) => void
  markers: Marker[]
  /** Subtítulos proyectados sobre el montaje + estilo + informe de calidad (se recarga con cada versión del proyecto). */
  captions: CaptionsOverview | null
  /** Contenido ASS del lienzo del proyecto, el mismo que se graba al exportar (para la vista previa con libass). */
  assText: string | null
  fonts: FontFamily[]
  selectedCueId: string | null
  setSelectedCueId: (id: string | null) => void
  showSubtitles: boolean
  setShowSubtitles: (v: boolean) => void
  /** Abre el gestor de modelos de voz y de lenguaje. */
  openModels: () => void
  /** Cortes propuestos por la IA sobre la línea de tiempo actual (se dibujan en la regla). */
  aiCuts: AiCut[]
  setAiCuts: (cuts: AiCut[]) => void
  colorDraft: ColorDraft | null
  setColorDraft: (draft: ColorDraft | null) => void
  /** Antes/después del color: con true la vista previa muestra los clips sin corrección. */
  colorBypass: boolean
  setColorBypass: (v: boolean) => void
  /** Cuentagotas activo: el siguiente clic en la vista previa lo recibe esta función (null = desactivado). */
  eyedropper: ((click: PreviewClick) => void) | null
  setEyedropper: (fn: ((click: PreviewClick) => void) | null) => void
  rate: Rate
  selection: ReadonlySet<string>
  setSelection: (ids: ReadonlySet<string>) => void
  selectedTrackId: string | null
  setSelectedTrackId: (id: string | null) => void
  zoom: number
  setZoom: (z: number) => void
  snap: boolean
  setSnap: (v: boolean) => void
  /** Medio elegido en la biblioteca (lo que insertan o sobrescriben Mayús+I / Mayús+O). */
  sourceId: string | null
  clipboard: ClipboardItem[]
  /** Abre el diálogo de pegar atributos. */
  openPasteAttributes: () => void
  actions: EditorActions
  /** El visor despliega clips compuestos con ajustes que no puede mostrar exactos (ver render/nested.ts). */
  compoundApprox: boolean
}

export const EditorCtx = createContext<EditorState | null>(null)

/** Tipo de dato con el que la biblioteca arrastra un medio a la línea de tiempo. */
export const MEDIA_MIME = 'application/x-vedit-media'

export function useEditor(): EditorState {
  const ctx = useContext(EditorCtx)
  if (!ctx) throw new Error('useEditor fuera de EditorCtx')
  return ctx
}

const IDLE: PlayerSnapshot = { time: 0, playing: false, blocked: [], errors: [] }
const noopSubscribe = () => () => undefined

/** Estado del reproductor (tiempo, reproduciendo, medios bloqueados); se actualiza ~30 veces/s al reproducir. */
export function usePlayerSnapshot(player: TimelinePlayer | null): PlayerSnapshot {
  return useSyncExternalStore(
    player ? player.subscribe : noopSubscribe,
    player ? player.getSnapshot : () => IDLE,
  )
}

export function findClip(tracks: Track[], id: string): { track: Track; clip: Clip } | null {
  for (const track of tracks) {
    const clip = track.clips.find((c) => c.id === id)
    if (clip) return { track, clip }
  }
  return null
}
