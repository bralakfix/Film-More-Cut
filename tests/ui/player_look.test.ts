import { describe, expect, it } from 'vitest'
import { lookKey } from '../../app/ui/src/render/player'

const canvas = { width: 1920, height: 1080 }
const color = { saturation: 1.2 }

describe('Vista previa: no volver a dibujar lo mismo (A9-P5)', () => {
  it('reproduciendo, la clave cambia con cada fotograma presentado, no con cada tick del reloj', () => {
    const a = lookKey({ time: 1.0, paused: false, frames: 30 }, { color }, false, canvas)
    expect(lookKey({ time: 1.016, paused: false, frames: 30 }, { color }, false, canvas)).toBe(a) // mismo fotograma
    expect(lookKey({ time: 1.033, paused: false, frames: 31 }, { color }, false, canvas)).not.toBe(a)
  })

  it('en pausa o sin contador de fotogramas, manda el tiempo del video', () => {
    expect(lookKey({ time: 2, paused: true, frames: 5 }, {}, false, canvas)).not.toBe(lookKey({ time: 3, paused: true, frames: 5 }, {}, false, canvas))
    expect(lookKey({ time: 2, paused: false }, {}, false, canvas)).not.toBe(lookKey({ time: 2.02, paused: false }, {}, false, canvas))
  })

  it('cualquier cambio de ajustes, del antes/después o del tamaño obliga a redibujar', () => {
    const v = { time: 1, paused: true }
    const base = lookKey(v, { color }, false, canvas)
    expect(lookKey(v, { color: { saturation: 1.3 } }, false, canvas)).not.toBe(base)
    expect(lookKey(v, { color, effects: [{ plugin: 'blur' }] }, false, canvas)).not.toBe(base)
    expect(lookKey(v, { color, mask: { shape: 'ellipse' } }, false, canvas)).not.toBe(base)
    expect(lookKey(v, { color }, true, canvas)).not.toBe(base)
    expect(lookKey(v, { color }, false, { width: 1080, height: 1920 })).not.toBe(base)
    expect(lookKey(v, { color, volume_db: -3 }, false, canvas)).toBe(base) // el sonido no cambia la imagen
    expect(lookKey(null, { color }, false, canvas)).toBe(lookKey(null, { color }, false, canvas)) // imagen fija
  })
})
