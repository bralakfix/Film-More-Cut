import { describe, expect, it } from 'vitest'
import rawCases from '../fixtures/scene_cases.json'
import { valueAt } from '../../app/ui/src/render/scene/anim'
import { isAnimated, sceneFonts, sceneImages } from '../../app/ui/src/render/scene/helpers'
import { formatValue } from '../../app/ui/src/render/scene/draw'
import type { Scene } from '../../app/ui/src/render/scene/types'

const cases = rawCases as unknown as {
  tolerance: number
  cases: { name: string; points: { t: number; v: number; ease?: never }[]; t: number; expected: number }[]
}

describe('curvas de keyframes de escenas (mismos vectores que Python)', () => {
  for (const c of cases.cases) {
    it(c.name, () => {
      expect(Math.abs(valueAt(c.points as never, c.t) - c.expected)).toBeLessThan(Math.max(cases.tolerance, 1e-4))
    })
  }
})

const scene: Scene = {
  schema_version: 1,
  nodes: [
    { id: 'a', type: 'text', text: 'Hola', font: 'Anton', style: 'Bold' },
    { id: 'b', type: 'text', text: 'Otro' },
    { id: 'g', type: 'group', children: [{ id: 'c', type: 'image', src: 'asset:graphics/x.png' }, { id: 'd', type: 'text', text: 'x', font: 'Anton', style: 'Bold' }] },
  ],
}

describe('utilidades de escenas', () => {
  it('lista las fuentes distintas, también dentro de grupos', () => {
    expect(sceneFonts(scene).sort()).toEqual([['Anton', 'Bold'], ['Montserrat', 'Regular']].sort())
  })
  it('lista las imágenes', () => {
    expect(sceneImages(scene)).toEqual(['asset:graphics/x.png'])
  })
  it('sabe si hay animación', () => {
    expect(isAnimated(scene)).toBe(false)
    expect(isAnimated({ ...scene, nodes: [{ id: 'k', type: 'shape', shape: 'rect', keys: { opacity: [{ t: 0, v: 0 }] } }] })).toBe(true)
    expect(isAnimated({ ...scene, nodes: [{ id: 'k', type: 'shape', shape: 'rect', end: 5 }] })).toBe(true)
  })
  it('da formato a los contadores sin «-0»', () => {
    expect(formatValue(12.345, 1)).toBe('12.3')
    expect(formatValue(-0.04, 1)).toBe('0.0')
    expect(formatValue(7, 0)).toBe('7')
  })
})
