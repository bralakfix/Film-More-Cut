import { describe, expect, it } from 'vitest'
import type { Clip } from '../../app/ui/src/api/types'
import {
  cleanColor, colorIsEmpty, effectiveValue, formatSpeed, fromUi, playheadInClip, pointInSource, sortedPoints, toUi,
} from '../../app/ui/src/modules/keyframes/helpers'
import { isGraded } from '../../app/ui/src/render/playerMath'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

const clip = (over: Partial<Clip> = {}): Clip => ({ id: 'c', timeline_start: 2 * F, duration: 4 * F, source_in: 0, ...over }) as Clip

describe('color en la vista previa', () => {
  it('isGraded sigue las mismas reglas que is_identity del motor', () => {
    expect(isGraded(undefined)).toBe(false)
    expect(isGraded({})).toBe(false)
    expect(isGraded({ exposure: 0, contrast: 0, lut_strength: 1 })).toBe(false)
    expect(isGraded({ exposure: 0.1 })).toBe(true)
    expect(isGraded({ lut: 'a.cube' })).toBe(true)
    expect(isGraded({ curve: [[0, 0], [1, 1]] })).toBe(false)
    expect(isGraded({ curve: [[0, 0], [0.5, 0.7], [1, 1]] })).toBe(true)
    expect(isGraded('rojo')).toBe(false)
  })

  it('cleanColor quita los valores por defecto y la intensidad de una LUT inexistente', () => {
    expect(cleanColor({ exposure: 0, contrast: 12, saturation: 0, lut_strength: 0.5 })).toEqual({ contrast: 12 })
    expect(cleanColor({ lut: 'x.cube', lut_strength: 1 })).toEqual({ lut: 'x.cube' })
    expect(cleanColor({ lut: 'x.cube', lut_strength: 0.4 })).toEqual({ lut: 'x.cube', lut_strength: 0.4 })
    expect(cleanColor({ curve: [[0, 0], [1, 1]] })).toEqual({})
    expect(colorIsEmpty({ exposure: 0 })).toBe(true)
    expect(colorIsEmpty({ tint: -3 })).toBe(false)
  })

  it('el cuentagotas traduce el clic al fotograma original aunque el video quede con barras', () => {
    const box = { w: 800, h: 450 } // lienzo 16:9
    expect(pointInSource(box, 16 / 9, 400, 225)).toEqual({ x: 0.5, y: 0.5 })
    // Video vertical 9:16 dentro del lienzo 16:9: ocupa el centro; sus bordes son x = 303,125 y 496,875 px
    const v = pointInSource(box, 9 / 16, 400, 112.5)
    expect(v?.x).toBeCloseTo(0.5)
    expect(v?.y).toBeCloseTo(0.25)
    expect(pointInSource(box, 9 / 16, 100, 200)).toBeNull() // barra negra lateral
    // Video panorámico 2:1 en lienzo 16:9: barras arriba y abajo
    expect(pointInSource(box, 2, 400, 10)).toBeNull()
    expect(pointInSource(box, 2, 0, 225)).toEqual({ x: 0, y: 0.5 })
    expect(pointInSource({ w: 0, h: 0 }, 1, 0, 0)).toBeNull()
  })
})

describe('keyframes y velocidad en el inspector', () => {
  it('valor efectivo: con keyframes manda la curva (el volumen es relativo); sin ellos, el valor fijo', () => {
    const c = clip({ params: { opacity: 0.5, volume_db: -3 }, automation: { opacity: [{ t: 0, v: 1 }, { t: 4 * F, v: 0 }] } })
    expect(effectiveValue(c, 'opacity', 4 * F)).toBeCloseTo(0.5) // a 2 s del inicio del clip
    expect(effectiveValue(c, 'opacity', 0)).toBeCloseTo(1) // antes del clip: se limita al inicio
    expect(effectiveValue(c, 'volume_db', 3 * F)).toBe(0) // sin curva de volumen: la curva aporta 0 dB
    expect(effectiveValue(clip({ params: { x: 0.2 } }), 'x', 3 * F)).toBe(0.2)
    expect(effectiveValue(clip(), 'opacity', 3 * F)).toBe(1)
  })

  it('conversión de unidades de la interfaz', () => {
    expect(toUi('opacity', 0.35)).toBe(35)
    expect(fromUi('opacity', 35)).toBeCloseTo(0.35)
    expect(toUi('volume_db', -12.5)).toBe(-12.5)
    expect(toUi('x', -0.25)).toBe(-25)
  })

  it('puntos ordenados y posición del cabezal dentro del clip, ajustada a fotogramas', () => {
    const c = clip({ automation: { volume_db: [{ t: 2 * F, v: -6 }, { t: 0, v: 0 }] } })
    expect(sortedPoints(c, 'volume_db').map((p) => p.t)).toEqual([0, 2 * F])
    expect(sortedPoints(c, 'opacity')).toEqual([])
    const frame = F / 30
    expect(playheadInClip(c, 2 * F + 1.4 * frame, frame)).toBe(frame)
    expect(playheadInClip(c, 0, frame)).toBe(0) // antes del clip
    expect(playheadInClip(c, 100 * F, frame)).toBe(4 * F) // después del clip
  })

  it('etiqueta de velocidad', () => {
    expect(formatSpeed(clip())).toBeNull()
    expect(formatSpeed(clip({ speed: { num: 2, den: 1 } }))).toBe('2×')
    expect(formatSpeed(clip({ speed: { num: 1, den: 2 } }))).toBe('0,5×')
    expect(formatSpeed(clip({ speed: { num: 3, den: 2 } }))).toBe('1,5×')
    expect(formatSpeed(clip({ speed: { num: 0, den: 1 } }))).toBe('congelado')
  })
})
