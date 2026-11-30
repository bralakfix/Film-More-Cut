import { describe, expect, it } from 'vitest'
import type { Clip, Track } from '../../app/ui/src/api/types'
import { audioGain, findTransitions, transitionAt, transitionSpans, visualStyle, zoomWindow } from '../../app/ui/src/render/playerMath'
import { fittedSize, uniformDecls } from '../../app/ui/src/render/effectGL'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

const FRAME = F / 30
const clip = (id: string, startS: number, durS: number, extra: Partial<Clip> = {}): Clip =>
  ({ id, media_id: 'm', source_in: 0, timeline_start: startS * F, duration: durS * F, params: {}, ...extra }) as Clip
const track = (clips: Clip[], kind: Track['kind'] = 'video'): Track => ({ id: 't', kind, clips }) as Track

describe('zoom de la vista previa (misma fórmula que el recorte de la exportación)', () => {
  it('ventana del zoom centrada, en las esquinas y sin zoom', () => {
    expect(zoomWindow(2, 0.5, 0.5)).toEqual({ x0: 0.5, y0: 0.5 })
    expect(zoomWindow(2, 0, 0)).toEqual({ x0: 0, y0: 0 })
    expect(zoomWindow(2, 1, 1)).toEqual({ x0: 1, y0: 1 })
    expect(zoomWindow(1, 0.3, 0.9)).toEqual({ x0: 0, y0: 0 })
  })
  it('sin zoom la transformación es la de siempre', () => {
    expect(visualStyle(clip('a', 0, 4), 0)).toEqual({ opacity: 1, transform: 'translate(0%, 0%) scale(1)' })
  })
  it('con zoom 2 centrado: se amplía al doble y se desplaza medio cuadro', () => {
    const s = visualStyle(clip('a', 0, 4, { params: { zoom: 2 } }), 0)
    expect(s.transform).toBe('translate(-50%, -50%) scale(2)')
    expect(s.origin).toBe('0 0')
  })
  it('el zoom con foco en la esquina no se sale del cuadro', () => {
    expect(visualStyle(clip('a', 0, 4, { params: { zoom: 2, focus_x: 0, focus_y: 0 } }), 0).transform).toBe('translate(0%, 0%) scale(2)')
    expect(visualStyle(clip('a', 0, 4, { params: { zoom: 2, focus_x: 1, focus_y: 1 } }), 0).transform).toBe('translate(-100%, -100%) scale(2)')
  })
  it('el zoom con keyframes sigue la curva', () => {
    const c = clip('a', 0, 4, { automation: { zoom: [{ t: 0, v: 1 }, { t: 2 * F, v: 3 }] } })
    expect(visualStyle(c, 0).origin).toBeUndefined()
    expect(visualStyle(c, 1 * F).transform).toBe('translate(-50%, -50%) scale(2)') // z = 2 centrado: ventana desplazada medio cuadro
  })
  it('suma la escala fija y la posición', () => {
    const s = visualStyle(clip('a', 0, 4, { params: { zoom: 2, scale: 0.5, x: 0.1 } }), 0)
    // a = 2·0,5 = 1; tx = (2·0,5·(1−0,5) − 0,5 + 0,1)·100 = 10 %; ty = 0
    expect(s.transform).toBe('translate(10%, 0%) scale(1)')
  })
})

describe('transiciones del montaje', () => {
  const a = clip('a', 0, 3)
  const b = clip('b', 3, 3, { transition: { plugin: 'p', duration: F } })
  const c = clip('c', 6, 3, { transition: { plugin: 'q', duration: F / 2 } })

  it('une cada clip con el anterior pegado y reparte la ventana a los dos lados del corte', () => {
    const trs = findTransitions([track([a, b, c])], FRAME)
    expect(trs.map((t) => [t.prev.id, t.clip.id])).toEqual([['a', 'b'], ['b', 'c']])
    expect(trs[0].before).toBe(15 * FRAME)
    expect(trs[0].after).toBe(15 * FRAME)
    expect(trs[0].start).toBe(3 * F - 15 * FRAME)
    expect(trs[0].end).toBe(3 * F + 15 * FRAME)
  })
  it('con un número impar de fotogramas, el lado de entrada tiene uno más', () => {
    const odd = clip('b', 3, 3, { transition: { plugin: 'p', duration: 5 * FRAME } })
    const [tr] = findTransitions([track([a, odd])], FRAME)
    expect([tr.before / FRAME, tr.after / FRAME]).toEqual([2, 3])
  })
  it('ignora una transición si el clip anterior no está pegado o si la pista no es de video', () => {
    expect(findTransitions([track([a, clip('b', 3.5, 2, { transition: { plugin: 'p', duration: F } })])], FRAME)).toEqual([])
    expect(findTransitions([track([a, b], 'audio' as Track['kind'])], FRAME)).toEqual([])
  })
  it('extensión de cada clip y progreso dentro de la ventana', () => {
    const trs = findTransitions([track([a, b])], FRAME)
    const spans = transitionSpans(trs)
    expect(spans.get('a')).toEqual({ pre: 0, post: 15 * FRAME, lead: 0, tail: 15 * FRAME })
    expect(spans.get('b')).toEqual({ pre: 15 * FRAME, post: 0, lead: 15 * FRAME, tail: 0 })
    expect(transitionAt(trs, 2 * F)).toBeNull()
    expect(transitionAt(trs, 3 * F)?.progress).toBeCloseTo(0.5, 6)
    expect(transitionAt(trs, 3.5 * F)).toBeNull()
  })
  it('el audio baja y sube a través del corte y no suena fuera del clip', () => {
    const trs = findTransitions([track([a, b])], FRAME)
    const spans = transitionSpans(trs)
    const tr = track([a, b])
    expect(audioGain(tr, a, 2.5 * F + 1, false, spans.get('a'))).toBeCloseTo(1, 2) // justo al empezar la ventana
    expect(audioGain(tr, a, 2.75 * F, false, spans.get('a'))).toBeCloseTo(0.5, 2)
    expect(audioGain(tr, b, 3.25 * F, false, spans.get('b'))).toBeCloseTo(0.5, 2)
    expect(audioGain(tr, a, 3.1 * F, false, spans.get('a'))).toBe(0) // el clip anterior ya acabó (aunque su video siga unos fotogramas)
  })
})

describe('shaders de plugins', () => {
  it('declara un uniforme por parámetro del esquema', () => {
    const decls = uniformDecls({
      properties: {
        amount: { type: 'number', default: 1 },
        key: { type: 'string', format: 'color', default: '#00ff00' },
        on: { type: 'boolean', default: true },
      },
    })
    expect(decls.split('\n')).toEqual(['uniform float u_amount;', 'uniform vec3 u_key;', 'uniform float u_on;'])
  })
  it('tamaño del cuadro ajustado al lienzo (contain)', () => {
    expect(fittedSize(320, 240, 640, 360)).toEqual([480, 360])
    expect(fittedSize(1920, 1080, 640, 360)).toEqual([640, 360])
    expect(fittedSize(100, 400, 640, 360)).toEqual([90, 360])
  })
})
