// Menú contextual (clic derecho): entradas con atajo, marcas, separadores y submenús que se abren al
// pasar el ratón o con → . Se dibuja en <body> para que no lo recorte la línea de tiempo.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check } from 'lucide-react'

export interface MenuItem {
  label: string
  onSelect?: () => void
  shortcut?: string
  checked?: boolean
  disabled?: boolean
  danger?: boolean
  items?: MenuEntry[]
}
export type MenuEntry = MenuItem | 'separator'

export function ContextMenu({ x, y, items, onClose }: { x: number; y: number; items: MenuEntry[]; onClose: () => void }) {
  const root = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const away = (e: Event) => {
      if (!root.current?.contains(e.target as Node)) onClose()
    }
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose()
      }
    }
    window.addEventListener('pointerdown', away, true)
    window.addEventListener('keydown', key, true)
    window.addEventListener('blur', onClose)
    window.addEventListener('resize', onClose)
    return () => {
      window.removeEventListener('pointerdown', away, true)
      window.removeEventListener('keydown', key, true)
      window.removeEventListener('blur', onClose)
      window.removeEventListener('resize', onClose)
    }
  }, [onClose])

  return createPortal(
    // Las teclas del menú no llegan a los atajos del editor (← → moverían el cabezal).
    <div ref={root} className="ctx-root" onKeyDown={(e) => e.stopPropagation()}>
      <MenuList items={items} x={x} y={y} onClose={onClose} autoFocus />
    </div>,
    document.body,
  )
}

function MenuList({ items, x, y, onClose, autoFocus }: { items: MenuEntry[]; x: number; y: number; onClose: () => void; autoFocus?: boolean }) {
  const el = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState({ left: x, top: y })
  const [open, setOpen] = useState<number | null>(null)

  // Dentro de la ventana: si no cabe a la derecha o abajo, se abre hacia el otro lado.
  useLayoutEffect(() => {
    const r = el.current!.getBoundingClientRect()
    setPos({
      left: x + r.width > window.innerWidth - 4 ? Math.max(4, x - r.width) : x,
      top: y + r.height > window.innerHeight - 4 ? Math.max(4, window.innerHeight - r.height - 4) : y,
    })
    if (autoFocus) el.current!.querySelector<HTMLElement>('[role=menuitem]:not([aria-disabled=true])')?.focus()
  }, [x, y, autoFocus])

  const move = (e: React.KeyboardEvent) => {
    const list = [...el.current!.querySelectorAll<HTMLElement>(':scope > [role=menuitem]:not([aria-disabled=true])')]
    const i = list.indexOf(document.activeElement as HTMLElement)
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      e.stopPropagation()
      list[(i + (e.key === 'ArrowDown' ? 1 : -1) + list.length) % list.length]?.focus()
    }
  }

  return (
    <div ref={el} className="ctx-menu" role="menu" style={pos} onKeyDown={move} onContextMenu={(e) => e.preventDefault()}>
      {items.map((item, i) =>
        item === 'separator' ? (
          <div key={`sep-${i}`} className="ctx-sep" role="separator" />
        ) : (
          <MenuRow key={item.label} item={item} open={open === i} onOpen={(v) => setOpen(v ? i : null)} onClose={onClose} />
        ),
      )}
    </div>
  )
}

function MenuRow({ item, open, onOpen, onClose }: { item: MenuItem; open: boolean; onOpen: (v: boolean) => void; onClose: () => void }) {
  const row = useRef<HTMLDivElement>(null)
  const [byKey, setByKey] = useState(false)
  const sub = !!item.items?.length
  const run = () => {
    if (item.disabled) return
    if (sub) return onOpen(true)
    onClose()
    item.onSelect?.()
  }
  const rect = open ? row.current?.getBoundingClientRect() : undefined
  return (
    <div
      ref={row}
      role="menuitem"
      tabIndex={-1}
      aria-disabled={item.disabled || undefined}
      aria-haspopup={sub || undefined}
      aria-expanded={sub ? open : undefined}
      aria-checked={item.checked}
      className={`ctx-item ${item.danger ? 'danger' : ''} ${open ? 'open' : ''}`}
      onClick={run}
      onMouseEnter={() => {
        setByKey(false)
        onOpen(sub)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ' || (sub && e.key === 'ArrowRight')) {
          e.preventDefault()
          e.stopPropagation()
          setByKey(true)
          run()
        } else if (e.key === 'ArrowLeft') {
          // Volver al menú padre: lo cierra el padre al recuperar el foco.
          const parent = row.current?.parentElement?.parentElement?.closest<HTMLElement>('[role=menuitem]')
          if (parent) {
            e.stopPropagation()
            parent.focus()
          }
        }
      }}
    >
      <span className="ctx-check">{item.checked && <Check size={13} aria-hidden />}</span>
      <span className="ctx-label">{item.label}</span>
      <span className="ctx-shortcut">{sub ? '›' : (item.shortcut ?? '')}</span>
      {sub && open && rect && <MenuList items={item.items!} x={rect.right - 2} y={rect.top - 5} onClose={onClose} autoFocus={byKey} />}
    </div>
  )
}
