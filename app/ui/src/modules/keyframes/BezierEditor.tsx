import { useEffect, useRef, useState } from 'react'
import { CURVE_PRESETS, type Curve, bezierPath, clampCurve, curveToPx, pxToCurve, withValue } from './curve'

const SIZE = 120

/** Editor de una curva Bézier cúbica: arrastra los dos puntos de control (o escribe sus valores, o elige un preset).
 * El cambio se guarda al soltar o al salir del campo. */
export function BezierEditor({ curve, disabled, onChange }: { curve: Curve; disabled: boolean; onChange: (c: Curve) => void }) {
  const [draft, setDraft] = useState<Curve>(curve)
  const dragging = useRef<0 | 1 | null>(null)
  const svg = useRef<SVGSVGElement>(null)
  const key = curve.join(',')
  useEffect(() => setDraft(curve), [key]) // eslint-disable-line react-hooks/exhaustive-deps

  const move = (e: React.PointerEvent) => {
    const n = dragging.current
    if (n === null || !svg.current) return
    const r = svg.current.getBoundingClientRect()
    const { x, y } = pxToCurve(((e.clientX - r.left) / r.width) * SIZE, ((e.clientY - r.top) / r.height) * SIZE, SIZE)
    setDraft((d) => clampCurve(withValue(withValue(d, n * 2, x), n * 2 + 1, y)))
  }
  const handle = (n: 0 | 1) => {
    const p = curveToPx(draft[n * 2], draft[n * 2 + 1], SIZE)
    const anchor = curveToPx(n, n, SIZE)
    return (
      <g key={n}>
        <line className="bz-arm" x1={anchor.px} y1={anchor.py} x2={p.px} y2={p.py} />
        <circle className="bz-handle" cx={p.px} cy={p.py} r={5} aria-label={`Punto de control ${n + 1}`}
          onPointerDown={(e) => {
            if (disabled) return
            ;(e.target as Element).setPointerCapture?.(e.pointerId)
            dragging.current = n
          }} />
      </g>
    )
  }
  const field = (i: number, label: string) => (
    <label className="bz-field">
      {label}
      <input type="number" step={0.01} value={draft[i]} disabled={disabled} aria-label={`${label} de la curva`}
        onChange={(e) => setDraft((d) => withValue(d, i, Number(e.target.value)))}
        onBlur={() => onChange(clampCurve(draft))} onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()} />
    </label>
  )
  const zero = curveToPx(0, 0, SIZE)
  const one = curveToPx(1, 1, SIZE)
  return (
    <div className="bz-editor">
      <svg ref={svg} viewBox={`0 0 ${SIZE} ${SIZE}`} role="img" aria-label="Curva Bézier del tramo" onPointerMove={move}
        onPointerUp={() => {
          if (dragging.current !== null) onChange(clampCurve(draft))
          dragging.current = null
        }}>
        <rect className="bz-box" x={zero.px} y={one.py} width={one.px - zero.px} height={zero.py - one.py} />
        <path className="bz-curve" d={bezierPath(draft, SIZE)} />
        {handle(0)}
        {handle(1)}
      </svg>
      <div className="bz-side">
        <div className="bz-fields">
          {field(0, 'x1')}
          {field(1, 'y1')}
          {field(2, 'x2')}
          {field(3, 'y2')}
        </div>
        <div className="row small wrap">
          {CURVE_PRESETS.map((p) => (
            <button key={p.label} className="link" disabled={disabled} onClick={() => onChange(p.curve)}>{p.label}</button>
          ))}
        </div>
      </div>
    </div>
  )
}
