import { describe, expect, it } from 'vitest'
import type { Clip, Track } from '../../app/ui/src/api/types'
import {
  anySolo, audioGain, clipsAt, clipsNear, dbToGain, fadeFactor, mediaSeconds, visualStyle,
} from '../../app/ui/src/render/playerMath'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

const clip = (id: string, startS: number, durS: number, sourceInS = 0, params: Clip['params'] = {}): Clip => ({
  id, media_id: 'm', source_in: sourceInS * F, timeline_start: startS * F, duration: durS * F, params,
})
const track = (id: string, kind: Track['kind'], clips: Clip[], extra: Partial<Track> = {}): Track => ({ id, kind, clips, ...extra })

describe('clips activos', () => {
  const tracks = [track('v2', 'video', [clip('top', 1, 2)]), track('v1', 'video', [clip('a', 0, 2), clip('b', 2, 2)])]
  it('en cada instante, de la fila superior a la inferior', () => {
    expect(clipsAt(tracks, 1.5 * F).map((l) => l.clip.id)).toEqual(['top', 'a'])
    expect(clipsAt(tracks, 2 * F).map((l) => l.clip.id)).toEqual(['top', 'b'])
    expect(clipsAt(tracks, 4 * F)).toEqual([])
  })
  it('el final del clip es exclusivo (corte limpio entre clips contiguos)', () => {
    expect(clipsAt(tracks, 2 * F - 1).map((l) => l.clip.id)).toContain('a')
    expect(clipsAt(tracks, 2 * F).map((l) => l.clip.id)).not.toContain('a')
  })
  it('con anticipación incluye los que entran enseguida', () => {
    expect(clipsNear(tracks, 1.5 * F, 0.6 * F).map((l) => l.clip.id).sort()).toEqual(['a', 'b', 'top'])
    expect(clipsNear(tracks, 1.5 * F, 0.1 * F).map((l) => l.clip.id).sort()).toEqual(['a', 'top'])
  })
})

describe('tiempo del medio', () => {
  it('suma el desplazamiento dentro del clip al inicio del origen', () => {
    const c = clip('c', 10, 5, 3.5)
    expect(mediaSeconds(c, 10 * F)).toBe(3.5)
    expect(mediaSeconds(c, 12 * F)).toBe(5.5)
  })
})

describe('fundidos y volumen', () => {
  const c = clip('c', 0, 10, 0, { fade_in: 2 * F, fade_out: 4 * F })
  it('rampas lineales de entrada y salida', () => {
    expect(fadeFactor(c, 0)).toBe(0)
    expect(fadeFactor(c, 1 * F)).toBe(0.5)
    expect(fadeFactor(c, 5 * F)).toBe(1)
    expect(fadeFactor(c, 8 * F)).toBeCloseTo(0.5)
    expect(fadeFactor(c, 10 * F)).toBe(0)
  })
  it('dB a ganancia lineal', () => {
    expect(dbToGain(0)).toBe(1)
    expect(dbToGain(-20)).toBeCloseTo(0.1)
    expect(dbToGain(6)).toBeCloseTo(1.995, 2)
  })
  it('combina volumen del clip y de la pista', () => {
    const t = track('a', 'audio', [], { volume_db: -10 })
    expect(audioGain(t, clip('x', 0, 5, 0, { volume_db: -10 }), 2 * F, false)).toBeCloseTo(0.1)
  })
  it('silencio de pista, silencio de clip y solo', () => {
    const music = track('m', 'music', [], { muted: true })
    const voice = track('v', 'voice', [], { solo: true })
    const other = track('o', 'audio', [])
    const loud = clip('x', 0, 5)
    expect(audioGain(music, loud, F, false)).toBe(0)
    expect(audioGain(other, clip('y', 0, 5, 0, { mute_audio: true }), F, false)).toBe(0)
    expect(anySolo([music, voice, other])).toBe(true)
    expect(audioGain(voice, loud, F, true)).toBe(1)
    expect(audioGain(other, loud, F, true)).toBe(0)
    expect(anySolo([music, other])).toBe(false)
  })
})

describe('estilo visual', () => {
  it('escala, posición y opacidad con fundido', () => {
    const c = clip('c', 0, 4, 0, { scale: 0.5, x: 0.25, y: -0.1, opacity: 0.8, fade_in: 2 * F })
    const s = visualStyle(c, 1 * F)
    expect(s.transform).toBe('translate(25%, -10%) scale(0.5)')
    expect(s.opacity).toBeCloseTo(0.4)
    expect(visualStyle(clip('d', 0, 1), 0)).toEqual({ opacity: 1, transform: 'translate(0%, 0%) scale(1)' })
  })
})
