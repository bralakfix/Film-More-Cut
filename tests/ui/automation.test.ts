import { describe, expect, it } from 'vitest'
import rawCases from '../fixtures/automation_cases.json'
import type { Clip, Track } from '../../app/ui/src/api/types'
import { automated, ease, valueAt, type Keyframe } from '../../app/ui/src/render/automation'
import { audioGain, clipSpeed, mediaSeconds, visualStyle } from '../../app/ui/src/render/playerMath'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

interface Case {
  name: string
  points: Keyframe[]
  expected: [number, number][]
}
const cases = rawCases as unknown as Case[]

describe('keyframes: mismos vectores que el motor de Python', () => {
  for (const c of cases) {
    it(c.name, () => {
      for (const [t, want] of c.expected) expect(valueAt(c.points, t)).toBeCloseTo(want, 9)
    })
  }

  it('suavizaciones', () => {
    expect(ease(0.5, 'ease_in_out')).toBeCloseTo(0.5)
    expect(ease(0.5, 'ease_in')).toBe(0.25)
    expect(ease(0.5, 'ease_out')).toBe(0.75)
    expect(ease(0.9, 'hold')).toBe(0)
  })

  it('sin keyframes se usa el valor fijo', () => {
    expect(automated(undefined, 'opacity', F, 0.7)).toBe(0.7)
    expect(automated({ opacity: [] }, 'opacity', F, 0.7)).toBe(0.7)
    expect(automated({ opacity: [{ t: 0, v: 1 }, { t: 2 * F, v: 0 }] }, 'opacity', F, 0.7)).toBeCloseTo(0.5)
  })
})

const clip = (over: Partial<Clip> = {}): Clip => ({ id: 'c', timeline_start: 2 * F, duration: 4 * F, source_in: 10 * F, ...over }) as Clip
const track = (over: Partial<Track> = {}): Track => ({ id: 't', kind: 'audio', clips: [], ...over }) as Track

describe('reproductor con velocidad y keyframes', () => {
  it('velocidad: el instante del medio avanza según el factor y 0 congela el fotograma', () => {
    expect(clipSpeed(clip())).toBe(1)
    expect(clipSpeed(clip({ speed: { num: 3, den: 2 } }))).toBe(1.5)
    expect(mediaSeconds(clip(), 3 * F)).toBe(11)
    expect(mediaSeconds(clip({ speed: { num: 2, den: 1 } }), 3 * F)).toBe(12) // 1 s de montaje = 2 s de origen
    expect(mediaSeconds(clip({ speed: { num: 1, den: 2 } }), 4 * F)).toBe(11)
    expect(mediaSeconds(clip({ speed: { num: 0, den: 1 } }), 5 * F)).toBe(10) // congelado
  })

  it('volumen: los keyframes se suman al volumen fijo y a la pista; los fundidos siguen funcionando', () => {
    const c = clip({
      params: { volume_db: -6 },
      automation: { volume_db: [{ t: 0, v: 0, ease: 'linear' }, { t: 2 * F, v: -20, ease: 'linear' }] },
    })
    const tr = track({ volume_db: -4 })
    const db = (t: number) => 20 * Math.log10(audioGain(tr, c, t, false))
    expect(db(2 * F)).toBeCloseTo(-10, 6) // inicio del clip: 0 − 6 − 4
    expect(db(3 * F)).toBeCloseTo(-20, 6) // mitad: −10 − 6 − 4
    expect(db(5 * F)).toBeCloseTo(-30, 6) // después del último punto se mantiene −20
    expect(audioGain(track({ muted: true }), c, 3 * F, false)).toBe(0)
  })

  it('opacidad y posición con keyframes reemplazan al valor fijo', () => {
    const c = clip({
      params: { opacity: 0.5, x: 0.1 },
      automation: { opacity: [{ t: 0, v: 1 }, { t: 4 * F, v: 0 }], x: [{ t: 0, v: 0 }, { t: 4 * F, v: 0.4 }] },
    })
    const s = visualStyle(c, 4 * F) // a 2 s del inicio del clip: opacidad 0,5, x = 0,2
    expect(s.opacity).toBeCloseTo(0.5)
    expect(s.transform).toBe('translate(20%, 0%) scale(1)')
    expect(visualStyle(clip({ params: { opacity: 0.5 } }), 3 * F).opacity).toBe(0.5)
  })
})
