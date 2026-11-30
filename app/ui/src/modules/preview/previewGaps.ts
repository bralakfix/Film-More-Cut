import type { Clip, PluginInfo, Track } from '../../api/types'

/** Ajustes de sonido que la vista previa no aplica (solo se oyen al exportar): el visor hace volumen, panorámica y el
 * ecualizador paramétrico (`eq_bands`), no estos. */
const AUDIO_EXPORT_ONLY = ['highpass_hz', 'lowpass_hz', 'hum_hz', 'denoise_db', 'eq_low_db', 'eq_mid_db', 'eq_high_db']

/** Lo que el visor no puede mostrar tal cual en el instante `t` (A9-P7): efectos aproximados o que solo se ven al
 * exportar, la máscara de pista, el estabilizado y el procesado de sonido. Sin repetidos y en el orden de las pistas. */
export function previewGaps(tracks: Track[], t: number, plugin: (id: string) => PluginInfo | undefined): string[] {
  const out: string[] = []
  const add = (s: string) => {
    if (!out.includes(s)) out.push(s)
  }
  for (const track of tracks) {
    if (track.hidden) continue
    for (const clip of track.clips) {
      if (!(clip.timeline_start <= t && t < clip.timeline_start + clip.duration)) continue
      clipGaps(clip, plugin).forEach(add)
    }
  }
  return out
}

function clipGaps(clip: Clip, plugin: (id: string) => PluginInfo | undefined): string[] {
  const p = (clip.params ?? {}) as Record<string, unknown>
  const gaps: string[] = []
  const effects = Array.isArray(p.effects) ? (p.effects as { plugin: string; enabled?: boolean }[]) : []
  for (const e of effects) {
    if (e.enabled === false) continue
    const info = plugin(e.plugin)
    const name = info?.name ?? e.plugin
    if (info?.preview === 'none') gaps.push(`«${name}» (solo al exportar)`)
    else if (info?.preview === 'approximate') gaps.push(`«${name}» (aproximado)`)
  }
  if (p.track_matte) gaps.push('máscara de pista')
  if (p.stabilize) gaps.push('estabilizado')
  const sound =
    AUDIO_EXPORT_ONLY.some((k) => typeof p[k] === 'number' && p[k] !== 0) ||
    (typeof p.comp_ratio === 'number' && p.comp_ratio > 1) ||
    (typeof p.voice_fx === 'string' && p.voice_fx !== '')
  if (sound && p.mute_audio !== true) gaps.push('procesado de sonido (filtros, ruido, compresor o voz)')
  return gaps
}

/** Texto corto del aviso: hasta tres cosas y «y N más». */
export function gapsSummary(gaps: string[]): string {
  if (gaps.length <= 3) return gaps.join(', ')
  return `${gaps.slice(0, 3).join(', ')} y ${gaps.length - 3} más`
}
