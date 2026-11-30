import { describe, expect, it } from 'vitest'
import { ease, valueAt } from '../../app/ui/src/render/automation'
import { ease as sceneEase, valueAt as sceneValueAt } from '../../app/ui/src/render/scene/anim'
import { curvedGlyphs } from '../../app/ui/src/render/scene/draw'
import { EASE_LABEL, curveSvgPath } from '../../app/ui/src/modules/keyframes/helpers'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

describe('Fase 14: curvas cúbicas y Bézier en keyframes', () => {
  it('coincide con los valores exactos del motor de Python', () => {
    for (const k of ['ease_in_cubic', 'ease_out_cubic', 'ease_in_out_cubic', 'bezier'] as const) {
      expect(ease(0, k)).toBeCloseTo(0, 9)
      expect(ease(1, k)).toBeCloseTo(1, 9)
      expect(sceneEase(0, k)).toBeCloseTo(0, 9)
      expect(sceneEase(1, k)).toBeCloseTo(1, 9)
      expect(EASE_LABEL[k]).toBeTruthy()
    }
    expect(ease(0.5, 'ease_in_cubic')).toBeCloseTo(0.125, 9)
    expect(ease(0.5, 'ease_out_cubic')).toBeCloseTo(0.875, 9)
    expect(ease(0.5, 'ease_in_out_cubic')).toBeCloseTo(0.5, 9)
    expect(ease(0.5, 'bezier')).toBeCloseTo(0.5, 9)
    expect(ease(0.25, 'bezier')).toBeCloseTo(0.103515625, 9)

    const pts = [
      { t: 0, v: 0, ease: 'bezier' as const },
      { t: 2 * F, v: 1, ease: 'ease_in_out_cubic' as const },
      { t: 4 * F, v: 0.2, ease: 'linear' as const },
    ]
    expect(valueAt(pts, F)).toBeCloseTo(0.5, 9)
    expect(sceneValueAt(pts, 3 * F)).toBeCloseTo(0.6, 9)
  })

  it('genera el trazado SVG de vista previa de la curva', () => {
    const pts = [
      { t: 0, v: 0, ease: 'bezier' as const },
      { t: 2 * F, v: 100, ease: 'linear' as const },
    ]
    const svg = curveSvgPath(pts, 2 * F, 220, 44, 16)
    expect(svg.d.startsWith('M')).toBe(true)
    expect(svg.dots).toHaveLength(2)
    expect(svg.dots[0].x).toBeLessThan(svg.dots[1].x)
    expect(svg.dots[0].y).toBeGreaterThan(svg.dots[1].y)
  })
})

describe('Fase 14: geometría de texto curvo en escenas', () => {
  it('calcula posiciones en arco simétrico para curvatura positiva y negativa', () => {
    const glyphsPos = curvedGlyphs('ABCDE', [20, 20, 20, 20, 20], 0.5, 100, 50)
    expect(glyphsPos).toHaveLength(5)
    // El carácter central ('C') queda en el centro exacto con ángulo 0
    expect(glyphsPos[2].ch).toBe('C')
    expect(glyphsPos[2].x).toBeCloseTo(100, 6)
    expect(glyphsPos[2].y).toBeCloseTo(50, 6)
    expect(glyphsPos[2].angle).toBeCloseTo(0, 6)
    // Extremos simétricos en X e iguales en Y (más abajo que el centro con curve > 0)
    expect(glyphsPos[0].x + glyphsPos[4].x).toBeCloseTo(200, 6)
    expect(glyphsPos[0].y).toBeCloseTo(glyphsPos[4].y, 6)
    expect(glyphsPos[0].y).toBeGreaterThan(50)
    expect(glyphsPos[0].angle).toBeCloseTo(-glyphsPos[4].angle, 6)

    // Con curvatura negativa (arco hacia arriba en los extremos), los extremos quedan por encima del centro
    const glyphsNeg = curvedGlyphs('ABCDE', [20, 20, 20, 20, 20], -0.5, 100, 50)
    expect(glyphsNeg[0].y).toBeLessThan(50)
    expect(glyphsNeg[0].y).toBeCloseTo(glyphsNeg[4].y, 6)
  })

  it('devuelve lista vacía si la curvatura es cero o el texto está vacío', () => {
    expect(curvedGlyphs('HOLA', [10, 10, 10, 10], 0, 0, 0)).toEqual([])
    expect(curvedGlyphs('', [], 0.5, 0, 0)).toEqual([])
  })
})
