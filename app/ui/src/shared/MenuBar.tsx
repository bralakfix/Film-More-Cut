// Barra de menús dentro de la ventana (sustituye al menú en inglés de Electron). Cada menú se despliega con el mismo
// componente que el clic derecho; con uno abierto, pasar el ratón por otro lo abre, y ← → recorren la barra.
import { useRef, useState } from 'react'
import type { Menu } from '../modules/editor/menus'
import { ContextMenu } from './ContextMenu'

export function MenuBar({ menus }: { menus: Menu[] }) {
  const [open, setOpen] = useState<number | null>(null)
  const [pos, setPos] = useState({ x: 0, y: 0 })
  const buttons = useRef<(HTMLButtonElement | null)[]>([])

  const show = (i: number) => {
    const r = buttons.current[i]?.getBoundingClientRect()
    if (!r) return
    setPos({ x: r.left, y: r.bottom + 2 })
    setOpen(i)
  }

  return (
    <nav
      className="menubar"
      role="menubar"
      aria-label="Menú principal"
      onKeyDown={(e) => {
        if (open === null || (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight')) return
        e.preventDefault()
        show((open + (e.key === 'ArrowRight' ? 1 : -1) + menus.length) % menus.length)
      }}
    >
      {menus.map((m, i) => (
        <button
          key={m.id}
          ref={(el) => {
            buttons.current[i] = el
          }}
          role="menuitem"
          aria-haspopup="menu"
          aria-expanded={open === i}
          className={open === i ? 'open' : ''}
          // El menú abierto ya se cierra al pulsar fuera (también sobre esta barra); aquí se decide si se abre otro.
          onPointerDown={(e) => {
            e.preventDefault()
            if (open === i) setOpen(null)
            else show(i)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown') {
              e.preventDefault()
              show(i)
            }
          }}
          onMouseEnter={() => open !== null && open !== i && show(i)}
        >
          {m.label}
        </button>
      ))}
      {open !== null && (
        <ContextMenu
          key={menus[open].id}
          x={pos.x}
          y={pos.y}
          items={menus[open].items}
          onClose={() => setOpen(null)}
        />
      )}
    </nav>
  )
}
