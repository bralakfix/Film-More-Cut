// Efectos por tramo (etapa 12 del plan A–H): color, volumen o velocidad solo entre dos instantes de un clip.
// El servicio corta el clip en los bordes (operación `clip.range_effect`, un solo paso de deshacer) y marca las piezas;
// aquí se listan esas marcas como efectos y se quitan con `clip.range_effect_remove`.

export type RangeKind = 'color' | 'volume' | 'speed'

export interface RangeMark {
  id: string
  kind: RangeKind
}

interface ClipLike {
  id: string
  timeline_start: number
  duration: number
  params?: Record<string, unknown>
  speed?: { num: number; den: number }
  range_effects?: RangeMark[]
}

export interface RangeEffect {
  id: string
  kind: RangeKind
  start: number
  end: number
  clipIds: string[]
  value: unknown
}

export const KIND_LABELS: Record<RangeKind, string> = { color: 'Color', volume: 'Volumen', speed: 'Velocidad' }

/** Ajustes de color que se SUMAN al color del tramo (los mismos pasos que usa la IA de comentarios, más blanco y negro). */
export const COLOR_PRESETS: { key: string; label: string; value: Record<string, number> }[] = [
  { key: 'brighter', label: 'Más brillo', value: { exposure: 0.5 } },
  { key: 'darker', label: 'Menos brillo', value: { exposure: -0.5 } },
  { key: 'contrast', label: 'Más contraste', value: { contrast: 25 } },
  { key: 'saturation', label: 'Más saturación', value: { saturation: 30 } },
  { key: 'bw', label: 'Blanco y negro', value: { saturation: -100 } },
  { key: 'warm', label: 'Más cálido', value: { temperature: 25 } },
  { key: 'cool', label: 'Más frío', value: { temperature: -25 } },
]

/** Tramo inicial: desde el cabezal (si está dentro del clip; si no, desde el principio) y hasta 2 s después, sin salir del clip. */
export function defaultRange(clipStart: number, clipEnd: number, playhead: number, second: number): [number, number] {
  const start = playhead >= clipStart && playhead < clipEnd - second / 10 ? playhead : clipStart
  return [start, Math.min(clipEnd, start + 2 * second)]
}

/** Efectos por tramo de todo el montaje, uno por id, con su tramo completo y sus clips. */
export function listEffects(tracks: { clips: ClipLike[] }[]): RangeEffect[] {
  const map = new Map<string, RangeEffect>()
  for (const t of tracks) {
    for (const c of t.clips) {
      for (const m of c.range_effects ?? []) {
        const end = c.timeline_start + c.duration
        const e = map.get(m.id) ?? { id: m.id, kind: m.kind, start: c.timeline_start, end, clipIds: [], value: undefined }
        e.start = Math.min(e.start, c.timeline_start)
        e.end = Math.max(e.end, end)
        e.clipIds.push(c.id)
        if (e.value === undefined) {
          e.value = m.kind === 'color' ? c.params?.color : m.kind === 'volume' ? c.params?.volume_db : c.speed ? c.speed.num / c.speed.den : 1
        }
        map.set(m.id, e)
      }
    }
  }
  return [...map.values()].sort((a, b) => a.start - b.start || a.kind.localeCompare(b.kind))
}

/** Valor legible del efecto: «−12 dB», «200 %», «exposición +0,5». */
export function valueLabel(e: RangeEffect): string {
  if (e.kind === 'volume' && typeof e.value === 'number') return `${e.value > 0 ? '+' : ''}${e.value.toLocaleString('es-ES')} dB`
  if (e.kind === 'speed' && typeof e.value === 'number') return `${Math.round(e.value * 100)} %`
  if (e.kind === 'color' && e.value && typeof e.value === 'object') {
    const names: Record<string, string> = { exposure: 'exposición', contrast: 'contraste', saturation: 'saturación', temperature: 'temperatura' }
    return Object.entries(e.value as Record<string, number>)
      .filter(([k]) => k in names)
      .map(([k, v]) => `${names[k]} ${v > 0 ? '+' : ''}${v.toLocaleString('es-ES')}`)
      .join(', ') || 'color'
  }
  return ''
}
