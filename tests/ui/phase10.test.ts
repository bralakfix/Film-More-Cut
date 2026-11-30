import { describe, expect, it } from 'vitest'
import type { Clip } from '../../app/ui/src/api/types'
import { cropInset, transformOps, visualStyle, type Fit } from '../../app/ui/src/render/playerMath'

// Fase 10: la transformación CSS de la vista previa debe colocar cada punto igual que la exportación
// (engine/render/plan.py, probada píxel a píxel contra la misma fórmula en test_phase10_transform.py).

const W = 1920
const H = 1080
const S = 705600000 // flicks por segundo

const clip = (params: Record<string, unknown>, automation?: Record<string, unknown>): Clip =>
  ({ id: 'c', media_id: 'm', source_in: 0, timeline_start: 0, duration: 4 * S, params, automation }) as unknown as Clip

type Pt = [number, number]

/** Aplica una cadena `transform` de CSS (translate/rotate/scale) a un punto del elemento (px), con el origen dado
 *  (px). Como el navegador: la lista se aplica de derecha a izquierda y alrededor del origen. */
function applyCss(css: string, origin: Pt, p: Pt): Pt {
  const ops = [...css.matchAll(/(translate|rotate|scale)\(([^)]*)\)/g)].map((m) => ({ kind: m[1], args: m[2].split(',').map((s) => s.trim()) }))
  let [x, y] = [p[0] - origin[0], p[1] - origin[1]]
  for (const op of ops.reverse()) {
    if (op.kind === 'translate') {
      x += (parseFloat(op.args[0]) / 100) * W
      y += (parseFloat(op.args[1] ?? '0') / 100) * H
    } else if (op.kind === 'scale') {
      const sx = parseFloat(op.args[0])
      x *= sx
      y *= op.args[1] !== undefined ? parseFloat(op.args[1]) : sx
    } else {
      const a = (parseFloat(op.args[0]) * Math.PI) / 180
      ;[x, y] = [x * Math.cos(a) - y * Math.sin(a), x * Math.sin(a) + y * Math.cos(a)]
    }
  }
  return [x + origin[0], y + origin[1]]
}

const originOf = (style: { origin?: string }): Pt => (style.origin === '0 0' ? [0, 0] : [W / 2, H / 2])

/** La fórmula del modelo: p (relativo al centro de la imagen ajustada) → P + A + R·escala·F·(p − A), en px del elemento. */
function formula(params: Record<string, number | boolean>, fit: Fit, p: Pt): Pt {
  const w0 = fit.w * W
  const h0 = fit.h * H
  const s = (params.scale as number) ?? 1
  const fx = params.flip_h ? -1 : 1
  const fy = params.flip_v ? -1 : 1
  const th = (((params.rotation as number) ?? 0) * Math.PI) / 180
  const ax = (((params.anchor_x as number) ?? 0.5) - 0.5) * w0
  const ay = (((params.anchor_y as number) ?? 0.5) - 0.5) * h0
  const vx = s * fx * (p[0] - ax)
  const vy = s * fy * (p[1] - ay)
  const qx = ((params.x as number) ?? 0) * W + ax + vx * Math.cos(th) - vy * Math.sin(th)
  const qy = ((params.y as number) ?? 0) * H + ay + vx * Math.sin(th) + vy * Math.cos(th)
  return [qx + W / 2, qy + H / 2]
}

const CASES: Record<string, number | boolean>[] = [
  { flip_h: true },
  { rotation: 90 },
  { rotation: 30, scale: 0.6, x: 0.1 },
  { anchor_x: 0, anchor_y: 0.5, scale: 0.5, rotation: 180, x: 0.75 },
  { flip_v: true, rotation: -45, anchor_x: 0.8, anchor_y: 0.2, scale: 0.7, x: -0.05, y: 0.08 },
]

describe('transformaciones de la vista previa (Fase 10)', () => {
  const fit: Fit = { w: 1, h: 0.75 } // p. ej. un video 4:3 «contenido» en un lienzo 16:9 sería {w: 0.75, h: 1}
  for (const params of CASES) {
    it(`coloca cada punto como la exportación: ${JSON.stringify(params)}`, () => {
      const style = visualStyle(clip(params), 0, fit)
      for (const p of [[0, 0], [-500, 200], [700, -300], [960, 405]] as Pt[]) {
        // El punto p de la imagen está, sin transformar, en el centro del elemento + p.
        const got = applyCss(style.transform, originOf(style), [W / 2 + p[0], H / 2 + p[1]])
        const want = formula(params, fit, p)
        expect(got[0]).toBeCloseTo(want[0], 3)
        expect(got[1]).toBeCloseTo(want[1], 3)
      }
    })
  }

  it('la rotación con keyframes sigue la curva', () => {
    const c = clip({ scale: 0.5 }, { rotation: [{ t: 0, v: 0 }, { t: S, v: 90 }] })
    const style = visualStyle(c, S / 2) // a mitad: 45°
    const got = applyCss(style.transform, originOf(style), [W / 2 + 100, H / 2])
    const want = formula({ scale: 0.5, rotation: 45 }, { w: 1, h: 1 }, [100, 0])
    expect(got[0]).toBeCloseTo(want[0], 3)
    expect(got[1]).toBeCloseTo(want[1], 3)
  })

  it('sin giro, volteo ni anclaje se usa la forma corta de siempre, equivalente a la larga', () => {
    for (const params of [{ scale: 0.5, x: 0.2 }, { zoom: 2, focus_x: 0.8, y: -0.1 }, { zoom: 1.5, scale: 0.8 }]) {
      const c = clip(params)
      const short = visualStyle(c, 0)
      expect(short.transform).not.toContain('rotate')
      const long = transformOps(c, 0)
      for (const p of [[100, 100], [1500, 900], [960, 540]] as Pt[]) {
        const a = applyCss(short.transform, originOf(short), p)
        const css = long.map((op) => (op.kind === 'translate' ? `translate(${op.x}%, ${op.y}%)` : op.kind === 'rotate' ? `rotate(${op.deg}deg)` : `scale(${op.x}, ${op.y})`)).join(' ')
        const b = applyCss(css, [0, 0], p)
        expect(a[0]).toBeCloseTo(b[0], 3)
        expect(a[1]).toBeCloseTo(b[1], 3)
      }
    }
  })

  it('el recorte oculta bordes de la imagen ajustada sin moverla', () => {
    expect(cropInset(clip({}))).toBeUndefined()
    // Imagen que ocupa el 75 % del alto (franjas de 12,5 % arriba y abajo): recortar un 20 % arriba son 15 puntos más.
    expect(cropInset(clip({ crop_top: 0.2, crop_left: 0.1 }), { w: 1, h: 0.75 })).toBe('inset(27.5% 0% 12.5% 10%)')
    const style = visualStyle(clip({ crop_right: 0.25 }), 0)
    expect(style.clipPath).toBe('inset(0% 25% 0% 0%)')
    expect(style.transform).toBe('translate(0%, 0%) scale(1)')
  })
})
