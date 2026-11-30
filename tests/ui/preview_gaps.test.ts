import { describe, expect, it } from 'vitest'
import type { Clip, PluginInfo, Track } from '../../app/ui/src/api/types'
import { gapsSummary, previewGaps } from '../../app/ui/src/modules/preview/previewGaps'
import { thumbAspect, thumbSegments } from '../../app/ui/src/modules/timeline/thumbs'

const F = 705_600_000
const clip = (id: string, startS: number, durS: number, params: Record<string, unknown> = {}): Clip =>
  ({ id, media_id: 'm', timeline_start: startS * F, source_in: 0, duration: durS * F, params }) as unknown as Clip
const track = (id: string, clips: Clip[], extra: Partial<Track> = {}): Track => ({ id, kind: 'video', name: id, clips, ...extra }) as unknown as Track
const plugins: Record<string, Partial<PluginInfo>> = {
  blur: { name: 'Desenfoque', preview: 'approximate' },
  deflicker: { name: 'Quitar parpadeo', preview: 'none' },
  sepia: { name: 'Sepia', preview: 'exact' },
}
const lookup = (id: string) => plugins[id] as PluginInfo | undefined

describe('Aviso de vista previa aproximada (A9-P7)', () => {
  it('solo cuenta lo que hay en el instante actual y no repite', () => {
    const tracks = [
      track('v1', [
        clip('a', 0, 5, { effects: [{ plugin: 'blur' }, { plugin: 'sepia' }, { plugin: 'deflicker', enabled: false }] }),
        clip('b', 5, 5, { effects: [{ plugin: 'deflicker' }], stabilize: true }),
      ]),
      track('v2', [clip('c', 0, 10, { effects: [{ plugin: 'blur' }], track_matte: 'alpha' })]),
      track('oculta', [clip('d', 0, 10, { stabilize: true })], { hidden: true }),
      track('a1', [clip('e', 0, 10, { denoise_db: 12 }), clip('f', 0, 10, { comp_ratio: 1 })]),
    ]
    expect(previewGaps(tracks, 2 * F, lookup)).toEqual([
      '«Desenfoque» (aproximado)',
      'máscara de pista',
      'procesado de sonido (filtros, ruido, compresor o voz)',
    ])
    expect(previewGaps(tracks, 6 * F, lookup)).toEqual([
      '«Quitar parpadeo» (solo al exportar)',
      'estabilizado',
      '«Desenfoque» (aproximado)',
      'máscara de pista',
      'procesado de sonido (filtros, ruido, compresor o voz)',
    ])
    expect(previewGaps(tracks, 20 * F, lookup)).toEqual([])
    // Silenciado no suena: su procesado no importa.
    expect(previewGaps([track('a', [clip('x', 0, 5, { voice_fx: 'robot', mute_audio: true })])], F, lookup)).toEqual([])
  })

  it('resume en una línea', () => {
    expect(gapsSummary(['a', 'b'])).toBe('a, b')
    expect(gapsSummary(['a', 'b', 'c', 'd', 'e'])).toBe('a, b, c y 2 más')
  })
})

describe('Miniaturas del clip (A9-P6)', () => {
  it('un tramo por miniatura de la tira, con su parte del clip', () => {
    // Medio de 100 s: 10 miniaturas de 10 s. Clip de 25 s desde el segundo 15, 500 px de ancho.
    const segs = thumbSegments(15 * F, 25 * F, 100 * F, 500)
    expect(segs.map((s) => s.index)).toEqual([1, 2, 3])
    expect(segs.map((s) => Math.round(s.left))).toEqual([0, 100, 300])
    expect(segs.map((s) => Math.round(s.width))).toEqual([100, 200, 200])
    // Como mucho 10 tramos aunque el clip sea el medio entero, y nada sin datos.
    expect(thumbSegments(0, 7200 * F, 7200 * F, 288_000)).toHaveLength(10)
    expect(thumbSegments(0, 0, 100 * F, 500)).toEqual([])
  })

  it('la proporción es la del video, girada si hace falta', () => {
    expect(thumbAspect({ width: 1920, height: 1080 })).toBeCloseTo(16 / 9)
    expect(thumbAspect({ width: 1920, height: 1080, rotation: 90 })).toBeCloseTo(9 / 16)
    expect(thumbAspect(null)).toBeCloseTo(16 / 9)
  })
})
