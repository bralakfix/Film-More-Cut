// Dibujo de una escena sobre un lienzo 2D. Es una función pura de (escena, instante, tamaño, recursos): la vista previa
// y la exportación offscreen (Electron) llaman a este mismo código, así el mismo instante da el mismo fotograma.
import { valueAt } from './anim'
import type { GroupNode, ImageNode, PathNode, PathPoint, Scene, SceneNode, ShapeNode, TextNode } from './types'

export type Ctx = CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D

export type DrawableImage = CanvasImageSource & { width: number; height: number }

export interface Resources {
  /** Imágenes ya cargadas por su origen («asset:…» / «media:id»). */
  images: Map<string, DrawableImage>
}

const NO_RESOURCES: Resources = { images: new Map() }

const prop = (n: SceneNode, key: string, t: number, fallback: number): number => {
  const curve = n.keys?.[key]
  if (curve && curve.length) return valueAt(curve, t)
  const v = (n as unknown as Record<string, unknown>)[key]
  return typeof v === 'number' ? v : fallback
}

const shown = (n: SceneNode, t: number): boolean =>
  n.visible !== false && (n.start === undefined || t >= n.start) && (n.end === undefined || t < n.end)

const clamp01 = (v: number): number => Math.max(0, Math.min(1, v))

/** Dibuja la escena en el instante `t` (flicks desde su inicio) sobre un lienzo de W×H píxeles. */
export function drawScene(ctx: Ctx, scene: Scene, t: number, W: number, H: number, res: Resources = NO_RESOURCES): void {
  ctx.save()
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.globalAlpha = 1
  ctx.clearRect(0, 0, W, H)
  if (scene.background) {
    ctx.fillStyle = scene.background
    ctx.fillRect(0, 0, W, H)
  }
  drawNodes(ctx, scene.nodes, t, W, H, res, 1, false)
  ctx.restore()
}

function drawNodes(ctx: Ctx, nodes: SceneNode[], t: number, W: number, H: number, res: Resources, alpha: number, grouped: boolean): void {
  for (const n of nodes) {
    if (!shown(n, t)) continue
    ctx.save()
    const a = alpha * clamp01(prop(n, 'opacity', t, 1))
    ctx.globalAlpha = a
    const x = prop(n, 'x', t, grouped ? 0 : 0.5) * W
    const y = prop(n, 'y', t, grouped ? 0 : 0.5) * H
    ctx.translate(x, y)
    const rot = prop(n, 'rotation', t, 0)
    if (rot) ctx.rotate((rot * Math.PI) / 180)
    const s = prop(n, 'scale', t, 1)
    ctx.scale(s * prop(n, 'scale_x', t, 1), s * prop(n, 'scale_y', t, 1))
    if (n.type === 'text') drawText(ctx, n, t, W, H)
    else if (n.type === 'shape') drawShape(ctx, n, t, W, H)
    else if (n.type === 'path') drawPath(ctx, n, t, H)
    else if (n.type === 'image') drawImage(ctx, n, t, W, H, res)
    else drawNodes(ctx, (n as GroupNode).children, t, W, H, res, a, true)
    ctx.restore()
  }
}

/** Ancho y alto en píxeles de un nodo: unidades de alto + fracciones del cuadro. */
function boxOf(n: SceneNode, t: number, W: number, H: number): [number, number] {
  return [
    prop(n, 'width', t, 0) * H + prop(n, 'width_frac', t, 0) * W,
    prop(n, 'height', t, 0) * H + prop(n, 'height_frac', t, 0) * H,
  ]
}

function roundedRect(ctx: Ctx, x: number, y: number, w: number, h: number, r: number): void {
  ctx.beginPath()
  if (r > 0) ctx.roundRect(x, y, w, h, Math.min(r, w / 2, h / 2))
  else ctx.rect(x, y, w, h)
}

function drawShape(ctx: Ctx, n: ShapeNode, t: number, W: number, H: number): void {
  const [w, h] = boxOf(n, t, W, H)
  const ax = n.ax ?? 0.5
  const ay = n.ay ?? 0.5
  const strokeW = (n.stroke?.width ?? 0) * H
  if (n.shape === 'rect' || n.shape === 'ellipse') {
    if (n.shape === 'rect') roundedRect(ctx, -ax * w, -ay * h, w, h, (n.radius ?? 0) * H)
    else {
      ctx.beginPath()
      ctx.ellipse((0.5 - ax) * w, (0.5 - ay) * h, w / 2, h / 2, 0, 0, Math.PI * 2)
    }
    if (n.fill) {
      ctx.fillStyle = n.fill
      ctx.fill()
    }
    if (n.stroke && strokeW > 0) {
      ctx.strokeStyle = n.stroke.color
      ctx.lineWidth = strokeW
      ctx.stroke()
    }
    return
  }
  // Línea o flecha desde el ancla hasta (dx, dy); `draw` (0–1) la va trazando.
  const progress = clamp01(prop(n, 'draw', t, 1))
  const dx = prop(n, 'dx', t, 0) * H * progress
  const dy = prop(n, 'dy', t, 0) * H * progress
  const color = n.stroke?.color ?? n.fill ?? '#ffffff'
  const width = strokeW > 0 ? strokeW : 0.008 * H
  ctx.strokeStyle = color
  ctx.lineWidth = width
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  ctx.beginPath()
  ctx.moveTo(0, 0)
  ctx.lineTo(dx, dy)
  ctx.stroke()
  if (n.shape === 'arrow' && progress > 0) {
    const head = (n.head ?? 0.04) * H * Math.min(1, progress * 4)
    const ang = Math.atan2(dy, dx)
    ctx.fillStyle = color
    ctx.beginPath()
    ctx.moveTo(dx, dy)
    ctx.lineTo(dx - head * Math.cos(ang - 0.45), dy - head * Math.sin(ang - 0.45))
    ctx.lineTo(dx - head * Math.cos(ang + 0.45), dy - head * Math.sin(ang + 0.45))
    ctx.closePath()
    ctx.fill()
  }
}

export interface CubicSegment {
  x0: number
  y0: number
  cx1: number
  cy1: number
  cx2: number
  cy2: number
  x1: number
  y1: number
  isLine: boolean
  length: number
}

function evalCubic(p0: number, c1: number, c2: number, p1: number, u: number): number {
  const m = 1 - u
  return m * m * m * p0 + 3 * m * m * u * c1 + 3 * m * u * u * c2 + u * u * u * p1
}

function cubicLength(x0: number, y0: number, cx1: number, cy1: number, cx2: number, cy2: number, x1: number, y1: number, steps = 32): number {
  let len = 0
  let px = x0
  let py = y0
  for (let i = 1; i <= steps; i++) {
    const u = i / steps
    const nx = evalCubic(x0, cx1, cx2, x1, u)
    const ny = evalCubic(y0, cy1, cy2, y1, u)
    len += Math.hypot(nx - px, ny - py)
    px = nx
    py = ny
  }
  return len
}

/** Subdivide un segmento cúbico de Bézier en [0, u] mediante el algoritmo de De Casteljau. */
export function splitCubicSegment(seg: CubicSegment, u: number): CubicSegment {
  const t = clamp01(u)
  if (seg.isLine) {
    const x1 = seg.x0 + (seg.x1 - seg.x0) * t
    const y1 = seg.y0 + (seg.y1 - seg.y0) * t
    return {
      x0: seg.x0,
      y0: seg.y0,
      cx1: seg.x0,
      cy1: seg.y0,
      cx2: x1,
      cy2: y1,
      x1,
      y1,
      isLine: true,
      length: seg.length * t,
    }
  }
  const q0x = seg.x0 + (seg.cx1 - seg.x0) * t
  const q0y = seg.y0 + (seg.cy1 - seg.y0) * t
  const q1x = seg.cx1 + (seg.cx2 - seg.cx1) * t
  const q1y = seg.cy1 + (seg.cy2 - seg.cy1) * t
  const q2x = seg.cx2 + (seg.x1 - seg.cx2) * t
  const q2y = seg.cy2 + (seg.y1 - seg.cy2) * t
  const r0x = q0x + (q1x - q0x) * t
  const r0y = q0y + (q1y - q0y) * t
  const r1x = q1x + (q2x - q1x) * t
  const r1y = q1y + (q2y - q1y) * t
  const s0x = r0x + (r1x - r0x) * t
  const s0y = r0y + (r1y - r0y) * t
  return {
    x0: seg.x0,
    y0: seg.y0,
    cx1: q0x,
    cy1: q0y,
    cx2: r0x,
    cy2: r0y,
    x1: s0x,
    y1: s0y,
    isLine: false,
    length: cubicLength(seg.x0, seg.y0, q0x, q0y, r0x, r0y, s0x, s0y),
  }
}

function paramForArcLength(seg: CubicSegment, targetLen: number, steps = 32): number {
  if (seg.length <= 0) return 0
  if (targetLen >= seg.length) return 1
  if (targetLen <= 0) return 0
  if (seg.isLine) return targetLen / seg.length
  let acc = 0
  let px = seg.x0
  let py = seg.y0
  for (let i = 1; i <= steps; i++) {
    const u = i / steps
    const nx = evalCubic(seg.x0, seg.cx1, seg.cx2, seg.x1, u)
    const ny = evalCubic(seg.y0, seg.cy1, seg.cy2, seg.y1, u)
    const dl = Math.hypot(nx - px, ny - py)
    if (acc + dl >= targetLen) {
      const frac = dl > 0 ? (targetLen - acc) / dl : 0
      return ((i - 1) + frac) / steps
    }
    acc += dl
    px = nx
    py = ny
  }
  return 1
}

/** Construye los segmentos rectos o cúbicos de un nodo `path` escalados por `scale` (normalmente `H`). */
export function buildPathSegments(points: PathPoint[], closed = false, scale = 1): CubicSegment[] {
  if (points.length < 2) return []
  const count = closed ? points.length : points.length - 1
  const out: CubicSegment[] = []
  for (let i = 0; i < count; i++) {
    const p0 = points[i]
    const p1 = points[(i + 1) % points.length]
    const x0 = p0.x * scale
    const y0 = p0.y * scale
    const x1 = p1.x * scale
    const y1 = p1.y * scale
    const hasOut = p0.out_x !== undefined || p0.out_y !== undefined
    const hasIn = p1.in_x !== undefined || p1.in_y !== undefined
    const isLine = !hasOut && !hasIn
    const cx1 = (p0.out_x ?? p0.x) * scale
    const cy1 = (p0.out_y ?? p0.y) * scale
    const cx2 = (p1.in_x ?? p1.x) * scale
    const cy2 = (p1.in_y ?? p1.y) * scale
    const length = isLine ? Math.hypot(x1 - x0, y1 - y0) : cubicLength(x0, y0, cx1, cy1, cx2, cy2, x1, y1)
    out.push({ x0, y0, cx1, cy1, cx2, cy2, x1, y1, isLine, length })
  }
  return out
}

/** Recorta la lista de segmentos a la fracción `progress` (0..1) de su longitud de arco total. */
export function trimPathSegments(segments: CubicSegment[], progress: number): CubicSegment[] {
  const p = clamp01(progress)
  if (p <= 0 || !segments.length) return []
  if (p >= 1) return segments
  const total = segments.reduce((s, seg) => s + seg.length, 0)
  if (total <= 0) return []
  const target = total * p
  const out: CubicSegment[] = []
  let acc = 0
  for (const seg of segments) {
    if (acc + seg.length <= target + 1e-9) {
      out.push(seg)
      acc += seg.length
      if (Math.abs(acc - target) <= 1e-9) break
    } else {
      const rem = target - acc
      if (rem > 1e-9) {
        const u = paramForArcLength(seg, rem)
        out.push(splitCubicSegment(seg, u))
      }
      break
    }
  }
  return out
}

function drawPath(ctx: Ctx, n: PathNode, t: number, H: number): void {
  if (!n.points || n.points.length < 2) return
  const progress = clamp01(prop(n, 'draw', t, 1))
  if (progress <= 0) return
  const closed = Boolean(n.closed)
  const fullSegments = buildPathSegments(n.points, closed, H)
  const segments = progress >= 1 ? fullSegments : trimPathSegments(fullSegments, progress)
  if (!segments.length) return

  ctx.beginPath()
  ctx.moveTo(segments[0].x0, segments[0].y0)
  for (const seg of segments) {
    if (seg.isLine) ctx.lineTo(seg.x1, seg.y1)
    else ctx.bezierCurveTo(seg.cx1, seg.cy1, seg.cx2, seg.cy2, seg.x1, seg.y1)
  }
  if (closed && progress >= 1) ctx.closePath()

  if (n.fill) {
    ctx.fillStyle = n.fill
    ctx.fill()
  }
  const strokeW = (n.stroke?.width ?? 0) * H
  if (n.stroke && strokeW > 0) {
    ctx.strokeStyle = n.stroke.color
    ctx.lineWidth = strokeW
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    ctx.stroke()
  }
}

function wrap(ctx: Ctx, text: string, maxWidth: number): string[] {
  const lines: string[] = []
  for (const paragraph of text.split('\n')) {
    if (!Number.isFinite(maxWidth)) {
      lines.push(paragraph)
      continue
    }
    let line = ''
    for (const word of paragraph.split(' ')) {
      const candidate = line ? `${line} ${word}` : word
      if (line && ctx.measureText(candidate).width > maxWidth) {
        lines.push(line)
        line = word
      } else line = candidate
    }
    lines.push(line)
  }
  return lines
}

export function formatValue(value: number, decimals: number): string {
  const fixed = value.toFixed(Math.max(0, Math.min(6, Math.round(decimals))))
  return /^-0(\.0+)?$/.test(fixed) ? fixed.slice(1) : fixed
}

export interface CurvedGlyph {
  ch: string
  x: number
  y: number
  angle: number
}

/** Posición y giro (radianes) de cada carácter sobre un arco circular de curvatura `curve` (−1..1, ±180°). */
export function curvedGlyphs(
  line: string,
  charWidths: number[],
  curve: number,
  centerX: number,
  centerY: number,
): CurvedGlyph[] {
  const chars = Array.from(line)
  const totalW = charWidths.reduce((a, b) => a + b, 0)
  if (!chars.length || totalW <= 0 || Math.abs(curve) <= 0.005) return []
  const theta = Math.max(-1, Math.min(1, curve)) * Math.PI
  const radius = totalW / theta
  const out: CurvedGlyph[] = []
  let acc = 0
  for (let i = 0; i < chars.length; i++) {
    const w = charWidths[i] ?? 0
    const sc = acc + w / 2
    const alpha = (sc / totalW - 0.5) * theta
    out.push({
      ch: chars[i],
      x: centerX + radius * Math.sin(alpha),
      y: centerY + radius * (1 - Math.cos(alpha)),
      angle: alpha,
    })
    acc += w
  }
  return out
}

function drawText(ctx: Ctx, n: TextNode, t: number, W: number, H: number): void {
  const size = prop(n, 'size', t, 0.06) * H
  if (size <= 0) return
  const style = n.style ?? 'Regular'
  ctx.font = `${style === 'Bold' ? 'bold ' : style === 'Italic' ? 'italic ' : ''}${size}px "${n.font ?? 'Montserrat'}"`
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'left'
  let text = n.text ?? ''
  if (text.includes('{value}')) text = text.split('{value}').join(formatValue(prop(n, 'value', t, 0), n.decimals ?? 0))
  const lines = wrap(ctx, text, n.max_width_frac ? n.max_width_frac * W : Infinity)
  const lh = size * (n.line_height ?? 1.2)
  const widths = lines.map((l) => ctx.measureText(l).width)
  const blockW = Math.max(0, ...widths)
  const blockH = lines.length * lh
  const left = -(n.ax ?? 0.5) * blockW
  const top = -(n.ay ?? 0.5) * blockH
  const curve = prop(n, 'curve', t, n.curve ?? 0)
  if (n.bg) {
    const pad = (n.bg.padding ?? 0) * H
    roundedRect(ctx, left - pad, top - pad, blockW + 2 * pad, blockH + 2 * pad, (n.bg.radius ?? 0) * H)
    ctx.fillStyle = n.bg.color
    ctx.fill()
  }
  lines.forEach((line, i) => {
    const lx = n.align === 'left' ? left : n.align === 'right' ? left + blockW - widths[i] : left + (blockW - widths[i]) / 2
    const ly = top + (i + 0.5) * lh
    if (Math.abs(curve) > 0.005 && line.length > 0) {
      const chars = Array.from(line)
      const cWidths = chars.map((ch) => ctx.measureText(ch).width)
      const glyphs = curvedGlyphs(line, cWidths, curve, lx + widths[i] / 2, ly)
      for (const g of glyphs) {
        ctx.save()
        ctx.translate(g.x, g.y)
        ctx.rotate(g.angle)
        ctx.textAlign = 'center'
        if (n.stroke && n.stroke.width > 0) {
          ctx.lineWidth = n.stroke.width * H
          ctx.strokeStyle = n.stroke.color
          ctx.lineJoin = 'round'
          ctx.strokeText(g.ch, 0, 0)
        }
        if (n.shadow) {
          ctx.shadowColor = n.shadow.color
          ctx.shadowBlur = (n.shadow.blur ?? 0) * H
          ctx.shadowOffsetX = (n.shadow.dx ?? 0) * H
          ctx.shadowOffsetY = (n.shadow.dy ?? 0) * H
        }
        ctx.fillStyle = n.color ?? '#ffffff'
        ctx.fillText(g.ch, 0, 0)
        ctx.restore()
      }
      return
    }
    if (n.stroke && n.stroke.width > 0) {
      ctx.lineWidth = n.stroke.width * H
      ctx.strokeStyle = n.stroke.color
      ctx.lineJoin = 'round'
      ctx.strokeText(line, lx, ly)
    }
    if (n.shadow) {
      ctx.shadowColor = n.shadow.color
      ctx.shadowBlur = (n.shadow.blur ?? 0) * H
      ctx.shadowOffsetX = (n.shadow.dx ?? 0) * H
      ctx.shadowOffsetY = (n.shadow.dy ?? 0) * H
    }
    ctx.fillStyle = n.color ?? '#ffffff'
    ctx.fillText(line, lx, ly)
    ctx.shadowColor = 'rgba(0,0,0,0)'
    ctx.shadowBlur = 0
    ctx.shadowOffsetX = 0
    ctx.shadowOffsetY = 0
  })
}

function drawImage(ctx: Ctx, n: ImageNode, t: number, W: number, H: number, res: Resources): void {
  const img = res.images.get(n.src)
  if (!img || !img.width || !img.height) return
  let [w, h] = boxOf(n, t, W, H)
  const aspect = img.width / img.height
  if (w <= 0 && h <= 0) {
    h = 0.2 * H
    w = h * aspect
  } else if (h <= 0) h = w / aspect
  else if (w <= 0) w = h * aspect
  const ax = n.ax ?? 0.5
  const ay = n.ay ?? 0.5
  const x = -ax * w
  const y = -ay * h
  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  if ((n.radius ?? 0) > 0) {
    ctx.save()
    roundedRect(ctx, x, y, w, h, n.radius! * H)
    ctx.clip()
  }
  if ((n.fit ?? 'contain') === 'cover') {
    const k = Math.max(w / img.width, h / img.height)
    const sw = w / k
    const sh = h / k
    ctx.drawImage(img, (img.width - sw) / 2, (img.height - sh) / 2, sw, sh, x, y, w, h)
  } else {
    const k = Math.min(w / img.width, h / img.height)
    const dw = img.width * k
    const dh = img.height * k
    ctx.drawImage(img, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh)
  }
  if ((n.radius ?? 0) > 0) ctx.restore()
}
