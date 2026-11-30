// Separador arrastrable entre dos zonas del editor. También se mueve con las flechas del teclado (16 px; con Mayús, 64).
interface Props {
  /** «vertical»: línea vertical que cambia anchos; «horizontal»: línea horizontal que cambia altos. */
  orientation: 'vertical' | 'horizontal'
  label: string
  value: number
  /** Recibe el tamaño propuesto y devuelve el que queda (dentro de los límites). `invert`: crece al mover hacia la izquierda o arriba. */
  onChange: (size: number) => void
  invert?: boolean
  className?: string
}

export function Splitter({ orientation, label, value, onChange, invert = false, className = '' }: Props) {
  const sign = invert ? -1 : 1
  return (
    <div
      className={`splitter ${orientation} ${className}`}
      role="separator"
      aria-orientation={orientation}
      aria-label={label}
      aria-valuenow={value}
      tabIndex={0}
      onPointerDown={(e) => {
        if (e.button !== 0) return
        e.preventDefault()
        const start = orientation === 'vertical' ? e.clientX : e.clientY
        const from = value
        const el = e.currentTarget
        el.setPointerCapture(e.pointerId)
        el.classList.add('dragging')
        const move = (ev: PointerEvent) => onChange(from + sign * ((orientation === 'vertical' ? ev.clientX : ev.clientY) - start))
        const up = () => {
          el.classList.remove('dragging')
          el.removeEventListener('pointermove', move)
          el.removeEventListener('pointerup', up)
          el.removeEventListener('pointercancel', up)
        }
        el.addEventListener('pointermove', move)
        el.addEventListener('pointerup', up)
        el.addEventListener('pointercancel', up)
      }}
      onKeyDown={(e) => {
        const back = orientation === 'vertical' ? 'ArrowLeft' : 'ArrowUp'
        const fwd = orientation === 'vertical' ? 'ArrowRight' : 'ArrowDown'
        if (e.key !== back && e.key !== fwd) return
        e.preventDefault()
        e.stopPropagation()
        onChange(value + sign * (e.key === fwd ? 1 : -1) * (e.shiftKey ? 64 : 16))
      }}
    />
  )
}
