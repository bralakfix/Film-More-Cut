// Curva Bézier editable de un tramo de keyframes (ease = 'custom'): presets, límites y dibujo. Lógica pura.

export type Curve = [number, number, number, number]
export const DEFAULT_CURVE: Curve = [0.25, 0.1, 0.25, 1]
export const CURVE_PRESETS: { label: string; curve: Curve }[] = [
  { label: 'Suave', curve: [0.25, 0.1, 0.25, 1] },
  { label: 'Entrada', curve: [0.42, 0, 1, 1] },
  { label: 'Salida', curve: [0, 0, 0.58, 1] },
  { label: 'Rebote', curve: [0.34, 1.56, 0.64, 1] },
  { label: 'Anticipación', curve: [0.36, 0, 0.66, -0.56] },
]
/** Rango vertical del dibujo: de −0,5 a 1,5 (deja ver los rebotes). */
export const CURVE_VIEW = { yMin: -0.5, yMax: 1.5 }

/** Los mismos límites que el motor: x de 0 a 1 (el tiempo no vuelve atrás), y de −1 a 2; redondeado a 2 decimales. */
export function clampCurve(c: readonly number[]): Curve {
  const r = (v: number, lo: number, hi: number) => Math.round(Math.min(hi, Math.max(lo, Number.isFinite(v) ? v : 0)) * 100) / 100
  return [r(c[0], 0, 1), r(c[1], -1, 2), r(c[2], 0, 1), r(c[3], -1, 2)]
}

/** De coordenadas de la curva (x 0–1, y) a píxeles de un cuadro `size` × `size`, y al revés. */
export const curveToPx = (x: number, y: number, size: number) => ({
  px: x * size,
  py: ((CURVE_VIEW.yMax - y) / (CURVE_VIEW.yMax - CURVE_VIEW.yMin)) * size,
})
export const pxToCurve = (px: number, py: number, size: number) => ({
  x: px / size,
  y: CURVE_VIEW.yMax - (py / size) * (CURVE_VIEW.yMax - CURVE_VIEW.yMin),
})

/** Trazo SVG de la curva (la Bézier misma, con sus puntos de control). */
export function bezierPath(c: readonly number[], size: number): string {
  const [p0, p1, p2, p3] = [curveToPx(0, 0, size), curveToPx(c[0], c[1], size), curveToPx(c[2], c[3], size), curveToPx(1, 1, size)]
  const f = (v: number) => v.toFixed(1)
  return `M${f(p0.px)},${f(p0.py)} C${f(p1.px)},${f(p1.py)} ${f(p2.px)},${f(p2.py)} ${f(p3.px)},${f(p3.py)}`
}

/** Cambia un valor de la curva (índice 0–3) sin tocar los demás. */
export function withValue(c: readonly number[], i: number, v: number): Curve {
  const next = [...c] as Curve
  next[i] = v
  return next
}
