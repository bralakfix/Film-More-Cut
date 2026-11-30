// Máscaras de clip: la MISMA fórmula que `vedit_engine/effects/mask.py` (la exportación). Una prueba compara las dos con
// valores de referencia generados en Python. La vista previa de rect y elipse usa el shader; las formas nuevas
// (redondeado, polígono, estrella, libre) y las combinaciones calculan aquí su opacidad y la suben como textura.

export type MaskShapeName = 'rect' | 'ellipse' | 'rounded' | 'polygon' | 'star' | 'free'

export interface MaskShape {
  shape: MaskShapeName
  x: number
  y: number
  w: number
  h: number
  feather: number
  radius?: number
  sides?: number
  rotation?: number
  inner?: number
  points?: [number, number][]
}

export interface MaskExtra extends Partial<MaskShape> {
  op?: 'add' | 'subtract' | 'intersect'
}

export interface MaskSpec extends Partial<MaskShape> {
  invert?: boolean
  also?: MaskExtra[]
}

const DEFAULT: MaskShape = { shape: 'ellipse', x: 0.5, y: 0.5, w: 0.6, h: 0.6, feather: 0.05 }
const SHAPE_DEFAULTS = { radius: 0.3, sides: 5, rotation: 0, inner: 0.5 }

type Full = MaskShape & Required<Pick<MaskShape, 'radius' | 'sides' | 'rotation' | 'inner'>>
const full = (m: Partial<MaskShape>): Full => ({ ...DEFAULT, ...SHAPE_DEFAULTS, ...m }) as Full

/** ¿Hace falta calcular la opacidad aquí (textura) o basta el shader de rect/elipse? */
export function needsTexture(mask: MaskSpec): boolean {
  const legacy = (s: string | undefined) => (s ?? 'ellipse') === 'rect' || (s ?? 'ellipse') === 'ellipse'
  return !legacy(mask.shape) || (mask.also?.length ?? 0) > 0
}

export function regularPolygon(sides: number, rotationDeg: number, inner?: number): [number, number][] {
  const n = sides * (inner ? 2 : 1)
  const out: [number, number][] = []
  for (let i = 0; i < n; i++) {
    const ang = (rotationDeg * Math.PI) / 180 + (2 * Math.PI * i) / n - Math.PI / 2
    const r = !inner || i % 2 === 0 ? 1 : inner
    out.push([r * Math.cos(ang), r * Math.sin(ang)])
  }
  return out
}

function polygonSd(px: number, py: number, pts: [number, number][]): number {
  let dist = Infinity
  let inside = false
  for (let i = 0; i < pts.length; i++) {
    const [ax, ay] = pts[i]
    const [bx, by] = pts[(i + 1) % pts.length]
    const ex = bx - ax
    const ey = by - ay
    const l2 = Math.max(ex * ex + ey * ey, 1e-12)
    const t = Math.min(1, Math.max(0, ((px - ax) * ex + (py - ay) * ey) / l2))
    dist = Math.min(dist, Math.hypot(px - (ax + t * ex), py - (ay + t * ey)))
    if (ay > py !== by > py) {
      const xAt = ax + ((py - ay) / (by - ay + (by === ay ? 1e-12 : 0))) * ex
      if (px < xAt) inside = !inside
    }
  }
  return inside ? -dist : dist
}

const soft = (sd: number, f: number): number => (f <= 0 ? (sd <= 0 ? 1 : 0) : Math.min(1, Math.max(0, 0.5 - sd / (2 * f))))

function shapeAlpha(m: Full, width: number, height: number, u: number, v: number): number {
  if (m.shape === 'rect' || m.shape === 'ellipse') {
    const dx = (u - m.x) / (m.w / 2)
    const dy = (v - m.y) / (m.h / 2)
    const r = m.shape === 'ellipse' ? Math.hypot(dx, dy) : Math.max(Math.abs(dx), Math.abs(dy))
    const f = Math.max(m.feather, 1e-6)
    return m.feather > 0 ? Math.min(1, Math.max(0, ((1 - r) / f) * 0.5 + 0.5)) : r <= 1 ? 1 : 0
  }
  const s = Math.min(width, height)
  const px = ((u - m.x) * width) / s
  const py = ((v - m.y) * height) / s
  const hw = ((m.w / 2) * width) / s
  const hh = ((m.h / 2) * height) / s
  let half = Math.min(hw, hh)
  let sd: number
  if (m.shape === 'rounded') {
    const r = m.radius * half
    const qx = Math.abs(px) - (hw - r)
    const qy = Math.abs(py) - (hh - r)
    sd = Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - r
  } else if (m.shape === 'polygon' || m.shape === 'star') {
    const pts = regularPolygon(m.sides, m.rotation, m.shape === 'star' ? m.inner : undefined).map(([x, y]) => [x * half, y * half] as [number, number])
    sd = polygonSd(px, py, pts)
  } else {
    const pts = (m.points ?? []).map(([x, y]) => [(x * width) / s, (y * height) / s] as [number, number])
    sd = polygonSd((u * width) / s, (v * height) / s, pts)
    half = 0.5
  }
  return soft(sd, m.feather * half)
}

/** Opacidad (0–1) de la máscara en cada píxel de una imagen `width` × `height` (fila 0 = arriba). */
export function maskAlpha(mask: MaskSpec, width: number, height: number): Float32Array {
  const base = full(mask)
  const extras = (mask.also ?? []).map((e) => ({ op: e.op ?? 'add', m: full(e) }))
  const out = new Float32Array(width * height)
  for (let y = 0; y < height; y++) {
    const v = (y + 0.5) / height
    for (let x = 0; x < width; x++) {
      const u = (x + 0.5) / width
      let a = shapeAlpha(base, width, height, u, v)
      for (const { op, m } of extras) {
        const b = shapeAlpha(m, width, height, u, v)
        a = op === 'add' ? Math.max(a, b) : op === 'subtract' ? a * (1 - b) : Math.min(a, b)
      }
      out[y * width + x] = mask.invert ? 1 - a : a
    }
  }
  return out
}
