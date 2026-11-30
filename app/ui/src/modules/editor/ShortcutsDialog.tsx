import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import {
  type ActionId, SHORTCUT_ACTIONS, type ShortcutGroup, assign, comboLabel, comboOf, comboWarning, defaultKeymap, labelOf,
} from './shortcuts'
import { saveKeymap, useKeymap } from './useKeymap'

const GROUPS: ShortcutGroup[] = ['Edición', 'Línea de tiempo', 'Reproducción', 'Marcadores']
const FACTORY = defaultKeymap()

/** Atajos de teclado: ver, cambiar, añadir o quitar las teclas de cada acción. Se guarda al momento; una tecla que ya
 * tenía otra acción pasa a esta (y se avisa). */
export function ShortcutsDialog({ onClose }: { onClose: () => void }) {
  const keymap = useKeymap()
  const [capturing, setCapturing] = useState<ActionId | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState('')

  const save = (map: typeof keymap, message: string | null) => {
    setError(null)
    setNote(message)
    saveKeymap(map).catch((e) => setError(e instanceof Error ? e.message : String(e)))
  }

  // Mientras se espera una tecla, la pulsación es para esta ventana (no llega al editor).
  useEffect(() => {
    if (!capturing) return
    const onKey = (e: KeyboardEvent) => {
      e.preventDefault()
      e.stopPropagation()
      if (e.key === 'Escape') return setCapturing(null)
      const combo = comboOf(e)
      if (!combo) return // solo un modificador: se espera la tecla
      const { map, taken } = assign(keymap, capturing, combo)
      const warning = comboWarning(combo)
      save(map, [taken ? `«${comboLabel(combo)}» era de «${labelOf(taken)}»: ahora es de «${labelOf(capturing)}».` : null, warning]
        .filter(Boolean).join(' ') || null)
      setCapturing(null)
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [capturing, keymap])

  const q = filter.trim().toLowerCase()
  const changed = SHORTCUT_ACTIONS.some((a) => keymap[a.id].join('|') !== FACTORY[a.id].join('|'))
  return (
    <div className="modal-backdrop" onKeyDown={(e) => e.key === 'Escape' && !capturing && onClose()}>
      <div className="modal wide shortcuts" role="dialog" aria-modal="true" aria-label="Atajos de teclado">
        <div className="panel-head">
          <h2>Atajos de teclado</h2>
          <button className="icon" onClick={onClose} aria-label="Cerrar">
            <X size={14} aria-hidden />
          </button>
        </div>
        <div className="row small">
          <input type="search" placeholder="Buscar una acción o una tecla" value={filter} onChange={(e) => setFilter(e.target.value)} className="grow" />
          <button disabled={!changed} onClick={() => save(defaultKeymap(), 'Todos los atajos vuelven a ser los de fábrica.')}>Restablecer todos</button>
        </div>
        {capturing && <p className="banner small" role="status">Pulsa la combinación para «{labelOf(capturing)}» (Esc para cancelar).</p>}
        {note && !capturing && <p className="muted small" role="status">{note}</p>}
        {error && <p className="warn-text small">{error}</p>}
        <div className="shortcut-list">
          {GROUPS.map((g) => {
            const rows = SHORTCUT_ACTIONS.filter(
              (a) => a.group === g && (!q || a.label.toLowerCase().includes(q) || keymap[a.id].some((k) => comboLabel(k).toLowerCase().includes(q))),
            )
            if (!rows.length) return null
            return (
              <section key={g}>
                <h3>{g}</h3>
                {rows.map((a) => {
                  const keys = keymap[a.id]
                  const custom = keys.join('|') !== FACTORY[a.id].join('|')
                  return (
                    <div key={a.id} className={`shortcut-row${capturing === a.id ? ' on' : ''}`}>
                      <span className="grow">{a.label}</span>
                      {keys.map((k) => (
                        <span key={k} className="kbd">
                          {comboLabel(k)}
                          <button className="link" aria-label={`Quitar ${comboLabel(k)} de ${a.label}`}
                            onClick={() => save({ ...keymap, [a.id]: keys.filter((x) => x !== k) }, null)}>×</button>
                        </span>
                      ))}
                      {!keys.length && <span className="muted small">Sin atajo</span>}
                      <button className="small" disabled={keys.length >= 4} onClick={() => { setNote(null); setCapturing(a.id) }}>
                        {capturing === a.id ? 'Esperando…' : 'Añadir'}
                      </button>
                      {custom && (
                        <button className="link small" onClick={() => save({ ...keymap, [a.id]: [...FACTORY[a.id]] }, null)}>De fábrica</button>
                      )}
                    </div>
                  )
                })}
              </section>
            )
          })}
        </div>
        <p className="muted small">
          Con el ratón, en la línea de tiempo: clic elige un clip; Ctrl+clic lo añade o lo quita; Mayús+clic elige el rango
          desde el último clip elegido (en varias pistas, lo que cae en ese intervalo); Ctrl+Mayús+clic añade ese rango.
          Arrastrar desde un hueco dibuja un recuadro; junto al borde, la vista se desplaza sola.
        </p>
        <p className="muted small">
          Las letras y cifras van por su tecla, sea cual sea la distribución del teclado. En la multicámara, las cifras 1–9 cambian de cámara. Los
          atajos se guardan en la carpeta de datos del editor.
        </p>
      </div>
    </div>
  )
}
