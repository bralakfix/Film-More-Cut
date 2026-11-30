import { describe, expect, it } from 'vitest'
import type { Track } from '../../app/ui/src/api/generated/project'
import type { MediaItem } from '../../app/ui/src/api/types'
import { matchCandidates } from '../../app/ui/src/modules/color/match'
import { FLICKS_PER_SECOND as S } from '../../app/ui/src/shared/timebase'

const media = (id: string, kind: MediaItem['kind'], path: string) => ({ id, kind, path }) as MediaItem

describe('igualar color', () => {
  it('ofrece los clips con imagen no seleccionados, en orden de la línea de tiempo', () => {
    const byId = new Map([
      ['v', media('v', 'video', 'D:\\vid\\toma 1.mp4')],
      ['i', media('i', 'image', 'D:/fotos/cartel.png')],
      ['a', media('a', 'audio', 'D:/musica.mp3')],
    ])
    const tracks = [
      { id: 't1', kind: 'video', clips: [
        { id: 'c3', media_id: 'v', timeline_start: 75 * S, duration: S },
        { id: 'sel', media_id: 'v', timeline_start: 0, duration: S },
      ] },
      { id: 't2', kind: 'graphics', clips: [
        { id: 'c2', media_id: 'i', timeline_start: 5 * S, duration: S },
        { id: 'txt', media_id: null, timeline_start: 1 * S, duration: S },
      ] },
      { id: 't3', kind: 'music', clips: [{ id: 'c4', media_id: 'a', timeline_start: 2 * S, duration: S }] },
      { id: 't4', kind: 'audio', clips: [{ id: 'c5', media_id: 'v', timeline_start: 3 * S, duration: S }] }, // el sonido de un vídeo
    ] as Track[]
    expect(matchCandidates(tracks, new Set(['sel']), byId)).toEqual([
      { id: 'c2', label: 'cartel.png (0:05)' },
      { id: 'c3', label: 'toma 1.mp4 (1:15)' },
    ])
  })
})
