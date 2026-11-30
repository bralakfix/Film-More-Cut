// Tipos de respuestas de la API. Los que tienen esquema se generan desde /schemas.
export type { CapabilityReport, Descriptor as Capability, Status as CapabilityStatus } from './generated/capability'
export type { Job } from './generated/job'
export type { ModuleRegistry } from './generated/modules'
export type { Clip, Media, ProjectDocument, Track } from './generated/project'

import type { Job } from './generated/job'
import type { ProjectDocument } from './generated/project'

export interface PluginInfo {
  id: string
  path: string
  source: 'builtin' | 'user'
  status: 'loaded' | 'needs_approval' | 'missing_dependency' | 'rejected'
  name: string | null
  description?: string | null
  version: string | null
  type: string | null
  permissions: string[]
  /** Esquema de los parámetros (JSON Schema simple: números, textos, colores y opciones). */
  config_schema?: PluginSchema | null
  /** Fidelidad de la vista previa respecto a la exportación. */
  /** Fidelidad de la vista previa: «none» = el efecto solo se ve al exportar (mira varios fotogramas). */
  preview?: 'exact' | 'approximate' | 'none' | null
  alpha?: boolean
  /** Plugins con código: aprobados por el usuario. */
  approved?: boolean
  /** Trae vista previa animada para su tarjeta en la biblioteca (`/api/plugins/{id}/card`). */
  has_card?: boolean
  errors: string[]
}

export interface PluginParam {
  type: 'number' | 'integer' | 'boolean' | 'string'
  title?: string
  default: unknown
  minimum?: number
  maximum?: number
  maxLength?: number
  enum?: string[]
  format?: 'color' | 'text' | 'path'
}

export interface PluginSchema {
  properties?: Record<string, PluginParam>
}

export interface SystemInfo {
  os: string
  python: string
  cpu: { name: string; cores: number; threads: number }
  ram: { total_gb: number; available_gb: number }
  gpus: { name: string; driver: string; vram_total_mb: number; vram_used_mb: number }[]
  storage: { root: string; total_gb: number; free_gb: number; low: boolean }
}

export interface ProjectState {
  path: string
  version: number
  document: ProjectDocument
  can_undo: boolean
  can_redo: boolean
}

export interface RecentProject {
  path: string
  name: string
  opened_at: string
  exists: boolean
}

export interface ProbeInfo {
  kind: 'video' | 'audio' | 'image'
  container: string
  size_bytes: number
  duration: number | null
  video: {
    codec: string
    width: number
    height: number
    pix_fmt: string
    fps: { num: number; den: number } | null
    rotation: number
  } | null
  audio: { codec: string; channels: number; sample_rate: number | null } | null
  needs_proxy: boolean
  proxy_reason: string | null
}

export type DerivedKind = 'thumbs' | 'waveform' | 'proxy'
export interface DerivedState {
  state: 'ready' | 'pending' | 'running' | 'failed' | 'cancelled' | 'missing'
  progress?: number
  error?: { code: string; user_message: string; detail?: string } | null
  job_id?: string
}

export interface MediaItem {
  id: string
  path: string
  kind: 'video' | 'audio' | 'image'
  fingerprint: string
  duration?: number
  probe: ProbeInfo
  online: boolean
  playable: boolean
  derived: Partial<Record<DerivedKind, DerivedState>>
  /** Secciones guardadas del medio original (tiempos de origen, en flicks). */
  sections?: MediaSection[]
  /** Vídeo invertido (reproducción inversa) generado a partir de ese medio. */
  reversed_from?: string
  /** Biblioteca organizada: carpeta (una de `media_folders` del proyecto), etiquetas y favorito. */
  folder?: string
  tags?: string[]
  favorite?: boolean
}

export interface MediaSection {
  id: string
  name: string
  start: number
  end: number
  origin?: 'user' | 'split' | 'highlight' | 'scene'
  score?: number
  reasons?: string[]
  text?: string
}

export interface ImportResult {
  imported: MediaItem[]
  skipped: { path: string; reason: string }[]
  errors: { path: string; code: string; user_message: string; detail: string }[]
}

export interface HistoryEntry {
  seq: number
  ts: string
  author: string
  type: string
  label: string
  state: 'applied' | 'undone'
}

export interface EditResponse extends ProjectState {
  info: { clip_id?: string; track_id?: string; clip_ids?: string[] }
  label: string
}

export type CommentType = 'general' | 'cut' | 'captions' | 'audio' | 'graphic' | 'color' | 'other'
export type CommentStatus = 'pending' | 'processed' | 'accepted' | 'rejected'

export interface CommentItem {
  id: string
  text: string
  type: CommentType
  status: CommentStatus
  result: string | null
  created_at: string
  project_version: number
  timeline_time: number
  /** Posición actual en la línea de tiempo (sigue al contenido señalado). */
  time: number
  /** Tramo señalado desde `time` (flicks); sin él, el comentario es un punto. */
  duration?: number
  /** Fin del tramo en la línea de tiempo (= `time` si es un punto). */
  end?: number
  /** La sección señalada ya no está en el montaje. */
  orphaned: boolean
  /** Contenido señalado: medio y tiempo de origen. Sin `clip_id`, es una nota sobre el medio original. */
  anchor?: { media_id: string; clip_id?: string | null; source_time: number } | null
}

export interface ExportProfile {
  id: string
  name: string
  description?: string
  width: number
  height: number
  /** Sin fps, se exporta a los del proyecto. */
  fps?: { num: number; den: number }
  encoder: string
  quality: 'high' | 'medium' | 'low'
  fit: 'contain' | 'cover'
  bitrate_kbps?: number | null
  loudness_lufs?: number | null
  container?: string
  audio_rate?: number | null
  audio_channels?: number
  audio_bitrate_kbps?: number
  alpha?: boolean
  /** Guardado por el usuario («Guardar como perfil»); se puede borrar. */
  user?: boolean
}

export interface ExportOptions {
  profiles: ExportProfile[]
  encoders: { id: string; label: string; available: boolean; reason: string | null }[]
  exports_dir: string
  /** Matriz de formatos: vídeo (MP4, MOV, MKV, WebM), GIF animado o solo el audio (WAV, FLAC, MP3, M4A); sus códecs de
   * vídeo (cada uno probado en este equipo), si admite pista de subtítulos y capítulos, y si funciona aquí. */
  containers: {
    id: string
    label: string
    kind: 'video' | 'gif' | 'audio'
    codecs: { id: string; label: string; available: boolean; reason: string | null; alpha: boolean; intermediate: boolean }[]
    subtitle_track: boolean
    chapters: boolean
    /** Códec de audio (aac, libopus, libmp3lame, pcm_s16le, flac) o null. */
    audio: string | null
    available: boolean
    reason: string | null
  }[]
}

export interface ExportReport {
  ok: boolean
  problems: string[]
  path: string
  size_bytes: number
  duration_s: number
  expected_duration_s: number
  video: { codec: string; width: number; height: number; fps: string; alpha?: boolean } | null
  audio: { codec: string; channels: number; sample_rate: number } | null
  subtitles?: { codec: string; language: string | null }[]
  sidecars?: string[]
  /** Exportación por segmentos con caché (solo si se usó): trozos totales, reutilizados de la caché y recodificados. */
  segments?: { total: number; cached: number; rendered: number; render_s: number; total_s: number }
  /** Normalización de sonoridad (si se pidió): objetivo, lo medido en el archivo exportado y si cae dentro de ±1 LU. */
  loudness?: {
    target_lufs: number | null
    true_peak_limit_dbtp: number
    achieved_lufs: number | null
    true_peak_dbtp: number | null
    lra: number | null
    input_lufs: number | null
    normalized: boolean
    within_tolerance: boolean
  }
  /** Tramo exportado [entrada, salida) en flicks del montaje; null o ausente si fue el montaje entero. */
  range?: [number, number] | null
  /** Si la GPU (NVENC) falló y se repitió por CPU: de qué codificador a cuál y por qué. */
  fallback?: { from: string; to: string; reason: string } | null
}

export interface ExportItem extends ExportReport {
  job_id: string
  finished_at: string
}

// ---- Subtítulos y modelos --------------------------------------------------------------------------

export interface CaptionWord {
  id: string
  text: string
  /** Flicks: del medio (tiempo de origen) en el conjunto; del montaje en un cue proyectado. */
  start: number
  end: number
  probability?: number
  uncertain?: boolean
  emphasis?: boolean
  /** Hablante (Fase 9b): nombre puesto al separar las voces. */
  speaker?: string | null
}

/** Subtítulo proyectado sobre el montaje (tiempos de la línea de tiempo). */
export interface CaptionCue {
  id: string
  set_id: string
  segment_id: string
  clip_id: string
  media_id: string
  start: number
  end: number
  offset: number
  words: CaptionWord[]
  text: string
  uncertain: boolean
  cut_words: number
  partial: boolean
  /** Hablante con más palabras del subtítulo y el color de su texto (si se separaron las voces). */
  speaker?: string | null
  speaker_color?: string | null
}

export type IssueSeverity = 'error' | 'warning' | 'info'

export interface CaptionIssue {
  id: string
  code: string
  severity: IssueSeverity
  message: string
  cue_id: string | null
  set_id: string | null
  segment_id: string | null
  time: number | null
  fixable: boolean
}

export interface CaptionStyle {
  preset: string
  name: string
  font: string
  bold: boolean
  italic: boolean
  uppercase: boolean
  size: number
  color: string
  highlight_color: string
  highlight_scale: number
  outline_color: string
  outline: number
  shadow: number
  shadow_color: string
  box: boolean
  box_color: string
  box_opacity: number
  /** «custom»: arrastrada en el visor; `pos_x`/`pos_y` = centro inferior del bloque (fracción del lienzo). */
  position: 'bottom' | 'middle' | 'top' | 'custom'
  pos_x: number
  pos_y: number
  margin_v: number
  margin_h: number
  safe_area: number
  mode: 'conventional' | 'highlight' | 'word'
  max_chars: number
  max_lines: number
  animation_in: 'none' | 'fade' | 'pop'
  animation_out: 'none' | 'fade'
  /** «Nombre: » delante de cada subtítulo con hablante. */
  speaker_names: boolean
}

export interface CaptionSetInfo {
  id: string
  media_id: string
  language: string | null
  segments: number
  words: number
  uncertain: number
  dropped: number
  /** Color del texto de cada hablante etiquetado. */
  speakers: { name: string; color: string }[]
  source: { model_id?: string; device_reason?: string; stats?: { realtime_factor?: number; audio_s?: number } | null }
}

export interface CaptionsOverview {
  sets: CaptionSetInfo[]
  style: CaptionStyle
  cues: CaptionCue[]
  report: { issues: CaptionIssue[]; counts: Record<IssueSeverity, number>; cues: number }
  has_model: boolean
}

export interface StylePreset {
  id: string
  description: string
  builtin: boolean
  style: CaptionStyle
}

export interface FontFamily {
  family: string
  styles: string[]
  license: string
}

export interface ModelInfo {
  id: string
  kind: 'asr' | 'llm' | 'runtime' | 'vision' | 'denoise' | 'diarization' | 'gpu'
  name: string
  license: string
  languages?: string
  devices: string[]
  est_vram_mb?: number
  est_ram_mb?: number
  quality: string
  limitations: string
  role: string
  upstream: string
  download_bytes: number
  source: { type: 'huggingface' | 'url'; repo?: string; revision: string }
  files: { name: string; url?: string }[]
  active: boolean
  status: {
    /** `outdated`: versión anterior completa y utilizable; el catálogo trae otra más reciente (etapa 9). */
    state: 'installed' | 'outdated' | 'partial' | 'corrupt' | 'not_installed'
    reason?: string
    installed_bytes: number
    installed_revision?: string
    catalog_revision?: string
    /** false en una versión anterior cuya marca no dice qué se descomprimió: solo se comprobaron los archivos que se abren. */
    structure_checked?: boolean
  }
}

export interface ModelsListing {
  models: ModelInfo[]
  active_asr: string | null
  active_llm: string | null
  llm: { runtime: boolean; model: string | null; ready: boolean }
  gpu: { name: string; vram_total_mb: number; vram_free_mb: number } | null
  cuda_libs: boolean
  models_dir: string
  network_note: string
}

// ---- Edición asistida por IA (Fase 4) ------------------------------------------------------------------------

export type AiCategory = 'silence' | 'filler' | 'repetition' | 'false_start'
export type AiOpStatus = 'proposed' | 'accepted' | 'rejected' | 'applied' | 'reverted'

export interface AiPreset {
  id: string
  label: string
  min_pause_s: number
  keep_pause_s: number
  min_confidence: number
  review_below: number
}

export interface AiStatus {
  asr_model: string | null
  llm: { runtime: boolean; model: string | null; ready: boolean }
  presets: AiPreset[]
  can_analyze: boolean
  network: string
}

export interface AiOp {
  id: string
  op: 'remove_range'
  source_ref: { media_id: string; start: number; end: number }
  category: AiCategory
  reason: string
  confidence: number
  depends_on: string[]
  origin: string
  status: AiOpStatus
  params: {
    kind: string
    text: string
    needs_review: boolean
    notes: string[]
    context_before?: string
    context_after?: string
    duration_s?: number
    llm?: { remove: boolean; confidence: number; reason: string; heuristic_confidence: number; weight: number }
  }
}

export interface AiSummary {
  operations: number
  by_category: Partial<Record<AiCategory, number>>
  seconds_by_category: Partial<Record<AiCategory, number>>
  removed_seconds: number
  confident_seconds: number
  needs_review: number
}

export interface AiPlanHead {
  id: string
  created_at: string
  media_id: string
  profile: string | null
  state: null | 'applied' | 'reverted'
  status_counts: Partial<Record<AiOpStatus, number>>
  analysis: {
    media?: string
    summary: AiSummary
    audio_confirmed: boolean
    warnings?: string[]
    duration_s: number
    config: { review_below: number; min_confidence: number }
    llm: null | { asked?: number; applied?: number; model_id?: string; tokens_per_s?: number; skipped?: string }
    timings?: Record<string, number>
  }
}

export interface AiInsights {
  summary?: string
  titles?: string[]
  topics?: { start: number; end: number; topic: string; summary: string }[]
}

export interface AiPlan extends AiPlanHead {
  operations: AiOp[]
  insights: AiInsights
  /** Dónde cae cada cambio en la línea de tiempo actual ([inicio, fin] en flicks); vacío si el tramo no está en el montaje. */
  timeline: Record<string, [number, number][]>
  timeline_duration: number
}

export interface AsrProfile {
  id: string
  label: string
  language: string | null
}

export type ServerEvent =
  | { type: 'hello' }
  | { type: 'job'; job: Job }
  | { type: 'project'; version?: number; state?: null }

// ---- Audio y color (Fase 5) ------------------------------------------------------------------------------------

export interface AudioReport {
  integrated_lufs: number | null
  lra: number | null
  true_peak_dbtp: number | null
  sample_peak_db: number
  rms_db: number
  noise_floor_db: number
  clipping: { runs: number; clipped_samples: number; ratio: number; spans: [number, number][] }
  hum_db: Record<string, number>
  duration_s: number
  clip_id?: string
  scope?: string
}

export interface AbPreview {
  key: string
  duration_s: number
  start_s: number
  stats: { noise_floor_before_db: number; noise_floor_after_db: number; rms_before_db: number; rms_after_db: number }
}

export interface DuckResult {
  ducked: number
  speech_spans: number
  speech_s: number
  options: Record<string, number>
}

export type ColorParams = Record<string, unknown> & {
  exposure?: number
  temperature?: number
  tint?: number
  shadows?: number
  highlights?: number
  contrast?: number
  saturation?: number
  lut?: string
  lut_strength?: number
  curve?: [number, number][]
  /** Ruedas (Fase 12): sombras (lift), medios (gamma) y luces (gain), cada una [rojo, verde, azul] de −1 a 1. */
  wheels?: Partial<Record<'lift' | 'gamma' | 'gain', [number, number, number]>>
  /** HSL por franja de tono: [matiz −30…30, saturación −100…100, luminosidad −100…100]. */
  hsl?: Record<string, [number, number, number]>
}

export interface ColorPreset {
  id: string
  name: string
  description?: string
  color: ColorParams
  builtin: boolean
  camera?: { make?: string; model_contains?: string }
}

export interface ColorProfileInfo {
  kind: 'sdr' | 'hlg' | 'pq' | 'wide_gamut' | 'log_suspected'
  label: string
  message: string
  tone_mapped: boolean
  needs_confirmation?: boolean
}

export interface WhiteBalanceResult {
  temperature: number
  tint: number
  clamped: boolean
  method: string
  patch: number[]
}
