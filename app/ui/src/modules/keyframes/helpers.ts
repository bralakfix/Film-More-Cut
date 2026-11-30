// Utilidades puras de keyframes, velocidad y color del editor (sin DOM).
import type { Clip, ColorParams } from '../../api/types'
import { AUTOMATION_PARAMS, type Automation, type AutomationParam, type Ease, type Keyframe, automated, valueAt } from '../../render/automation'
import { clipSpeed } from '../../render/playerMath'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { cleanHsl, cleanWheels } from '../color/wheels'

export const EASE_LABEL: Record<Ease, string> = {
  linear: 'Lineal',
  ease_in: 'Entrada suave',
  ease_out: 'Salida suave',
  ease_in_out: 'Suave (S)',
  ease_in_cubic: 'Entrada cúbica',
  ease_out_cubic: 'Salida cúbica',
  ease_in_out_cubic: 'Cúbica (S)',
  bezier: 'Muy suave (S quíntica)',
  custom: 'Personalizada (Bézier)',
  hold: 'Escalón',
}

/** Genera el trazado SVG (`d`) de una curva de keyframes muestreada a lo largo de la duración del clip. */
export function curveSvgPath(
  points: Keyframe[],
  duration: number,
  width = 220,
  height = 44,
  samples = 48,
): { d: string; dots: { x: number; y: number }[] } {
  if (!points.length || duration <= 0) return { d: '', dots: [] }
  const vals = points.map((p) => p.v)
  let minV = Math.min(...vals)
  let maxV = Math.max(...vals)
  if (Math.abs(maxV - minV) < 1e-6) {
    minV -= 0.5
    maxV += 0.5
  }
  const pad = 4
  const w = Math.max(1, width - 2 * pad)
  const h = Math.max(1, height - 2 * pad)
  const toX = (t: number) => Math.round((pad + Math.max(0, Math.min(1, t / duration)) * w) * 10) / 10
  const toY = (v: number) => Math.round((pad + (1 - (v - minV) / (maxV - minV)) * h) * 10) / 10
  const parts: string[] = []
  const n = Math.max(2, samples)
  for (let i = 0; i <= n; i++) {
    const t = (duration * i) / n
    const v = valueAt(points, t)
    parts.push(`${i === 0 ? 'M' : 'L'}${toX(t)},${toY(v)}`)
  }
  const dots = points.map((p) => ({ x: toX(p.t), y: toY(p.v) }))
  return { d: parts.join(' '), dots }
}

export const PARAM_KEYS = Object.keys(AUTOMATION_PARAMS) as AutomationParam[]

/** Valor fijo de cada parámetro cuando el clip no lo cambia. */
const PARAM_DEFAULT: Partial<Record<AutomationParam, number>> = { opacity: 1, zoom: 1, focus_x: 0.5, focus_y: 0.5 }

/** Valor mostrado de un parámetro del clip en el instante `t` del montaje (con keyframes si los hay). */
export function effectiveValue(clip: Clip, param: AutomationParam, t: number): number {
  const rel = Math.min(Math.max(0, t - clip.timeline_start), clip.duration)
  const params = (clip.params ?? {}) as Record<string, unknown>
  const fixed = typeof params[param] === 'number' ? (params[param] as number) : (PARAM_DEFAULT[param] ?? 0)
  return automated(clip.automation as Automation | undefined, param, rel, param === 'volume_db' ? 0 : fixed)
}

/** Valor de la interfaz (en las unidades de `AUTOMATION_PARAMS`) ↔ valor guardado. */
export const toUi = (param: AutomationParam, v: number): number => Math.round(v * AUTOMATION_PARAMS[param].scale * 100) / 100
export const fromUi = (param: AutomationParam, v: number): number => v / AUTOMATION_PARAMS[param].scale

export function sortedPoints(clip: Clip, param: AutomationParam): Keyframe[] {
  const pts = (clip.automation as Automation | undefined)?.[param] ?? []
  return [...pts].sort((a, b) => a.t - b.t)
}

/** Instante del clip (flicks relativos) más cercano al cabezal, limitado al clip y redondeado al fotograma. */
export function playheadInClip(clip: Clip, t: number, frame: number): number {
  const rel = Math.min(Math.max(0, t - clip.timeline_start), clip.duration)
  return Math.round(rel / frame) * frame
}

export function formatSpeed(clip: Clip): string | null {
  const s = clipSpeed(clip)
  if (s === 1) return null
  if (s === 0) return 'congelado'
  return `${Number.isInteger(s) ? s : s.toFixed(2).replace(/0$/, '').replace('.', ',')}×`
}

/** Dónde cae un clic sobre el lienzo dentro del fotograma ORIGINAL (fracciones 0–1), teniendo en cuenta que el video se
 *  muestra «contenido» (sin recortar) con la relación de aspecto de su medio. Devuelve null si cae en las barras. */
export function pointInSource(
  box: { w: number; h: number },
  mediaAspect: number,
  px: number,
  py: number,
): { x: number; y: number } | null {
  if (box.w <= 0 || box.h <= 0 || mediaAspect <= 0) return null
  const boxAspect = box.w / box.h
  const shown = mediaAspect > boxAspect ? { w: box.w, h: box.w / mediaAspect } : { w: box.h * mediaAspect, h: box.h }
  const left = (box.w - shown.w) / 2
  const top = (box.h - shown.h) / 2
  const x = (px - left) / shown.w
  const y = (py - top) / shown.h
  return x < 0 || x > 1 || y < 0 || y > 1 ? null : { x, y }
}

const COLOR_KEYS = ['exposure', 'temperature', 'tint', 'shadows', 'highlights', 'contrast', 'saturation'] as const
export type ColorKey = (typeof COLOR_KEYS)[number]

export const COLOR_CONTROLS: { key: ColorKey; label: string; min: number; max: number; step: number; unit: string; hint?: string }[] = [
  { key: 'exposure', label: 'Exposición', min: -3, max: 3, step: 0.05, unit: 'EV' },
  { key: 'temperature', label: 'Temperatura', min: -100, max: 100, step: 1, unit: '', hint: 'azul ← → naranja' },
  { key: 'tint', label: 'Matiz', min: -100, max: 100, step: 1, unit: '', hint: 'verde ← → magenta' },
  { key: 'shadows', label: 'Sombras', min: -100, max: 100, step: 1, unit: '' },
  { key: 'highlights', label: 'Altas luces', min: -100, max: 100, step: 1, unit: '' },
  { key: 'contrast', label: 'Contraste', min: -100, max: 100, step: 1, unit: '' },
  { key: 'saturation', label: 'Saturación', min: -100, max: 100, step: 1, unit: '' },
]

/** Color sin los valores por defecto (lo que se guarda en el proyecto). */
export function cleanColor(color: ColorParams): ColorParams {
  const out: ColorParams = {}
  for (const k of COLOR_KEYS) if (typeof color[k] === 'number' && color[k] !== 0) out[k] = color[k] as number
  if (typeof color.lut === 'string' && color.lut) {
    out.lut = color.lut
    if (typeof color.lut_strength === 'number' && color.lut_strength !== 1) out.lut_strength = color.lut_strength
  }
  if (Array.isArray(color.curve) && color.curve.some((p) => Math.abs(p[0] - p[1]) > 1e-9)) out.curve = color.curve
  const wheels = cleanWheels(color.wheels)
  if (wheels) out.wheels = wheels
  const hsl = cleanHsl(color.hsl)
  if (hsl) out.hsl = hsl
  return out
}

export const colorIsEmpty = (color: ColorParams): boolean => Object.keys(cleanColor(color)).length === 0

export const secondsLabel = (flicks: number): string => (flicks / F).toFixed(2).replace('.', ',')
