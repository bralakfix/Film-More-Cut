// Tipos de la Fase 7: feedback por comentarios, perfiles de edición y memoria de estilo.

export interface Interpretation {
  intent: string
  label: string
  confidence: number
  source: 'rules' | 'llm' | 'user'
  rationale: string
  question: string
  params: Record<string, unknown>
}

export type ProposalStatus = 'proposed' | 'blocked' | 'note' | 'applied' | 'reverted' | 'rejected'

export interface Proposal {
  id: string
  comment_id: string
  comment_text: string
  time: number
  status: ProposalStatus
  state: 'applied' | 'reverted' | null
  interpretation: Interpretation
  ops: Record<string, unknown>[]
  summary: string[]
  blocked_reason: string | null
  flags: { destructive: boolean; ambiguous: boolean; multi_track: boolean }
  needs_confirmation: boolean
  confirm_reasons: string[]
  impact: { removed_s?: number; timeline_before_s?: number; timeline_after_s?: number; tracks?: number; operations?: number; changes?: string[] }
}

export interface ProposalList {
  proposals: Proposal[]
  llm: { ready: boolean; model: string | null }
}

export interface EditingProfile {
  id: string
  name: string
  description?: string
  version?: string
  tone?: string
  builtin?: boolean
  based_on?: string
  problems?: string[]
  canvas?: { width: number; height: number }
  analysis?: { preset?: string; min_pause_s?: number; keep_pause_s?: number }
  captions?: { preset?: string }
  audio?: { loudness_lufs?: number; duck_db?: number; denoise_db?: number }
  export?: { profile_id?: string }
  pacing?: Record<string, unknown>
  graphics?: { accent?: string; text_color?: string; panel?: string; font?: string }
  feedback?: { confirm_destructive_over_s?: number }
}

export interface ProfileSnapshot {
  source_id: string
  source_version?: string
  applied_at: string
  edited: boolean
  profile: EditingProfile
}

export interface ProfileList {
  profiles: EditingProfile[]
  applied: ProfileSnapshot | null
  references: { caption_presets: string[]; export_profiles: string[]; transitions: string[] }
}

export type RuleScope = 'global' | 'channel' | 'project' | 'once' | 'experimental'
export type RuleStatus = 'proposed' | 'active' | 'disabled' | 'used' | 'rejected'

export interface MemoryRule {
  id: string
  scope: RuleScope
  scope_label: string
  scope_key: string | null
  status: RuleStatus
  kind: 'setting' | 'instruction'
  title: string
  text: string
  key: string | null
  label: string | null
  value: unknown
  source: 'user' | 'learned'
  created: string
  updated: string
  approved: string | null
  evidence: { count?: number; projects?: string[]; first?: string; last?: string } | null
}

export interface SettingSpec {
  label: string
  type: 'number' | 'choice' | 'text' | 'list'
  lo: number | null
  hi: number | null
  choices: string[]
}

export interface RuleList {
  rules: MemoryRule[]
  problems: { path: string; reason: string }[]
  folder: string
  experiments: boolean
  settings: Record<string, SettingSpec>
  scopes: Record<RuleScope, string>
}

export interface Effective {
  settings: Record<string, { value: unknown; source: string; rule_id: string | null; label: string }>
  instructions: { text: string; scope: string; rule_id: string }[]
  channel: string | null
  project_id: string | null
}

export const INTENT_LABEL: Record<string, string> = {
  remove_phrase: 'Quitar una frase o unos segundos',
  shorten_pause: 'Acortar una pausa',
  volume: 'Cambiar el volumen',
  denoise: 'Reducir el ruido',
  color: 'Ajustar el color',
  caption_text: 'Corregir un subtítulo',
  caption_speaker: 'Cambiar quién habla',
  add_graphic: 'Añadir un gráfico',
  speed: 'Cambiar la velocidad',
  zoom: 'Acercar la imagen',
  fade: 'Añadir un fundido',
  split: 'Dividir el clip',
  transition: 'Poner una transición',
  none: 'Solo una nota (sin cambios)',
}
