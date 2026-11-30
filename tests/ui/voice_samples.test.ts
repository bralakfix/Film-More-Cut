import { describe, expect, it } from 'vitest'
import { defaultVoiceName, sampleSeconds, saveSamplesBlocker, type VoiceSample } from '../../app/ui/src/modules/captions/VoiceSamples'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

const s = (seconds: number, speaker: string | null): VoiceSample => ({ set_id: 'a', segment_id: `${seconds}${speaker}`, duration: seconds * F, speaker })

describe('guardar una voz con subtítulos elegidos', () => {
  it('propone el hablante que más se repite en las muestras', () => {
    expect(defaultVoiceName([s(2, 'Mariluz'), s(3, 'Leonardo'), s(1, 'Leonardo'), s(2, null)])).toBe('Leonardo')
    expect(defaultVoiceName([s(2, null)])).toBe('')
  })

  it('cuenta como mucho 8 s de cada subtítulo, como el servicio', () => {
    expect(sampleSeconds([s(1.5, null), s(20, null)])).toBeCloseTo(9.5)
  })

  it('explica por qué aún no se puede guardar', () => {
    expect(saveSamplesBlocker([], 'Ana')).toMatch(/Muestra de voz/)
    expect(saveSamplesBlocker([s(3, null)], '  ')).toMatch(/de quién es la voz/)
    expect(saveSamplesBlocker([s(1.2, 'Ana')], 'Ana')).toMatch(/al menos 2 s/)
    expect(saveSamplesBlocker([s(1.2, 'Ana'), s(1.1, 'Ana')], 'Ana')).toBeNull()
  })
})
