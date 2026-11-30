// Multicámara sin anidar (Fase 12): lógica pura de la sección del inspector. Cada trozo del programa es un clip con
// `params.multicam = {angles: [{media_id, shift}], angle}`; en el instante T del montaje la cámara k muestra el segundo
// (T − shift_k) de su archivo.
import type { Clip, MediaItem, Track } from '../../api/types'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'

export interface MulticamAngle {
  media_id: string
  shift: number
}
export interface Multicam {
  angles: MulticamAngle[]
  angle: number
}

export const multicamOf = (clip: Clip | undefined): Multicam | null =>
  ((clip?.params as Record<string, unknown> | undefined)?.multicam as Multicam | undefined) ?? null

/** Trozo multicámara de la pista bajo el instante `t` (o null). */
export function pieceAt(track: Track, t: number): Clip | null {
  return track.clips.find((c) => multicamOf(c) && c.timeline_start <= t && t < c.timeline_start + c.duration) ?? null
}

/** Segundo del archivo de esa cámara en el instante `t` del montaje. */
export const angleSeconds = (angle: MulticamAngle, t: number): number => (t - angle.shift) / F

/** ¿La cámara grabó el instante `t`? */
export function covers(angle: MulticamAngle, media: MediaItem | undefined, t: number): boolean {
  const s = angleSeconds(angle, t)
  return !!media && s >= 0 && s < (media.duration ?? 0) / F
}
