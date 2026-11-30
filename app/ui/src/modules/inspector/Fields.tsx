import { useEffect, useRef, useState } from 'react'

/** Selector de color que envía el valor al cerrar el selector (no en cada movimiento del puntero). `onLive`, si se
 *  pasa, recibe cada color mientras se elige (para vistas previas que no guardan nada; etapa 8 original, F). */
export function ColorField({ label, value, onCommit, onLive }: { label: string; value: string; onCommit: (hex: string) => void; onLive?: (hex: string) => void }) {
  const ref = useRef<HTMLInputElement>(null)
  const [draft, setDraft] = useState(value)
  const commit = useRef(onCommit)
  commit.current = onCommit

  useEffect(() => setDraft(value), [value])
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const onChange = () => {
      if (el.value.toUpperCase() !== value.toUpperCase()) commit.current(el.value.toUpperCase())
    }
    el.addEventListener('change', onChange) // 'change' nativo: se dispara al confirmar el color, no al arrastrar
    return () => el.removeEventListener('change', onChange)
  }, [value])

  return (
    <label className="color-field">
      <span className="field-label">{label}</span>
      <input
        ref={ref}
        type="color"
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value)
          onLive?.(e.target.value.toUpperCase())
        }}
        aria-label={label}
      />
      <code className="small">{draft.toUpperCase()}</code>
    </label>
  )
}

interface NumberFieldProps {
  label: string
  value: number
  min: number
  max: number
  step: number
  unit?: string
  disabled?: boolean
  /** Si es true, el valor está en su valor por defecto y no se muestra «Restablecer». */
  isDefault?: boolean
  onCommit: (value: number) => void
  onReset?: () => void
  /** Si se pasa, recibe cada valor válido mientras se arrastra o se escribe (para vistas previas que no guardan nada;
   *  etapa 8 original, F). `onCommit` sigue llegando solo al soltar o confirmar. */
  onLive?: (value: number) => void
}

/** Control deslizante + campo numérico: el valor se envía al soltar el deslizador o al confirmar el número. */
export function NumberField({ label, value, min, max, step, unit, disabled, isDefault, onCommit, onReset, onLive }: NumberFieldProps) {
  const live = (text: string) => {
    const n = Number(text.replace(',', '.'))
    if (onLive && text.trim() !== '' && Number.isFinite(n)) onLive(Math.min(max, Math.max(min, n)))
  }
  const [draft, setDraft] = useState(String(value))
  const [dragging, setDragging] = useState(false)
  // Lo que se está escribiendo va al clip (o pista) que estaba elegido AL ESCRIBIR: si se selecciona otro antes de
  // confirmar, el campo se redibuja con el nuevo y la pérdida de foco no debe aplicarle el número que quedaba en la caja.
  const pending = useRef<{ commit: (v: number) => void; base: number } | null>(null)

  useEffect(() => {
    if (!dragging) setDraft(String(value))
  }, [value, dragging])

  const commit = (text: string, target = { commit: onCommit, base: value }) => {
    setDragging(false)
    const n = Number(text.replace(',', '.'))
    if (!Number.isFinite(n)) {
      setDraft(String(value))
      return
    }
    const clamped = Math.min(max, Math.max(min, n))
    setDraft(String(clamped))
    if (clamped !== target.base) target.commit(clamped)
  }
  /** Confirma el texto escrito (Intro o al salir del campo); si no se escribió nada, no hace nada. */
  const commitTyped = (text: string) => {
    const target = pending.current
    pending.current = null
    if (target) commit(text, target)
    else setDragging(false)
  }

  return (
    <div className="field">
      <label>
        <span className="field-label">{label}</span>
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={Number(draft) || 0}
          disabled={disabled}
          onChange={(e) => {
            setDragging(true)
            setDraft(e.target.value)
            live(e.target.value)
          }}
          onPointerUp={(e) => commit((e.target as HTMLInputElement).value)}
          onKeyUp={(e) => commit((e.target as HTMLInputElement).value)}
          aria-label={label}
        />
      </label>
      <span className="field-num">
        <input
          type="text"
          inputMode="decimal"
          value={draft}
          disabled={disabled}
          onChange={(e) => {
            if (!pending.current) pending.current = { commit: onCommit, base: value }
            setDragging(true)
            setDraft(e.target.value)
            live(e.target.value)
          }}
          onBlur={(e) => commitTyped(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') commitTyped((e.target as HTMLInputElement).value)
            e.stopPropagation()
          }}
          aria-label={`${label} (valor)`}
        />
        {unit && <span className="muted small">{unit}</span>}
      </span>
      {onReset && !isDefault ? (
        <button className="link" onClick={onReset} title="Restablecer">
          ↺
        </button>
      ) : (
        <span />
      )}
    </div>
  )
}
