// Notas e ideas sobre el medio original (etapa 4 del plan A–H): funciones PURAS (sin React) para el borrador guardado
// en este equipo, los filtros y textos de la lista y las marcas de la forma de onda. Las notas son comentarios del
// proyecto anclados a un instante del medio (`engine/comments.py`); aquí no se cambia ese modelo.
import type { CommentItem, CommentType } from '../../api/types'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import type { WaveMark } from './highlights'

export const NOTE_TYPES: Record<CommentType, string> = {
  general: 'Idea', cut: 'Corte', captions: 'Subtítulos', audio: 'Audio', graphic: 'Gráfico', color: 'Color', other: 'Otro',
}

// ---- Borrador (almacenamiento local de la interfaz: en el escritorio, config\electron, en D:) -----------------------
export interface Draft {
  text: string
  type: CommentType
}

/** Lo que necesita el borrador del almacenamiento (en la app, `localStorage`; en las pruebas, un sustituto). */
export interface DraftStore {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

export const HEIGHT_KEY = 'vedit.notes.height'
export const DEFAULT_HEIGHT = 168 // ~8 líneas
export const MIN_HEIGHT = 60
export const MAX_HEIGHT = 600

/** Un borrador por proyecto y medio. */
export const draftKey = (projectId: string, mediaId: string) => `vedit.notes.draft.${projectId}.${mediaId}`

export function parseDraft(raw: string | null): Draft | null {
  if (!raw) return null
  try {
    const d = JSON.parse(raw) as Partial<Draft>
    if (typeof d.text !== 'string') return null
    const type = d.type && d.type in NOTE_TYPES ? d.type : 'general'
    return { text: d.text, type }
  } catch {
    return null
  }
}

/** Lee el borrador; si el almacenamiento falla, `ok` es false (y no hay borrador). */
export function readDraft(store: DraftStore | null, key: string): { ok: boolean; draft: Draft | null } {
  if (!store) return { ok: false, draft: null }
  try {
    return { ok: true, draft: parseDraft(store.getItem(key)) }
  } catch {
    return { ok: false, draft: null }
  }
}

/** Guarda el borrador (un texto vacío y de tipo «Idea» lo quita). Devuelve false si el almacenamiento falla: el texto
 *  que se está escribiendo NO se toca, solo se avisa. */
export function writeDraft(store: DraftStore | null, key: string, draft: Draft): boolean {
  if (!store) return false
  try {
    if (!draft.text && draft.type === 'general') store.removeItem(key)
    else store.setItem(key, JSON.stringify(draft))
    return true
  } catch {
    return false
  }
}

/** Se borra SOLO cuando la nota se añadió bien. */
export function clearDraft(store: DraftStore | null, key: string): boolean {
  if (!store) return false
  try {
    store.removeItem(key)
    return true
  } catch {
    return false
  }
}

export function readHeight(store: DraftStore | null): number {
  try {
    const v = Number(store?.getItem(HEIGHT_KEY))
    return Number.isFinite(v) && v >= MIN_HEIGHT ? Math.min(MAX_HEIGHT, v) : DEFAULT_HEIGHT
  } catch {
    return DEFAULT_HEIGHT
  }
}

export function writeHeight(store: DraftStore | null, px: number): void {
  try {
    store?.setItem(HEIGHT_KEY, String(Math.round(Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, px)))))
  } catch {
    /* sin almacenamiento: vale para esta sesión */
  }
}

/** El almacenamiento del navegador, o null si no está disponible (modo privado, bloqueado…). */
export function browserStore(): DraftStore | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

// ---- Lista ----------------------------------------------------------------------------------------------------------
export type NoteScope = 'media' | 'project'

/** Notas a mostrar: las del medio abierto o las de todos los medios del proyecto (todas ancladas a un medio), por
 *  medio (el abierto primero) y, dentro de cada uno, por su instante en el original. */
export function visibleNotes(comments: CommentItem[], mediaId: string, scope: NoteScope): CommentItem[] {
  const anchored = comments.filter((c) => !!c.anchor?.media_id && (scope === 'project' || c.anchor.media_id === mediaId))
  return anchored.sort((a, b) => {
    const am = a.anchor!.media_id === mediaId ? '' : a.anchor!.media_id
    const bm = b.anchor!.media_id === mediaId ? '' : b.anchor!.media_id
    return am.localeCompare(bm) || a.anchor!.source_time - b.anchor!.source_time || a.created_at.localeCompare(b.created_at)
  })
}

const AI_STATUS: Record<CommentItem['status'], string> = {
  pending: 'pendiente de interpretar', processed: 'interpretada', accepted: 'aplicada', rejected: 'descartada',
}

/** «en la línea de tiempo · pendiente de interpretar», «sin colocar en la línea de tiempo · aplicada»… */
export function noteStatus(c: CommentItem): string {
  return `${c.orphaned ? 'sin colocar en la línea de tiempo' : 'en la línea de tiempo'} · ${AI_STATUS[c.status]}`
}

/** Instante actual (s) como `source_time` válido para el medio (flicks, dentro de su duración). */
export function sourceTimeAt(seconds: number, durationFlicks: number): number {
  return Math.max(0, Math.min(durationFlicks, Math.round(seconds * F)))
}

/** Marcas de notas en la forma de onda: una línea fina por nota de ESTE medio (se distinguen de los destacados). */
export function noteMarks(comments: CommentItem[], mediaId: string): WaveMark[] {
  return comments
    .filter((c) => c.anchor?.media_id === mediaId)
    .map((c) => ({ start: c.anchor!.source_time / F, end: c.anchor!.source_time / F, kind: 'note' as const }))
}
