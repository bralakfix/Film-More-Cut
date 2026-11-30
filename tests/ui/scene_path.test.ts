import { describe, expect, it } from 'vitest'
import {
  buildPathSegments,
  drawScene,
  splitCubicSegment,
  trimPathSegments,
  type Ctx,
} from '../../app/ui/src/render/scene/draw'
import { isAnimated } from '../../app/ui/src/render/scene/helpers'
import type { Scene } from '../../app/ui/src/render/scene/types'

interface RecordedCall {
  op: string
  args: unknown[]
}

function makeMockCtx(): { ctx: Ctx; calls: RecordedCall[]; state: Record<string, unknown> } {
  const calls: RecordedCall[] = []
  const state: Record<string, unknown> = {
    fillStyle: '#000000',
    strokeStyle: '#000000',
    lineWidth: 1,
    lineCap: 'butt',
    lineJoin: 'miter',
    globalAlpha: 1,
  }
  const proxy = new Proxy(state, {
    get(target, prop: string) {
      if (prop in target) return target[prop]
      return (...args: unknown[]) => {
        calls.push({ op: prop, args })
      }
    },
    set(target, prop: string, value: unknown) {
      target[prop] = value
      calls.push({ op: `set:${prop}`, args: [value] })
      return true
    },
  })
  return { ctx: proxy as unknown as Ctx, calls, state }
}

describe('geometría de trazados libres (nodo path — pluma)', () => {
  it('construye segmentos rectos para un trazado abierto y otro cerrado', () => {
    const pts = [
      { x: 0, y: 0 },
      { x: 0.3, y: 0 },
      { x: 0.3, y: 0.4 },
    ]
    const openSegs = buildPathSegments(pts, false, 100)
    expect(openSegs).toHaveLength(2)
    expect(openSegs[0].isLine).toBe(true)
    expect(openSegs[0].length).toBeCloseTo(30, 5)
    expect(openSegs[1].length).toBeCloseTo(40, 5)

    const closedSegs = buildPathSegments(pts, true, 100)
    expect(closedSegs).toHaveLength(3)
    expect(closedSegs[2].x0).toBeCloseTo(30, 5)
    expect(closedSegs[2].y0).toBeCloseTo(40, 5)
    expect(closedSegs[2].x1).toBeCloseTo(0, 5)
    expect(closedSegs[2].y1).toBeCloseTo(0, 5)
    expect(closedSegs[2].length).toBeCloseTo(50, 5)
  })

  it('construye segmentos cúbicos de Bézier cuando hay manejadores in/out y los subdivide con De Casteljau', () => {
    const pts = [
      { x: 0, y: 0, out_x: 0.1, out_y: -0.2 },
      { x: 0.4, y: 0, in_x: 0.3, in_y: 0.2 },
    ]
    const segs = buildPathSegments(pts, false, 100)
    expect(segs).toHaveLength(1)
    expect(segs[0].isLine).toBe(false)
    expect(segs[0].length).toBeGreaterThan(40)

    const half = splitCubicSegment(segs[0], 0.5)
    expect(half.isLine).toBe(false)
    // Por simetría antisimétrica de los controles (y = -20 y +20), en u = 0.5 la curva pasa por (20, 0)
    expect(half.x1).toBeCloseTo(20, 4)
    expect(half.y1).toBeCloseTo(0, 4)
  })

  it('recorta la longitud de arco con trimPathSegments según el parámetro draw (0..1)', () => {
    const pts = [
      { x: 0, y: 0 },
      { x: 0.5, y: 0 },
      { x: 1.0, y: 0 },
    ]
    const segs = buildPathSegments(pts, false, 100)
    expect(trimPathSegments(segs, 0)).toHaveLength(0)

    const quarter = trimPathSegments(segs, 0.25)
    expect(quarter).toHaveLength(1)
    expect(quarter[0].x1).toBeCloseTo(25, 4)

    const threeQuarters = trimPathSegments(segs, 0.75)
    expect(threeQuarters).toHaveLength(2)
    expect(threeQuarters[0].x1).toBeCloseTo(50, 4)
    expect(threeQuarters[1].x1).toBeCloseTo(75, 4)

    const full = trimPathSegments(segs, 1)
    expect(full).toHaveLength(2)
    expect(full[1].x1).toBeCloseTo(100, 4)
  })
})

describe('dibujo en lienzo 2D de escenas con nodo path', () => {
  const SEC = 705_600_000

  it('traza curvas Bézier cerradas con relleno y contorno cuando draw = 1', () => {
    const scene: Scene = {
      schema_version: 1,
      nodes: [
        {
          id: 'pluma_cerrada',
          type: 'path',
          x: 0.5,
          y: 0.5,
          closed: true,
          fill: '#ff5500',
          stroke: { color: '#ffffff', width: 0.02 },
          points: [
            { x: -0.2, y: 0, out_x: -0.2, out_y: -0.2 },
            { x: 0.2, y: 0, in_x: 0.2, in_y: -0.2, out_x: 0.2, out_y: 0.2 },
            { x: 0, y: 0.2 },
          ],
        },
      ],
    }
    const { ctx, calls } = makeMockCtx()
    drawScene(ctx, scene, 0, 640, 360)
    const ops = calls.map((c) => c.op)
    expect(ops).toContain('moveTo')
    expect(ops).toContain('bezierCurveTo')
    expect(ops).toContain('lineTo')
    expect(ops).toContain('closePath')
    expect(ops).toContain('fill')
    expect(ops).toContain('stroke')
  })

  it('anima draw progresivamente sin cerrar el contorno antes de llegar a 1', () => {
    const scene: Scene = {
      schema_version: 1,
      nodes: [
        {
          id: 'pluma_anim',
          type: 'path',
          closed: true,
          stroke: { color: '#00ffcc', width: 0.015 },
          points: [
            { x: -0.1, y: -0.1 },
            { x: 0.1, y: -0.1 },
            { x: 0.1, y: 0.1 },
          ],
          keys: {
            draw: [
              { t: 0, v: 0, ease: 'linear' },
              { t: SEC, v: 1, ease: 'linear' },
            ],
          },
        },
      ],
    }
    expect(isAnimated(scene)).toBe(true)

    // En t = 0 (draw = 0), no traza ningún segmento
    const c0 = makeMockCtx()
    drawScene(c0.ctx, scene, 0, 640, 360)
    expect(c0.calls.map((c) => c.op)).not.toContain('stroke')

    // En t = 0.5 s (draw = 0.5), traza parcialmente sin closePath
    const cHalf = makeMockCtx()
    drawScene(cHalf.ctx, scene, SEC / 2, 640, 360)
    const halfOps = cHalf.calls.map((c) => c.op)
    expect(halfOps).toContain('stroke')
    expect(halfOps).not.toContain('closePath')

    // En t = 1 s (draw = 1), cierra el trazado con closePath
    const cFull = makeMockCtx()
    drawScene(cFull.ctx, scene, SEC, 640, 360)
    expect(cFull.calls.map((c) => c.op)).toContain('closePath')
  })
})
