import { describe, expect, it } from 'vitest'
import rawCases from '../fixtures/mask_cases.json'
import { maskAlpha, needsTexture, regularPolygon, type MaskSpec } from '../../app/ui/src/render/mask'

interface Case {
  mask: MaskSpec
  width: number
  height: number
  alpha: number[]
}
const cases = rawCases as unknown as Case[]

describe('máscaras: la vista previa calcula lo mismo que la exportación', () => {
  it.each(cases.map((c, i) => [i, c] as const))('caso %i coincide con Python (≤ 1/255)', (_i, c) => {
    const a = maskAlpha(c.mask, c.width, c.height)
    expect(a.length).toBe(c.alpha.length)
    let worst = 0
    for (let k = 0; k < a.length; k++) worst = Math.max(worst, Math.abs(a[k] - c.alpha[k]))
    expect(worst).toBeLessThanOrEqual(1 / 255)
  })

  it('rect y elipse sin combinar siguen en el shader; lo demás, en textura', () => {
    expect(needsTexture({ shape: 'rect' })).toBe(false)
    expect(needsTexture({})).toBe(false)
    expect(needsTexture({ shape: 'star' })).toBe(true)
    expect(needsTexture({ shape: 'ellipse', also: [{ shape: 'rect', op: 'subtract' }] })).toBe(true)
  })

  it('el polígono regular apunta hacia arriba y la estrella alterna radios', () => {
    const tri = regularPolygon(3, 0)
    expect(tri[0][0]).toBeCloseTo(0)
    expect(tri[0][1]).toBeCloseTo(-1)
    const star = regularPolygon(5, 0, 0.4)
    expect(star).toHaveLength(10)
    expect(Math.hypot(...star[1])).toBeCloseTo(0.4)
    expect(Math.hypot(...star[2])).toBeCloseTo(1)
  })
})
