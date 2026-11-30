// Keyframes de un clip: la MISMA interpolación que el motor (engine/automation.py); se prueba con los mismos vectores.
// Tiempos en flicks relativos al inicio del clip.
export type Ease =
  | 'linear'
  | 'hold'
  | 'ease_in'
  | 'ease_out'
  | 'ease_in_out'
  | 'ease_in_cubic'
  | 'ease_out_cubic'
  | 'ease_in_out_cubic'
  | 'bezier'
  | 'custom'

export interface Keyframe {
  t: number
  v: number
  ease?: Ease
  /** Curva Bézier editable (ease = 'custom'): [x1, y1, x2, y2], como cubic-bezier de CSS. */
  curve?: [number, number, number, number]
}

/** Bézier cúbica de (0, 0) a (1, 1): se busca s con x(s) = u (Newton y, si no converge, bisección) y se devuelve y(s).
 * La misma que el motor (automation.cubic_bezier). */
export function cubicBezier(u: number, [x1, y1, x2, y2]: readonly number[]): number {
  const bez = (s: number, p1: number, p2: number) => 3 * (1 - s) ** 2 * s * p1 + 3 * (1 - s) * s * s * p2 + s ** 3
  let s = u
  for (let i = 0; i < 8; i++) {
    const dx = 3 * (1 - s) ** 2 * x1 + 6 * (1 - s) * s * (x2 - x1) + 3 * s * s * (1 - x2)
    const err = bez(s, x1, x2) - u
    if (Math.abs(err) < 1e-9) break
    if (Math.abs(dx) < 1e-6) {
      let lo = 0
      let hi = 1
      for (let k = 0; k < 50; k++) {
        s = (lo + hi) / 2
        if (bez(s, x1, x2) < u) lo = s
        else hi = s
      }
      break
    }
    s = Math.min(1, Math.max(0, s - err / dx))
  }
  return bez(s, y1, y2)
}

export type Automation = Partial<Record<AutomationParam, Keyframe[]>>
export type AutomationParam = 'volume_db' | 'opacity' | 'x' | 'y' | 'zoom' | 'focus_x' | 'focus_y' | 'rotation'

/** Parámetros automatizables, con su rótulo, unidad y rango (igual que el motor). */
export const AUTOMATION_PARAMS: Record<AutomationParam, { label: string; unit: string; min: number; max: number; step: number; scale: number }> = {
  volume_db: { label: 'Volumen', unit: 'dB', min: -60, max: 24, step: 0.5, scale: 1 },
  opacity: { label: 'Opacidad', unit: '%', min: 0, max: 100, step: 1, scale: 100 },
  x: { label: 'Posición X', unit: '%', min: -200, max: 200, step: 1, scale: 100 },
  y: { label: 'Posición Y', unit: '%', min: -200, max: 200, step: 1, scale: 100 },
  zoom: { label: 'Zoom', unit: '%', min: 100, max: 1000, step: 1, scale: 100 },
  focus_x: { label: 'Foco X', unit: '%', min: 0, max: 100, step: 1, scale: 100 },
  focus_y: { label: 'Foco Y', unit: '%', min: 0, max: 100, step: 1, scale: 100 },
  rotation: { label: 'Rotación', unit: '°', min: -3600, max: 3600, step: 1, scale: 1 },
}

export function ease(u: number, kind: Ease = 'linear', curve?: readonly number[]): number {
  switch (kind) {
    case 'custom':
      return curve ? cubicBezier(u, curve) : u
    case 'hold':
      return 0
    case 'ease_in':
      return u * u
    case 'ease_out':
      return 1 - (1 - u) * (1 - u)
    case 'ease_in_out':
      return u * u * (3 - 2 * u)
    case 'ease_in_cubic':
      return u * u * u
    case 'ease_out_cubic':
      return 1 - (1 - u) ** 3
    case 'ease_in_out_cubic':
      return u < 0.5 ? 4 * u * u * u : 1 - 4 * (1 - u) ** 3
    case 'bezier':
      return u * u * u * (10 + u * (6 * u - 15))
    default:
      return u
  }
}

/** Valor de la curva en `t` (flicks desde el inicio del clip). Antes del primer punto y después del último se mantiene. */
export function valueAt(points: Keyframe[], t: number): number {
  if (t <= points[0].t) return points[0].v
  const last = points[points.length - 1]
  if (t >= last.t) return last.v
  let lo = 0
  let hi = points.length - 1
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1
    if (points[mid].t <= t) lo = mid
    else hi = mid
  }
  const a = points[lo]
  const b = points[hi]
  return a.v + (b.v - a.v) * ease((t - a.t) / (b.t - a.t), a.ease, a.curve)
}

/** Valor automatizado de un parámetro del clip, o `fallback` si no tiene keyframes. */
export function automated(auto: Automation | undefined, param: AutomationParam, t: number, fallback: number): number {
  const pts = auto?.[param]
  return pts && pts.length > 0 ? valueAt(pts, t) : fallback
}
