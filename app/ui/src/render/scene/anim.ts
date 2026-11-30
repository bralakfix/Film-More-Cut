// Curvas de keyframes de las propiedades de una escena. Mismo cálculo que engine/graphics/anim.py (se prueban con los
// mismos vectores: tests/fixtures/scene_cases.json).
import type { Ease, Keyframe } from './types'

const C1 = 1.70158
const C3 = C1 + 1

export function ease(u: number, kind: Ease | undefined): number {
  switch (kind) {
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
    case 'ease_out_back':
      return 1 + C3 * (u - 1) ** 3 + C1 * (u - 1) ** 2
    case 'bezier':
      return u * u * u * (10 + u * (6 * u - 15))
    default:
      return u
  }
}

/** Valor de la curva en el instante `t` (flicks desde el inicio de la escena). */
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
  const u = (t - a.t) / (b.t - a.t)
  return a.v + (b.v - a.v) * ease(u, a.ease)
}
