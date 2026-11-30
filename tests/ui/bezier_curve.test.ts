import { describe, expect, it } from 'vitest'
import { cubicBezier, valueAt, type Keyframe } from '../../app/ui/src/render/automation'
import { CURVE_PRESETS, bezierPath, clampCurve, curveToPx, pxToCurve } from '../../app/ui/src/modules/keyframes/curve'

describe('curva Bézier editable', () => {
  it('da los mismos valores que el motor (referencias de CSS)', () => {
    expect(cubicBezier(0.5, [0.25, 0.1, 0.25, 1])).toBeCloseTo(0.8024, 3) // `ease`
    expect(cubicBezier(0.5, [0.42, 0, 1, 1])).toBeCloseTo(0.3153, 3) // `ease-in`
    expect(cubicBezier(0.3, [0, 0, 1, 1])).toBeCloseTo(0.3, 6)
    const steep = Array.from({ length: 101 }, (_, i) => cubicBezier(i / 100, [0.9, 0, 0.1, 1]))
    expect(steep.every((v, i) => i === 0 || v >= steep[i - 1] - 1e-9)).toBe(true) // monótona aunque Newton no converja
  })

  it('el visor interpola con la curva del keyframe', () => {
    const pts: Keyframe[] = [{ t: 0, v: 0, ease: 'custom', curve: [0.34, 1.56, 0.64, 1] }, { t: 100, v: 1 }]
    const vals = Array.from({ length: 101 }, (_, t) => valueAt(pts, t))
    expect(Math.max(...vals)).toBeGreaterThan(1.05) // el rebote se pasa del final
    expect(vals[100]).toBe(1)
    expect(valueAt([{ t: 0, v: 0, ease: 'custom' }, { t: 100, v: 1 }], 50)).toBe(0.5) // sin curva: lineal
  })

  it('el editor respeta los límites del motor y convierte bien las coordenadas', () => {
    expect(clampCurve([1.5, 3, -0.2, -2])).toEqual([1, 2, 0, -1])
    expect(clampCurve([0.333, NaN, 0.5, 1])).toEqual([0.33, 0, 0.5, 1])
    const { px, py } = curveToPx(0.25, 1, 120)
    expect(pxToCurve(px, py, 120)).toEqual({ x: 0.25, y: 1 })
    expect(bezierPath([0, 0, 1, 1], 120)).toBe('M0.0,90.0 C0.0,90.0 120.0,30.0 120.0,30.0')
    for (const p of CURVE_PRESETS) expect(clampCurve(p.curve)).toEqual(p.curve) // los presets ya son válidos
  })
})
