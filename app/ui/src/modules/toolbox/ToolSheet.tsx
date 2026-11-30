// Ficha de una herramienta: qué hace, su estado real, qué hay hoy, qué falta y cómo abrirla (o la alternativa).
import { useEffect } from 'react'
import { X } from 'lucide-react'
import { CATEGORIES, STATUS_HINT, STATUS_LABEL, type Tool, type ToolOpen } from './catalog'
import { unmetRequirements, type Availability } from './filter'

export function ToolSheet({ tool, availability, hasProject, onClose, onRun, onNewProject, onGoHome, onModels }: {
  tool: Tool
  availability: Availability | null
  hasProject: boolean
  onClose: () => void
  onRun: (open: ToolOpen) => void
  onNewProject: () => void
  onGoHome: () => void
  onModels: () => void
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const unmet = unmetRequirements(tool, availability)
  const openable = tool.open.to !== 'sheet'
  const needsProject = (o: ToolOpen) => o.to !== 'sheet'
  const blocked = unmet.some((u) => !u.optional)

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal tool-sheet" role="dialog" aria-modal="true" aria-labelledby="tool-sheet-title">
        <div className="panel-head">
          <span className={`tool-art small cat-${tool.category}`} aria-hidden>
            <tool.icon size={22} />
          </span>
          <h2 id="tool-sheet-title">{tool.name}</h2>
          <span className="spacer" />
          <button className="icon" onClick={onClose} aria-label="Cerrar">
            <X size={16} aria-hidden />
          </button>
        </div>
        <p>{tool.description}</p>
        <dl className="sheet-facts">
          <dt>Estado</dt>
          <dd>
            <span className={`tool-status st-${tool.status}`}>{STATUS_LABEL[tool.status]}</span>{' '}
            <span className="muted small">{STATUS_HINT[tool.status]}</span>
          </dd>
          <dt>Categoría</dt>
          <dd>{CATEGORIES.find((c) => c.id === tool.category)?.label}</dd>
          <dt>IA</dt>
          <dd>{tool.ai ? 'Sí, local (sin conexión ni servicios de pago)' : 'No'}</dd>
          {tool.now && (
            <>
              <dt>Qué hay hoy</dt>
              <dd>{tool.now}</dd>
            </>
          )}
          {tool.missing && (
            <>
              <dt>{tool.status === 'ready' ? 'Límites' : 'Qué falta'}</dt>
              <dd>{tool.missing}</dd>
            </>
          )}
          {unmet.length > 0 && (
            <>
              <dt>En este equipo</dt>
              <dd>
                {unmet.map((u) => (
                  <div key={u.label}>
                    Falta {u.label.charAt(0).toLowerCase() + u.label.slice(1)}
                    {u.optional ? ' (opcional: mejora el resultado)' : ''}.
                  </div>
                ))}
                <button className="link" onClick={onModels}>
                  Ver los modelos de IA (tamaño y licencia antes de descargar)
                </button>
              </dd>
            </>
          )}
        </dl>
        {(openable || tool.alternative) && !hasProject && (
          <p className="banner small">Esta herramienta trabaja sobre un proyecto: crea uno o abre uno y se abrirá al entrar.</p>
        )}
        <div className="row end">
          {tool.alternative && hasProject && (
            <button onClick={() => onRun(tool.alternative!.open)}>{tool.alternative.label}</button>
          )}
          {!hasProject && (openable || tool.alternative) ? (
            <>
              <button onClick={onGoHome}>Abrir un proyecto</button>
              <button className="primary" onClick={onNewProject}>
                Nuevo proyecto
              </button>
            </>
          ) : (
            openable &&
            needsProject(tool.open) && (
              <button className="primary" onClick={() => onRun(tool.open)} disabled={blocked}
                title={blocked ? 'Instala primero lo que falta' : ''}>
                Abrir la herramienta
              </button>
            )
          )}
          {!openable && !tool.alternative && <button onClick={onClose}>Entendido</button>}
        </div>
      </div>
    </div>
  )
}
