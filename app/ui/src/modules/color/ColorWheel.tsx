import { useRef } from 'react'
import { type Triple, rgbToWheel, wheelGradient, wheelToRgb } from './wheels'

const GRADIENT = wheelGradient()

/** Una rueda de color: el punto añade ese tono (más lejos del centro, más fuerte) y el deslizador de debajo sube o baja el
 * brillo. Muestra el cambio al instante (`onDraft`) y lo confirma al soltar (`onCommit`). Flechas: mueven el punto;
 * doble clic: lo devuelve al centro. */
export function ColorWheel({ label, hint, value, disabled, onDraft, onCommit }: {
  label: string
  hint: string
  value: Triple
  disabled?: boolean
  onDraft: (v: Triple) => void
  onCommit: (v: Triple) => void
}) {
  const { angle, radius, master } = rgbToWheel(value)
  const area = useRef<HTMLDivElement>(null)
  const dragging = useRef(false)

  const fromPointer = (e: React.PointerEvent): Triple => {
    const r = area.current!.getBoundingClientRect()
    const dx = (e.clientX - (r.left + r.width / 2)) / (r.width / 2)
    const dy = -(e.clientY - (r.top + r.height / 2)) / (r.height / 2)
    return wheelToRgb(Math.atan2(dy, dx), Math.min(1, Math.hypot(dx, dy)), master)
  }
  const nudge = (dx: number, dy: number) => {
    const x = radius * Math.cos(angle) + dx
    const y = radius * Math.sin(angle) + dy
    onCommit(wheelToRgb(Math.atan2(y, x), Math.min(1, Math.hypot(x, y)), master))
  }
  const changed = value.some((v) => v !== 0)

  return (
    <div className="color-wheel">
      <span className="field-label">
        {label}
        <span className="muted small"> · {hint}</span>
      </span>
      <div
        ref={area}
        className="wheel-disc"
        style={{ background: GRADIENT }}
        role="slider"
        aria-label={`Rueda de ${label.toLowerCase()}`}
        aria-valuetext={`tono ${Math.round(((angle * 180) / Math.PI + 360) % 360)}°, intensidad ${Math.round(radius * 100)} %`}
        aria-disabled={disabled}
        tabIndex={disabled ? -1 : 0}
        onPointerDown={(e) => {
          if (disabled) return
          dragging.current = true
          e.currentTarget.setPointerCapture(e.pointerId)
          onDraft(fromPointer(e))
        }}
        onPointerMove={(e) => dragging.current && onDraft(fromPointer(e))}
        onPointerUp={(e) => {
          if (!dragging.current) return
          dragging.current = false
          onCommit(fromPointer(e))
        }}
        onDoubleClick={() => !disabled && onCommit(wheelToRgb(0, 0, master))}
        onKeyDown={(e) => {
          if (disabled) return
          const step = e.shiftKey ? 0.1 : 0.02
          const moves: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }
          if (moves[e.key]) {
            e.preventDefault()
            e.stopPropagation() // las flechas del editor mueven el cabezal
            nudge(...moves[e.key])
          }
        }}
      >
        <span className="wheel-puck" style={{ left: `${50 + radius * Math.cos(angle) * 50}%`, top: `${50 - radius * Math.sin(angle) * 50}%` }} />
      </div>
      <input
        type="range"
        min={-1}
        max={1}
        step={0.01}
        value={master}
        disabled={disabled}
        aria-label={`Brillo de ${label.toLowerCase()}`}
        onChange={(e) => onDraft(wheelToRgb(angle, radius, Number(e.target.value)))}
        onPointerUp={(e) => onCommit(wheelToRgb(angle, radius, Number((e.target as HTMLInputElement).value)))}
        onKeyUp={(e) => onCommit(wheelToRgb(angle, radius, Number((e.target as HTMLInputElement).value)))}
        onDoubleClick={() => onCommit(wheelToRgb(angle, radius, 0))}
      />
      {changed && (
        <button className="link small" disabled={disabled} onClick={() => onCommit([0, 0, 0])}>
          Restablecer
        </button>
      )}
    </div>
  )
}
