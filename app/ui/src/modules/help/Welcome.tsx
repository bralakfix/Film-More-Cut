// Tutorial de bienvenida (etapa 10 del plan A–H): aparece una vez, se omite con Esc y se reabre desde «Ayuda».

import { useEffect, useRef, useState } from 'react'
import { api } from '../../api/client'
import { TOOLS } from '../toolbox/catalog'
import { sizeLabel, STEPS, toolNeeds, type ModelInfo } from './welcomeSteps'

export function Welcome({ onClose, onModels }: { onClose: () => void; onModels: () => void }) {
  const [step, setStep] = useState(0)
  const [models, setModels] = useState<ModelInfo[] | null>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const last = step === STEPS.length - 1
  const s = STEPS[step]

  useEffect(() => {
    api<{ models: ModelInfo[] }>('/api/models').then((r) => setModels(r.models)).catch(() => setModels([]))
  }, [])
  useEffect(() => {
    dialog.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      else if (e.key === 'ArrowRight' && !last) setStep((n) => n + 1)
      else if (e.key === 'ArrowLeft' && step > 0) setStep((n) => n - 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, last, step])

  return (
    <div className="modal-backdrop" role="presentation">
      <div className="modal welcome" role="dialog" aria-modal="true" aria-labelledby="welcome-title" tabIndex={-1} ref={dialog} data-testid="welcome">
        <p className="muted small">
          Paso {step + 1} de {STEPS.length}
        </p>
        <h2 id="welcome-title">{s.title}</h2>
        {s.body.map((p) => (
          <p key={p}>{p}</p>
        ))}
        {last && (
          <div className="welcome-models">
            {!models && <p className="muted small">Leyendo los modelos instalados…</p>}
            {models && (
              <table className="small">
                <thead>
                  <tr>
                    <th>Herramienta</th>
                    <th>Necesita</th>
                    <th>Estado</th>
                  </tr>
                </thead>
                <tbody>
                  {toolNeeds(TOOLS, models).map((t) =>
                    t.needs.map((n, i) => (
                      <tr key={`${t.tool}-${i}`}>
                        <td>{i === 0 ? t.tool : ''}</td>
                        <td>
                          {n.label}
                          {n.optional ? ' (opcional)' : ''}
                        </td>
                        <td className={n.installed ? 'ok-text' : 'muted'}>
                          {n.installed
                            ? 'Instalado'
                            : n.suggestion
                              ? `Falta · ${n.suggestion.name}: ${sizeLabel(n.suggestion.download_bytes)}, licencia ${n.suggestion.license}`
                              : 'Falta'}
                        </td>
                      </tr>
                    )),
                  )}
                </tbody>
              </table>
            )}
          </div>
        )}
        <div className="row">
          <button onClick={onClose}>{last ? 'Cerrar' : 'Omitir'}</button>
          <span className="spacer" />
          {step > 0 && <button onClick={() => setStep(step - 1)}>Atrás</button>}
          {last ? (
            <button className="primary" onClick={() => { onClose(); onModels() }}>
              Abrir «Modelos de IA»
            </button>
          ) : (
            <button className="primary" onClick={() => setStep(step + 1)}>
              Siguiente
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
