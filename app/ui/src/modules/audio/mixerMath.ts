// Mezclador (Fase 12): qué pistas salen y cómo se mueven los medidores. Lógica pura: se prueba sin React ni Web Audio.
import type { MediaItem, Track } from '../../api/types'

export const METER_FLOOR_DB = -60
export const METER_FALL_DB_PER_S = 24 // el medidor baja a esta velocidad (sube al instante), como un medidor de picos

/** Pistas con sonido: las de audio, música y voz, y las de vídeo con algún clip cuyo medio tenga audio. */
export function mixerTracks(tracks: Track[], mediaById: ReadonlyMap<string, MediaItem>): Track[] {
  return tracks.filter(
    (t) =>
      t.kind === 'audio' ||
      t.kind === 'music' ||
      t.kind === 'voice' ||
      (t.kind === 'video' && t.clips.some((c) => mediaById.get(c.media_id ?? '')?.probe.audio)),
  )
}

/** Pico lineal → dBFS (con suelo). */
export const peakDb = (peak: number): number => (peak > 0 ? Math.max(METER_FLOOR_DB, 20 * Math.log10(peak)) : METER_FLOOR_DB)

/** Altura del medidor (0–1) para un nivel en dB: lineal en dB entre el suelo y 0 dBFS. */
export const meterFraction = (db: number): number => Math.min(1, Math.max(0, (db - METER_FLOOR_DB) / -METER_FLOOR_DB))

/** Lo que muestra el medidor: sube al instante al pico nuevo y baja como mucho METER_FALL_DB_PER_S. */
export function meterStep(shownDb: number, peak: number, dtSeconds: number): number {
  return Math.max(peakDb(peak), shownDb - METER_FALL_DB_PER_S * dtSeconds, METER_FLOOR_DB)
}

/** «−3,5 dB», «0 dB», «+2 dB». */
export function dbText(db: number): string {
  const v = Math.round(db * 10) / 10
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toString().replace('.', ',')} dB`
}
