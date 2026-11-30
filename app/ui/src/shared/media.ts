// Presentación de medios: textos legibles a partir de los metadatos y del estado de los derivados.
import type { DerivedKind, DerivedState, MediaItem, ProbeInfo } from '../api/types'
import { formatTimecode, type Rate } from './timebase'

export const DEFAULT_RATE: Rate = { num: 30, den: 1 }

export function mediaRate(probe: ProbeInfo): Rate {
  return probe.video?.fps ?? DEFAULT_RATE
}

export function fileName(path: string): string {
  return path.split(/[\\/]/).pop() ?? path
}

export function formatFps(rate: Rate): string {
  const value = rate.num / rate.den
  return Number.isInteger(value) ? String(value) : value.toFixed(2).replace('.', ',')
}

export function describe(probe: ProbeInfo): string {
  const parts: string[] = []
  if (probe.video) {
    parts.push(`${probe.video.width}×${probe.video.height}`)
    if (probe.video.fps && probe.kind === 'video') parts.push(`${formatFps(probe.video.fps)} fps`)
    parts.push(probe.video.codec.toUpperCase())
  }
  if (probe.audio) {
    const ch = probe.audio.channels === 1 ? 'mono' : probe.audio.channels === 2 ? 'estéreo' : `${probe.audio.channels} canales`
    parts.push(`${probe.audio.codec.toUpperCase()} ${ch}`)
    if (probe.audio.sample_rate) parts.push(`${probe.audio.sample_rate / 1000} kHz`)
  }
  return parts.join(' · ')
}

export function durationLabel(item: MediaItem): string {
  if (item.duration == null) return 'Imagen'
  return formatTimecode(item.duration, mediaRate(item.probe))
}

const KIND_LABEL: Record<DerivedKind, string> = {
  thumbs: 'Miniaturas',
  waveform: 'Forma de onda',
  proxy: 'Proxy',
}

/** Primer derivado que necesita atención (fallo, en curso o pendiente), para mostrarlo en la biblioteca. */
export function derivedSummary(item: MediaItem): { text: string; tone: string; kind?: DerivedKind } | null {
  if (!item.online) return { text: 'Archivo no encontrado', tone: 'bad' }
  const entries = Object.entries(item.derived) as [DerivedKind, DerivedState][]
  const failed = entries.find(([, d]) => d.state === 'failed' || d.state === 'cancelled')
  if (failed) {
    const [kind, d] = failed
    const reason = d.state === 'cancelled' ? 'cancelado' : (d.error?.user_message ?? 'falló')
    return { text: `${KIND_LABEL[kind]}: ${reason}`, tone: 'bad', kind }
  }
  const running = entries.find(([, d]) => d.state === 'running')
  if (running) {
    const [kind, d] = running
    return { text: `${KIND_LABEL[kind]} ${Math.round((d.progress ?? 0) * 100)} %`, tone: 'warn', kind }
  }
  const pending = entries.find(([, d]) => d.state === 'pending' || d.state === 'missing')
  if (pending) return { text: `${KIND_LABEL[pending[0]]} en cola`, tone: 'info', kind: pending[0] }
  return null
}
