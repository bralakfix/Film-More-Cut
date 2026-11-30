import { useRef, useState } from 'react'

type Point = [number, number]
const SIZE = 168
const PAD = 8

interface Props {
  curve: Point[] | undefined
  disabled?: boolean
  onChange: (curve: Point[]) => void
  onCommit: (curve: Point[]) => void
}

const DIAGONAL: Point[] = [
  [0, 0],
  [1, 1],
]

/** Curva maestra: arrastra los puntos; doble clic en la curva añade uno y doble clic en un punto (no en los extremos) lo quita. */
export function CurveEditor({ curve, disabled, onChange, onCommit }: Props) {
  const pts = curve && curve.length >= 2 ? curve : DIAGONAL
  const svg = useRef<SVGSVGElement>(null)
  const [drag, setDrag] = useState<number | null>(null)
  const toX = (x: number) => PAD + x * (SIZE - 2 * PAD)
  const toY = (y: number) => SIZE - PAD - y * (SIZE - 2 * PAD)

  const fromEvent = (e: { clientX: number; clientY: number }): Point => {
    const r = svg.current!.getBoundingClientRect()
    const x = ((e.clientX - r.left) / r.width) * SIZE
    const y = ((e.clientY - r.top) / r.height) * SIZE
    return [Math.min(1, Math.max(0, (x - PAD) / (SIZE - 2 * PAD))), Math.min(1, Math.max(0, (SIZE - PAD - y) / (SIZE - 2 * PAD)))]
  }

  const move = (index: number, p: Point): Point[] => {
    const next = pts.map((q, i) => (i === index ? p : q)) as Point[]
    // Se mantiene el orden creciente de entrada con una separación mínima entre vecinos.
    const lo = index > 0 ? pts[index - 1][0] + 0.02 : 0
    const hi = index < pts.length - 1 ? pts[index + 1][0] - 0.02 : 1
    next[index] = [index === 0 ? 0 : index === pts.length - 1 ? 1 : Math.min(hi, Math.max(lo, p[0])), p[1]]
    return next
  }

  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${toX(p[0])},${toY(p[1])}`).join(' ')
  return (
    <svg
      ref={svg}
      className="curve-editor"
      viewBox={`0 0 ${SIZE} ${SIZE}`}
      width={SIZE}
      height={SIZE}
      role="group"
      aria-label="Curva maestra"
      onPointerMove={(e) => drag !== null && !disabled && onChange(move(drag, fromEvent(e)))}
      onPointerUp={(e) => {
        if (drag !== null && !disabled) onCommit(move(drag, fromEvent(e)))
        setDrag(null)
      }}
      onDoubleClick={(e) => {
        if (disabled || (e.target as Element).tagName === 'circle') return
        const p = fromEvent(e)
        if (pts.length >= 12) return
        const next = [...pts, p].sort((a, b) => a[0] - b[0]) as Point[]
        onCommit(next)
      }}
    >
      <rect x={PAD} y={PAD} width={SIZE - 2 * PAD} height={SIZE - 2 * PAD} className="curve-bg" />
      {[0.25, 0.5, 0.75].map((g) => (
        <g key={g} className="curve-grid">
          <line x1={toX(g)} y1={PAD} x2={toX(g)} y2={SIZE - PAD} />
          <line x1={PAD} y1={toY(g)} x2={SIZE - PAD} y2={toY(g)} />
        </g>
      ))}
      <line x1={toX(0)} y1={toY(0)} x2={toX(1)} y2={toY(1)} className="curve-diagonal" />
      <path d={path} className="curve-line" />
      {pts.map((p, i) => (
        <circle
          key={i}
          cx={toX(p[0])}
          cy={toY(p[1])}
          r={5}
          className="curve-point"
          onPointerDown={(e) => {
            if (disabled) return
            ;(e.currentTarget as Element).setPointerCapture?.(e.pointerId)
            setDrag(i)
          }}
          onDoubleClick={(e) => {
            e.stopPropagation()
            if (disabled || i === 0 || i === pts.length - 1) return
            onCommit(pts.filter((_, j) => j !== i) as Point[])
          }}
        />
      ))}
    </svg>
  )
}
