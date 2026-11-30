import { describe, expect, it } from 'vitest'
import type { CommentItem } from '../../app/ui/src/api/types'
import { draggedTime, groupBubbles, LABEL_MAX_PX, layoutBubbles, popoverLeft } from '../../app/ui/src/modules/timeline/commentLaneMath'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

const rate = { num: 30, den: 1 }
const frame = F / 30
const comment = (id: string, seconds: number): CommentItem => ({
  id, text: `comentario ${id}`, type: 'general', status: 'pending', result: null, created_at: '', project_version: 1,
  timeline_time: seconds * F, time: seconds * F, orphaned: false,
})

describe('franja de comentarios', () => {
  it('coloca las burbujas por su instante y el texto no pisa la siguiente', () => {
    // 60 px/s: a 0 s, 1 s y 10 s → x = 0, 60, 600
    const [a, b, c] = layoutBubbles([comment('c', 10), comment('a', 0), comment('b', 1)], 60)
    expect([a.comment.id, b.comment.id, c.comment.id]).toEqual(['a', 'b', 'c'])
    expect([a.x, b.x, c.x]).toEqual([0, 60, 600])
    expect(a.labelPx).toBe(60 - 14 - 6) // hasta la siguiente burbuja, con su separación
    expect(b.labelPx).toBe(LABEL_MAX_PX) // hay sitio: el máximo
    expect(c.labelPx).toBe(LABEL_MAX_PX) // la última, el máximo
  })

  it('sin sitio para leerlo, solo se ve la burbuja', () => {
    const [a] = layoutBubbles([comment('a', 0), comment('b', 0.5)], 60) // 30 px entre ambas
    expect(a.labelPx).toBe(0)
  })

  it('arrastrar ajusta a fotograma, al imán y nunca antes del inicio', () => {
    // 100 px/s: 37 px = 0,37 s → fotograma 11 (0,3667 s)
    expect(draggedTime(0, 37, 100, rate, [], 0)).toBe(11 * frame)
    // con imán a 1 s y umbral de 0,1 s, 0,95 s cae en 1 s
    expect(draggedTime(0, 95, 100, rate, [F], F / 10)).toBe(F)
    // sin imán se queda en su fotograma
    expect(draggedTime(0, 95, 100, rate, [F], 0)).toBe(Math.round(0.95 * 30) * frame)
    expect(draggedTime(2 * F, -500, 100, rate, [], 0)).toBe(0)
  })

  it('un comentario sobre un tramo ocupa su duración real; uno de un punto, nada', () => {
    // 60 px/s: un tramo de 1,3 s mide 78 px; el punto siguiente, a 2 s, conserva su sitio.
    const [a, b] = layoutBubbles([{ ...comment('a', 0), duration: 1.3 * F, end: 1.3 * F }, comment('b', 2)], 60)
    expect(a.rangePx).toBeCloseTo(78)
    expect(b.rangePx).toBe(0)
    expect(b.x).toBe(120)
  })

  it('el editor flotante no se sale de la ventana', () => {
    expect(popoverLeft(500, 300, 0, 1600)).toBe(488)
    expect(popoverLeft(1500, 300, 0, 1600)).toBe(1296)
    expect(popoverLeft(-50, 300, 0, 1600)).toBe(4)
  })
})

describe('burbujas que se pisan (etapa 7 original, C3)', () => {
  const ids = (groups: ReturnType<typeof groupBubbles>) => groups.map((g) => g.items.map((b) => b.comment.id).join('+'))

  it('las del mismo instante van en una', () => {
    const groups = groupBubbles(layoutBubbles([comment('a', 2), comment('b', 2), comment('c', 2), comment('d', 5)], 60))
    expect(ids(groups)).toEqual(['a+b+c', 'd'])
    expect(groups[0].x).toBe(120)
  })

  it('se agrupa según la escala: lo que se pisa de lejos se separa al acercar', () => {
    const list = [comment('a', 0), comment('b', 0.1), comment('c', 0.3)]
    expect(ids(groupBubbles(layoutBubbles(list, 60)))).toEqual(['a+b', 'c']) // 6 px y 18 px de la primera
    expect(ids(groupBubbles(layoutBubbles(list, 20)))).toEqual(['a+b+c']) // 2 px y 6 px
    expect(ids(groupBubbles(layoutBubbles(list, 200)))).toEqual(['a', 'b', 'c']) // 20 px y 60 px
  })

  it('una sola burbuja no cambia nada', () => {
    const layout = layoutBubbles([comment('a', 0), comment('b', 10)], 60)
    const groups = groupBubbles(layout)
    expect(ids(groups)).toEqual(['a', 'b'])
    expect(groups.map((g) => g.labelPx)).toEqual(layout.map((b) => b.labelPx))
  })

  it('el texto de un grupo llega como mucho hasta el grupo siguiente', () => {
    const groups = groupBubbles(layoutBubbles([comment('a', 0), comment('b', 0), comment('c', 2)], 60))
    expect(groups[0].labelPx).toBe(120 - 14 - 6)
    expect(groups[1].labelPx).toBe(LABEL_MAX_PX)
  })

  it('el comentario que se arrastra nunca se agrupa (sigue viéndose mientras se mueve)', () => {
    const layout = layoutBubbles([comment('a', 2), comment('b', 2), comment('c', 2)], 60)
    expect(ids(groupBubbles(layout, 'b'))).toEqual(['a', 'b', 'c'])
    expect(ids(groupBubbles(layout, 'a'))).toEqual(['a', 'b+c'])
  })

  it('no modifica los comentarios', () => {
    const list = [comment('a', 2), comment('b', 2)]
    const copy = JSON.parse(JSON.stringify(list))
    groupBubbles(layoutBubbles(list, 60))
    expect(list).toEqual(copy)
  })
})
