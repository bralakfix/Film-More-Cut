import { useState } from 'react'
import { X } from 'lucide-react'
import { fileName } from '../../shared/media'
import { ATTRIBUTE_GROUPS, useEditor, type AttributeGroup } from '../editor/EditorContext'

/** Pegar atributos (Ctrl+Alt+V): elige qué grupos del clip copiado se aplican a los clips seleccionados. */
export function PasteAttributesDialog({ onClose }: { onClose: () => void }) {
  const ed = useEditor()
  const source = ed.clipboard[0]?.clip
  // Marcados de entrada: los grupos en los que el clip copiado tiene algo (pegar uno vacío quita esos ajustes del destino).
  const has = (keys: readonly string[]) =>
    keys.some((k) => (source?.params ?? {})[k] !== undefined || ((source?.automation ?? {}) as Record<string, unknown>)[k] !== undefined)
  const [groups, setGroups] = useState<Set<AttributeGroup>>(new Set(ATTRIBUTE_GROUPS.filter((g) => has(g.keys)).map((g) => g.id)))
  const media = source ? ed.mediaById.get(source.media_id ?? '') : undefined
  const name = source ? (source.scene ? (source.name ?? 'Gráfico') : media ? fileName(media.path) : 'Clip') : null
  const toggle = (id: AttributeGroup) =>
    setGroups((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  return (
    <div className="modal-backdrop" onKeyDown={(e) => e.key === 'Escape' && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Pegar atributos">
        <div className="panel-head">
          <h2>Pegar atributos</h2>
          <button className="icon" onClick={onClose} aria-label="Cerrar">
            <X size={14} aria-hidden />
          </button>
        </div>
        {!source ? (
          <p className="muted">Copia antes un clip (Ctrl+C): sus atributos son los que se pegan.</p>
        ) : ed.selection.size === 0 ? (
          <p className="muted">Selecciona los clips en los que quieres pegar los atributos de «{name}».</p>
        ) : (
          <>
            <p className="small">
              De «{name}» {ed.selection.size === 1 ? 'al clip seleccionado' : `a los ${ed.selection.size} clips seleccionados`}. Cada grupo
              marcado deja los clips con los mismos valores y keyframes que el original (lo que el original no tiene, se quita).
            </p>
            {ATTRIBUTE_GROUPS.map((g) => (
              <label key={g.id} className="check">
                <input type="checkbox" checked={groups.has(g.id)} onChange={() => toggle(g.id)} />
                {g.label}
                {!has(g.keys) && <span className="muted small"> — el original no tiene: se quitaría del destino</span>}
              </label>
            ))}
            <p className="muted small">En los clips de audio se omiten los grupos de imagen. Se puede deshacer.</p>
          </>
        )}
        <div className="row">
          <button
            className="primary"
            disabled={!source || ed.selection.size === 0 || groups.size === 0}
            onClick={() => {
              ed.actions.pasteAttributes([...groups])
              onClose()
            }}
          >
            Pegar
          </button>
          <button onClick={onClose}>Cancelar</button>
        </div>
      </div>
    </div>
  )
}
