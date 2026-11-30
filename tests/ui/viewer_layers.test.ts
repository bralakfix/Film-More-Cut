import { describe, expect, it } from 'vitest'
import { layerMove, nextInStack, sameSpot, stackTarget } from '../../app/ui/src/modules/preview/layerMath'
import { layerZ, restack } from '../../app/ui/src/render/playerMath'

describe('capa de cada pista en el visor', () => {
  it('la fila de arriba se dibuja encima', () => {
    expect(Number(layerZ(0))).toBeGreaterThan(Number(layerZ(1)))
  })

  it('al cambiar de fila, el elemento y sus lienzos de color y efectos pasan a la capa nueva', () => {
    const video = { style: { zIndex: layerZ(2) } }
    const grader = { style: { zIndex: layerZ(2) } }
    expect(restack([video, grader, undefined], 0)).toBe(true)
    expect([video.style.zIndex, grader.style.zIndex]).toEqual([layerZ(0), layerZ(0)])
    expect(restack([video, grader, null], 0)).toBe(false) // ya estaban bien: no se toca nada
  })
})

describe('Alt+clic recorre los gráficos bajo el puntero', () => {
  const stack = ['arriba', 'medio', 'abajo']
  const sel = (id: string | null) => (x: string) => x === id

  it('empieza por el de arriba, o por el de debajo si el de arriba ya estaba elegido', () => {
    expect(nextInStack(stack, sel(null), false)).toBe('arriba')
    expect(nextInStack(stack, sel('arriba'), false)).toBe('medio')
    expect(nextInStack(stack, sel('otro'), false)).toBe('arriba')
  })

  it('siguiendo el recorrido baja uno cada vez y tras el último vuelve arriba', () => {
    expect(nextInStack(stack, sel('arriba'), true)).toBe('medio')
    expect(nextInStack(stack, sel('medio'), true)).toBe('abajo')
    expect(nextInStack(stack, sel('abajo'), true)).toBe('arriba')
  })

  it('al empezar de nuevo, un elegido de en medio no cuenta: vuelve arriba', () => {
    expect(nextInStack(stack, sel('medio'), false)).toBe('arriba')
  })

  it('con uno solo o ninguno', () => {
    expect(nextInStack(['solo'], sel('solo'), false)).toBe('solo')
    expect(nextInStack([], sel(null), true)).toBeNull()
  })

  it('el recorrido se reinicia si cambia el punto, el instante o el proyecto', () => {
    const a = { x: 100, y: 100, time: 5, version: 3 }
    expect(sameSpot(null, a)).toBe(false)
    expect(sameSpot(a, { ...a, x: 102, y: 97 })).toBe(true)
    expect(sameSpot(a, { ...a, x: 104 })).toBe(false)
    expect(sameSpot(a, { ...a, time: 6 })).toBe(false)
    expect(sameSpot(a, { ...a, version: 4 })).toBe(false)
  })

  it('arrastrar con Alt y el menú actúan sobre el elegido si está bajo el puntero; si no, sobre el de arriba', () => {
    expect(stackTarget(stack, sel('medio'))).toBe('medio')
    expect(stackTarget(stack, sel('otro'))).toBe('arriba')
    expect(stackTarget([], sel(null))).toBeNull()
  })
})

describe('Traer adelante / Enviar atrás', () => {
  const tracks = [
    { id: 'g1', kind: 'graphics' },
    { id: 'a1', kind: 'audio' },
    { id: 'g2', kind: 'graphics' },
    { id: 'v1', kind: 'video' },
    { id: 'a2', kind: 'audio' },
  ]
  // `track.move` quita la pista y la inserta en el índice: así se comprueba el orden que queda.
  const apply = (list: typeof tracks, id: string, index: number) => {
    const rest = list.filter((t) => t.id !== id)
    rest.splice(index, 0, list.find((t) => t.id === id)!)
    return rest.map((t) => t.id)
  }

  it('sube una posición visible saltando las pistas de audio', () => {
    const m = layerMove(tracks, 'g2', 'front')
    expect(m).toEqual({ ok: true, index: 0 })
    if (m.ok) expect(apply(tracks, 'g2', m.index)).toEqual(['g2', 'g1', 'a1', 'v1', 'a2'])
  })

  it('baja una posición visible saltando las pistas de audio', () => {
    const m = layerMove(tracks, 'g1', 'back')
    expect(m).toEqual({ ok: true, index: 2 })
    if (m.ok) expect(apply(tracks, 'g1', m.index)).toEqual(['a1', 'g2', 'g1', 'v1', 'a2'])
    const v = layerMove(tracks, 'g2', 'back')
    if (v.ok) expect(apply(tracks, 'g2', v.index)).toEqual(['g1', 'a1', 'v1', 'g2', 'a2'])
  })

  it('en el extremo no hay adonde ir (las pistas de audio no cuentan)', () => {
    expect(layerMove(tracks, 'g1', 'front')).toEqual({ ok: false, reason: 'edge' })
    expect(layerMove(tracks, 'v1', 'back')).toEqual({ ok: false, reason: 'edge' })
    expect(layerMove(tracks, 'nada', 'back')).toEqual({ ok: false, reason: 'edge' })
  })

  it('no separa una máscara de pista de su clip (la pista de encima hace de máscara, como en la exportación)', () => {
    const matte = { params: { track_matte: { mode: 'alpha' } } }
    // m1 (la máscara) justo encima de v1, que la usa; g1 arriba del todo y g2 debajo.
    const list = [
      { id: 'g1', kind: 'graphics', clips: [] },
      { id: 'm1', kind: 'graphics', clips: [] },
      { id: 'v1', kind: 'video', name: 'Vídeo enmascarado', clips: [matte] },
      { id: 'g2', kind: 'graphics', clips: [] },
    ]
    // Subir v1 o bajar m1 los separaría; subir g2 lo metería entre ellos.
    expect(layerMove(list, 'v1', 'front')).toEqual({ ok: false, reason: 'matte', trackName: 'Vídeo enmascarado' })
    expect(layerMove(list, 'm1', 'back')).toEqual({ ok: false, reason: 'matte', trackName: 'Vídeo enmascarado' })
    expect(layerMove(list, 'g2', 'front')).toEqual({ ok: false, reason: 'matte', trackName: 'Vídeo enmascarado' })
    // Bajar g1 la dejaría entre m1 y v1 (también se separan).
    expect(layerMove(list, 'g1', 'back')).toEqual({ ok: false, reason: 'matte', trackName: 'Vídeo enmascarado' })
    // Lo que no toca la pareja se puede mover.
    const free = [{ id: 'x', kind: 'graphics', clips: [] }, ...list]
    expect(layerMove(free, 'x', 'back').ok).toBe(true)
    // Una pista oculta no usa máscara en la exportación: no bloquea nada.
    const hidden = list.map((t) => (t.id === 'v1' ? { ...t, hidden: true } : t))
    expect(layerMove(hidden, 'g2', 'front').ok).toBe(true)
  })

  it('no se reordena una pista bloqueada ni se cambia de sitio con una bloqueada', () => {
    const locked = tracks.map((t) => (t.id === 'g1' ? { ...t, locked: true, name: 'Gráficos 1' } : t))
    expect(layerMove(locked, 'g1', 'back')).toEqual({ ok: false, reason: 'locked', trackName: 'Gráficos 1' })
    expect(layerMove(locked, 'g2', 'front')).toEqual({ ok: false, reason: 'locked', trackName: 'Gráficos 1' })
    expect(layerMove(locked, 'g2', 'back')).toEqual({ ok: true, index: 3 })
  })
})
