import { describe, expect, it } from 'vitest'
import { escapeBelongsElsewhere } from '../../app/ui/src/modules/editor/shortcuts'
import {
  AUTO_SCROLL_MARGIN, AUTO_SCROLL_MAX, autoScrollStep, boxHit, contentPoint, rangeSelect,
} from '../../app/ui/src/modules/timeline/math'

const F = 705_600_000
const clip = (id: string, a: number, b: number, group?: string) => ({ id, timeline_start: a * F, duration: (b - a) * F, group })

// Pista 0: a [0,2) b [3,5) c [6,8) d [9,10)   ·  Pista 1: x [1,4) y [7,9)   ·  Pista 2: p [4,6) q [12,14)
const tracks = [
  { clips: [clip('a', 0, 2), clip('b', 3, 5), clip('c', 6, 8), clip('d', 9, 10)] },
  { clips: [clip('x', 1, 4), clip('y', 7, 9)] },
  { clips: [clip('p', 4, 6), clip('q', 12, 14)] },
]
const sorted = (ids: string[] | null) => (ids ? [...ids].sort() : ids)

describe('Mayús+clic: rango entre el ancla y el clip pulsado', () => {
  it('en una misma pista, los consecutivos entre los dos (hacia delante y hacia atrás)', () => {
    expect(sorted(rangeSelect(tracks, 'a', 'c'))).toEqual(['a', 'b', 'c'])
    expect(sorted(rangeSelect(tracks, 'c', 'a'))).toEqual(['a', 'b', 'c'])
    expect(rangeSelect(tracks, 'b', 'b')).toEqual(['b'])
  })

  it('entre pistas: todos los clips de las pistas entre ambas que se cruzan con el intervalo', () => {
    // De «a» (pista 0, 0–2 s) a «p» (pista 2, 4–6 s): intervalo 0–6 s en las pistas 0, 1 y 2.
    expect(sorted(rangeSelect(tracks, 'a', 'p'))).toEqual(['a', 'b', 'p', 'x'])
    // Al revés da lo mismo; «q» (12–14) queda fuera del intervalo.
    expect(sorted(rangeSelect(tracks, 'p', 'a'))).toEqual(['a', 'b', 'p', 'x'])
    // De «x» (pista 1) a «d» (pista 0): 1–10 s en las pistas 0 y 1; la pista 2 no está entre ellas.
    expect(sorted(rangeSelect(tracks, 'x', 'd'))).toEqual(['a', 'b', 'c', 'd', 'x', 'y'])
  })

  it('los grupos entran enteros, como en el recuadro', () => {
    const grouped = [{ clips: [clip('a', 0, 2), clip('b', 3, 5, 'g')] }, { clips: [clip('z', 20, 22, 'g')] }]
    expect(sorted(rangeSelect(grouped, 'a', 'b'))).toEqual(['a', 'b', 'z'])
  })

  it('sin ancla, o si el ancla ya no existe, no hay rango (se trata como un clic normal)', () => {
    expect(rangeSelect(tracks, null, 'a')).toBeNull()
    expect(rangeSelect(tracks, 'borrado', 'a')).toBeNull()
  })
})

describe('desplazamiento automático junto al borde', () => {
  const [start, end] = [100, 900]
  it('nada fuera del margen', () => {
    expect(autoScrollStep(500, start, end)).toBe(0)
    expect(autoScrollStep(start + AUTO_SCROLL_MARGIN, start, end)).toBe(0)
    expect(autoScrollStep(end - AUTO_SCROLL_MARGIN, start, end)).toBe(0)
  })

  it('más cuanto más cerca del borde, y hacia el lado que toca, con tope', () => {
    const near = autoScrollStep(end - 10, start, end)
    const nearer = autoScrollStep(end - 1, start, end)
    expect(near).toBeGreaterThan(0)
    expect(nearer).toBeGreaterThan(near)
    expect(autoScrollStep(end + 500, start, end)).toBe(AUTO_SCROLL_MAX)
    expect(autoScrollStep(start + 5, start, end)).toBeLessThan(0)
    expect(autoScrollStep(start - 500, start, end)).toBe(-AUTO_SCROLL_MAX)
  })

  it('en una zona demasiado estrecha no se desplaza (no hay sitio para los dos márgenes)', () => {
    expect(autoScrollStep(5, 0, 2 * AUTO_SCROLL_MARGIN)).toBe(0)
  })
})

describe('recuadro anclado en el contenido', () => {
  const g = { headerW: 172, top: 58, rowH: 58 }
  const zoom = 50 // px por segundo

  it('convierte coordenadas del contenido en tiempo y fila (con límites)', () => {
    expect(contentPoint(172 + 100, 58 + 10, zoom, g, 3)).toEqual({ time: 2 * F, row: 0 })
    expect(contentPoint(0, 0, zoom, g, 3)).toEqual({ time: 0, row: 0 })
    expect(contentPoint(172, 10_000, zoom, g, 3).row).toBe(2)
  })

  it('el resultado depende solo de los puntos del contenido, no de cuánto se haya desplazado la vista', () => {
    // El inicio se guarda en el contenido al empezar; desplazar la vista solo mueve el otro extremo.
    const anchor = { x: 172 + 0.5 * zoom, y: 58 + 5 } // 0,5 s, pista 0
    const far = { x: 172 + 7.5 * zoom, y: 58 + 58 + 5 } // 7,5 s, pista 1
    expect(sorted(boxHit(tracks, anchor, far, zoom, g))).toEqual(['a', 'b', 'c', 'x', 'y'])
    expect(sorted(boxHit(tracks, far, anchor, zoom, g))).toEqual(['a', 'b', 'c', 'x', 'y'])
  })
})

describe('Esc para quitar la selección', () => {
  const doc = (dragging: boolean) => ({ querySelector: (s: string) => (dragging && s === '.move-layer.dragging' ? {} : null) })
  const target = (insideDock: boolean) => ({ closest: (s: string) => (insideDock && s === '.jobs-dock' ? {} : null) })

  it('no actúa dentro de la ventana de Tareas ni mientras se arrastra en el visor', () => {
    expect(escapeBelongsElsewhere(target(true), doc(false))).toBe(true)
    expect(escapeBelongsElsewhere(target(false), doc(true))).toBe(true)
  })

  it('en el resto sí (el foco en la línea de tiempo, en el cuerpo de la página…)', () => {
    expect(escapeBelongsElsewhere(target(false), doc(false))).toBe(false)
    expect(escapeBelongsElsewhere(null, doc(false))).toBe(false)
    expect(escapeBelongsElsewhere({}, doc(false))).toBe(false)
  })
})
