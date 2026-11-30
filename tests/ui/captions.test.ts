import { describe, expect, it } from 'vitest'
import type { CaptionIssue } from '../../app/ui/src/api/types'
import {
  canSplitAt, downloadSize, formatBytes, formatSeconds, issuesByCue, languageLabel, parseSeconds, styleDiffers,
  wordIndexAtCaret, worstSeverity,
} from '../../app/ui/src/modules/captions/helpers'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

const issue = (code: string, severity: CaptionIssue['severity'], cue: string | null): CaptionIssue => ({
  id: `${code}:${cue}`, code, severity, message: '', cue_id: cue, set_id: 's', segment_id: 'g', time: 0, fixable: false,
})

describe('tiempos de subtítulos', () => {
  it('formatea con coma decimal', () => {
    expect(formatSeconds(F * 1.5)).toBe('1,50')
    expect(formatSeconds(0)).toBe('0,00')
  })
  it('interpreta segundos y minutos:segundos', () => {
    expect(parseSeconds('1,5')).toBe(1.5 * F)
    expect(parseSeconds('2')).toBe(2 * F)
    expect(parseSeconds('0:02,50')).toBe(2.5 * F)
    expect(parseSeconds(' 1.25 ')).toBe(1.25 * F)
    for (const bad of ['', 'abc', '1:2:3', '-1', '1,,5', ':5']) expect(parseSeconds(bad)).toBeNull()
  })
})

describe('división de un subtítulo por el cursor', () => {
  const text = 'hola a todos los presentes'
  it('cuenta las palabras completas antes del cursor', () => {
    expect(wordIndexAtCaret(text, 0)).toBe(0)
    expect(wordIndexAtCaret(text, 5)).toBe(1) // tras «hola»
    expect(wordIndexAtCaret(text, 7)).toBe(2) // tras «hola a»
    expect(wordIndexAtCaret(text, text.length)).toBe(5)
  })
  it('un cursor en medio de una palabra la asigna al lado más cercano', () => {
    expect(wordIndexAtCaret(text, 8)).toBe(2) // «t|odos»: más cerca del inicio de «todos» → se queda a la derecha
    expect(wordIndexAtCaret(text, 12)).toBe(3) // «tod|os»
  })
  it('solo se puede dividir entre dos palabras', () => {
    expect(canSplitAt(text, 0)).toBe(false)
    expect(canSplitAt(text, text.length)).toBe(false)
    expect(canSplitAt(text, 7)).toBe(true)
    expect(canSplitAt('una', 1)).toBe(false)
  })
})

describe('problemas de calidad', () => {
  const list = [issue('overlap', 'error', 'c1'), issue('uncertain', 'info', 'c1'), issue('early', 'warning', 'c2'), issue('small_text', 'warning', null)]
  it('se agrupan por subtítulo y se ignoran los del estilo', () => {
    const map = issuesByCue(list)
    expect([...map.keys()]).toEqual(['c1', 'c2'])
    expect(map.get('c1')).toHaveLength(2)
  })
  it('la gravedad mayor gana', () => {
    expect(worstSeverity(list.slice(0, 2))).toBe('error')
    expect(worstSeverity([list[1]])).toBe('info')
    expect(worstSeverity([])).toBeNull()
  })
})

describe('textos de modelos', () => {
  it('tamaño de descarga como en el catálogo', () => {
    expect(downloadSize(486_212_372)).toBe('486 MB')
    expect(downloadSize(1_621_665_983)).toBe('1,62 GB')
  })
  it('bytes y idiomas', () => {
    expect(formatBytes(2 * 2 ** 30)).toBe('2.00 GB')
    expect(formatBytes(512)).toBe('1 KB')
    expect(languageLabel('es')).toBe('español')
    expect(languageLabel('ja')).toBe('ja')
    expect(languageLabel(null)).toBe('idioma desconocido')
  })
  it('compara estilos ignorando nombre y preset', () => {
    expect(styleDiffers({ name: 'a', preset: 'x', size: 5 }, { name: 'b', preset: 'y', size: 5 })).toBe(false)
    expect(styleDiffers({ size: 5 }, { size: 6 })).toBe(true)
  })
})
