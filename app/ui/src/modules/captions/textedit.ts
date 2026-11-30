// Edición por transcripción: las palabras del montaje en orden, la selección (clic y Mayús+clic) y la palabra que suena.
// Lógica pura: se prueba sin la pestaña. El corte lo calcula el servicio con el montaje de ese momento.
import type { CaptionCue } from '../../api/types'

export interface FlatWord {
  key: string
  cueId: string
  wordId: string
  text: string
  start: number
  end: number
}

/** Todas las palabras de los subtítulos del montaje, en orden de tiempo (una palabra repetida en dos clips sale dos veces). */
export function flatWords(cues: CaptionCue[]): FlatWord[] {
  return cues
    .flatMap((c) => c.words.map((w) => ({ key: `${c.id}/${w.id}`, cueId: c.id, wordId: w.id, text: w.text, start: w.start, end: w.end })))
    .sort((a, b) => a.start - b.start || a.end - b.end)
}

/** Índices [desde, hasta] de la selección entre el ancla y el foco (en cualquier orden), o null sin selección. */
export function selectionRange(anchor: number | null, focus: number | null, count: number): [number, number] | null {
  if (anchor === null || focus === null || count === 0) return null
  const a = Math.min(Math.max(anchor, 0), count - 1)
  const b = Math.min(Math.max(focus, 0), count - 1)
  return a <= b ? [a, b] : [b, a]
}

/** Las palabras elegidas como las pide el servicio. */
export function picksOf(words: FlatWord[], range: [number, number] | null): { cue_id: string; word_id: string }[] {
  if (!range) return []
  return words.slice(range[0], range[1] + 1).map((w) => ({ cue_id: w.cueId, word_id: w.wordId }))
}

/** La palabra que suena en `time` (flicks del montaje) o -1 si en ese instante no hay ninguna. */
export function wordAt(words: FlatWord[], time: number): number {
  let lo = 0
  let hi = words.length - 1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (words[mid].end <= time) lo = mid + 1
    else if (words[mid].start > time) hi = mid - 1
    else return mid
  }
  return -1
}

/** Texto de la selección, recortado, para el botón y el aviso. */
export function selectionText(words: FlatWord[], range: [number, number] | null, limit = 60): string {
  if (!range) return ''
  const text = words.slice(range[0], range[1] + 1).map((w) => w.text).join(' ')
  return text.length > limit ? `${text.slice(0, limit).trimEnd()}…` : text
}
