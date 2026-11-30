import { useState } from 'react'
import { X } from 'lucide-react'
import { BUILTIN_LAYOUTS, type Layout, MAX_LAYOUTS, type SavedLayout, withLayout } from './layout'

/** Diseños de la interfaz: los de fábrica y los propios (guardar el actual con un nombre, aplicar, borrar). Los propios
 * se guardan en este equipo. */
export function LayoutsDialog({ saved, onSave, onApply, current, onClose }: {
  saved: SavedLayout[]; onSave: (list: SavedLayout[]) => void; onApply: (l: Layout) => void; current: () => Layout; onClose: () => void
}) {
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const apply = (l: Layout) => {
    onApply(l)
    onClose()
  }
  const save = () => {
    try {
      onSave(withLayout(saved, name, current()))
      setName('')
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  return (
    <div className="modal-backdrop" onKeyDown={(e) => e.key === 'Escape' && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Diseños de la interfaz">
        <div className="panel-head">
          <h2>Diseños de la interfaz</h2>
          <button className="icon" onClick={onClose} aria-label="Cerrar">
            <X size={14} aria-hidden />
          </button>
        </div>
        <h3>De fábrica</h3>
        <div className="layout-list">
          {BUILTIN_LAYOUTS.map((b) => (
            <div key={b.id} className="layout-item">
              <div className="grow">
                <strong>{b.label}</strong>
                <span className="muted small">{b.hint}</span>
              </div>
              <button onClick={() => apply(b.layout)}>Usar</button>
            </div>
          ))}
        </div>
        <h3>Tuyos</h3>
        {saved.length === 0 && <p className="muted small">Todavía no has guardado ninguno.</p>}
        <div className="layout-list">
          {saved.map((s) => (
            <div key={s.name} className="layout-item">
              <strong className="grow">{s.name}</strong>
              <button onClick={() => apply(s.layout)}>Usar</button>
              <button className="link" aria-label={`Borrar el diseño ${s.name}`} onClick={() => onSave(saved.filter((x) => x !== s))}>Borrar</button>
            </div>
          ))}
        </div>
        <form className="row small" onSubmit={(e) => { e.preventDefault(); save() }}>
          <input maxLength={40} placeholder="Nombre para el diseño actual" value={name} onChange={(e) => setName(e.target.value)}
            aria-label="Nombre para guardar el diseño actual" className="grow" />
          <button type="submit" disabled={!name.trim()}>Guardar el actual</button>
        </form>
        {error && <p className="warn-text small">{error}</p>}
        <p className="muted small">
          Un diseño guarda el tamaño de las zonas, si se ven las bibliotecas y el inspector, y qué pestañas se abren. Caben {MAX_LAYOUTS} propios; con el mismo
          nombre se sustituye.
        </p>
      </div>
    </div>
  )
}
