// Igualar color (Fase 12): los clips que pueden servir de referencia. Lógica pura: se prueba sin React.
import type { Clip, Track } from '../../api/generated/project'
import type { MediaItem } from '../../api/types'
import { fileName } from '../../shared/media'
import { flicksToSeconds } from '../../shared/timebase'

export interface MatchCandidate {
  id: string
  label: string
}

function clock(flicks: number): string {
  const s = Math.floor(flicksToSeconds(flicks))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

const SOUND_TRACKS = new Set(['audio', 'music', 'voice'])

/** Clips con imagen que no están seleccionados, en orden de la línea de tiempo: «nombre (m:ss)». Los de las pistas de
 * sonido no cuentan aunque su medio sea un vídeo. */
export function matchCandidates(tracks: Track[], selected: ReadonlySet<string>, mediaById: ReadonlyMap<string, MediaItem>): MatchCandidate[] {
  const clips: { clip: Clip; media: MediaItem }[] = []
  for (const t of tracks) {
    if (SOUND_TRACKS.has(t.kind)) continue
    for (const c of t.clips) {
      const m = mediaById.get(c.media_id ?? '')
      if (m && m.kind !== 'audio' && !selected.has(c.id)) clips.push({ clip: c, media: m })
    }
  }
  clips.sort((a, b) => a.clip.timeline_start - b.clip.timeline_start)
  return clips.map(({ clip, media }) => ({ id: clip.id, label: `${fileName(media.path)} (${clock(clip.timeline_start)})` }))
}
