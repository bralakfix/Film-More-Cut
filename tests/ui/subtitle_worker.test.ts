import { describe, expect, it, vi } from 'vitest'

describe('trabajador de la vista previa de subtítulos', () => {
  it('crea los lienzos sin «desynchronized» (en Windows con GPU dejaba el vídeo en negro)', async () => {
    const seen: unknown[] = []
    class FakeOffscreenCanvas {
      getContext(type: string, options?: unknown) {
        seen.push([type, options])
        return null
      }
    }
    vi.stubGlobal('OffscreenCanvas', FakeOffscreenCanvas)
    await import('../../app/ui/src/render/subtitleWorkerPatch')
    // Como los dibujantes de JASSUB (WebGL2, WebGL1 y 2D): todos piden desynchronized: true.
    new FakeOffscreenCanvas().getContext('webgl2', { alpha: true, premultipliedAlpha: true, desynchronized: true })
    new FakeOffscreenCanvas().getContext('2d', { alpha: true, desynchronized: true })
    new FakeOffscreenCanvas().getContext('webgl2')
    expect(seen).toEqual([
      ['webgl2', { alpha: true, premultipliedAlpha: true, desynchronized: false }],
      ['2d', { alpha: true, desynchronized: false }],
      ['webgl2', undefined],
    ])
    vi.unstubAllGlobals()
  })
})
