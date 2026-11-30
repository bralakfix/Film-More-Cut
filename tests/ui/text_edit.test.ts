import { describe, expect, it } from 'vitest'
import type { CaptionCue } from '../../app/ui/src/api/types'
import { flatWords, picksOf, selectionRange, selectionText, wordAt } from '../../app/ui/src/modules/captions/textedit'

const S = 705_600_000
const cue = (id: string, start: number, words: [string, number, number][]): CaptionCue =>
  ({
    id, set_id: 's', segment_id: id, clip_id: 'c', media_id: 'm', start, end: start + 1, offset: 0, text: words.map((w) => w[0]).join(' '),
    uncertain: false, cut_words: 0, partial: false,
    words: words.map(([text, a, b], i) => ({ id: `w${i}`, text, start: a * S, end: b * S })),
  }) as CaptionCue

// Desordenados a propósito: la pestaña los muestra en el orden del montaje.
const CUES = [cue('c2', 2, [['esto', 2, 2.3], ['sobra', 2.4, 2.8]]), cue('c1', 0, [['Hola', 0, 0.4], ['a', 0.5, 0.6], ['todos', 0.7, 1.1]])]

describe('cortar por texto', () => {
  it('las palabras salen en orden de tiempo y con clave única por subtítulo', () => {
    const words = flatWords(CUES)
    expect(words.map((w) => w.text)).toEqual(['Hola', 'a', 'todos', 'esto', 'sobra'])
    expect(new Set(words.map((w) => w.key)).size).toBe(5) // «w0» se repite entre subtítulos, la clave no
  })

  it('la selección va del ancla al foco en cualquier orden y se convierte en lo que pide el servicio', () => {
    const words = flatWords(CUES)
    expect(selectionRange(3, 1, words.length)).toEqual([1, 3])
    expect(selectionRange(null, 2, words.length)).toBeNull()
    expect(picksOf(words, [2, 3])).toEqual([{ cue_id: 'c1', word_id: 'w2' }, { cue_id: 'c2', word_id: 'w0' }])
    expect(picksOf(words, null)).toEqual([])
    expect(selectionText(words, [2, 4])).toBe('todos esto sobra')
    expect(selectionText(words, [0, 4], 10)).toBe('Hola a tod…')
  })

  it('la palabra que suena, y ninguna en las pausas', () => {
    const words = flatWords(CUES)
    expect(wordAt(words, 0.2 * S)).toBe(0)
    expect(wordAt(words, 2.5 * S)).toBe(4)
    expect(wordAt(words, 1.5 * S)).toBe(-1)
    expect(wordAt(words, 9 * S)).toBe(-1)
  })
})
