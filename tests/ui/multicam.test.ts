import { describe, expect, it } from 'vitest'
import type { Clip, MediaItem, Track } from '../../app/ui/src/api/types'
import { angleSeconds, covers, multicamOf, pieceAt } from '../../app/ui/src/modules/inspector/multicam'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

const angles = [{ media_id: 'a', shift: 0 }, { media_id: 'b', shift: 6.5 * F }, { media_id: 'c', shift: -3 * F }]
const piece = (id: string, start: number, dur: number, angle: number) =>
  ({ id, media_id: angles[angle].media_id, timeline_start: start * F, duration: dur * F, params: { multicam: { angles, angle } } }) as unknown as Clip

describe('multicámara', () => {
  it('encuentra el trozo bajo el cabezal', () => {
    const track = { id: 'v', kind: 'video', clips: [piece('p1', 0, 10, 0), piece('p2', 10, 20, 1), { id: 'x', timeline_start: 40 * F, duration: F } as Clip] } as Track
    expect(pieceAt(track, 3 * F)?.id).toBe('p1')
    expect(pieceAt(track, 10 * F)?.id).toBe('p2')
    expect(pieceAt(track, 40 * F)).toBeNull() // un clip normal no cuenta
    expect(multicamOf(track.clips[1])?.angle).toBe(1)
  })

  it('cada cámara en su segundo y solo donde grabó', () => {
    expect(angleSeconds(angles[1], 10 * F)).toBe(3.5) // B empezó 6,5 s después
    expect(angleSeconds(angles[2], 10 * F)).toBe(13) // C, 3 s antes
    const c = { id: 'c', duration: 25 * F } as MediaItem
    expect(covers(angles[2], c, 21 * F)).toBe(true)
    expect(covers(angles[2], c, 22 * F)).toBe(false) // C acaba en el segundo 25 de su archivo
    expect(covers(angles[1], { id: 'b', duration: 30 * F } as MediaItem, 5 * F)).toBe(false) // antes de que empezara
  })
})
