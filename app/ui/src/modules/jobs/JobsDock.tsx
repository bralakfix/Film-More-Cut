// Ventana flotante de Tareas (etapa 1 del plan A–H). Se abre sola cuando empieza una tarea larga, SIN tocar el panel
// lateral: el panel que tuviera abierto el usuario (con lo que estuviera escribiendo) sigue montado debajo. No toma el
// foco del teclado: solo aparece. Muestra el mismo componente que el panel lateral (`JobsPanel`) y nunca a la vez que él.
import { useEffect, useRef, useState } from 'react'
import { ListChecks, Minus, X } from 'lucide-react'
import { useProject } from '../../state/project'
import { JobsPanel } from './JobsPanel'
import { allSettledOk, isActive, labelOf, newLongJobs } from './jobInfo'

const AUTO_OPEN_KEY = 'vedit.jobs.autoOpen'
/** Segundos que sigue abierta la ventana cuando todo terminó bien, antes de plegarse a la ficha. */
export const COLLAPSE_AFTER_MS = 10_000

/** Preferencia «Abrir Tareas al empezar un proceso largo» (de este equipo; activada si no se puede leer). */
export function readAutoOpen(): boolean {
  try {
    return localStorage.getItem(AUTO_OPEN_KEY) !== 'false'
  } catch {
    return true
  }
}

export function writeAutoOpen(value: boolean): void {
  try {
    localStorage.setItem(AUTO_OPEN_KEY, String(value))
  } catch {
    /* sin almacenamiento: vale solo para esta sesión */
  }
}

type Mode = 'hidden' | 'open' | 'min'

export function JobsDock({ enabled, sidePanelOpen, onOpenPanel }: { enabled: boolean; sidePanelOpen: boolean; onOpenPanel: () => void }) {
  const { jobs } = useProject()
  const since = useRef(Date.now()) // las tareas de antes de abrir el editor no abren la ventana
  const announced = useRef(new Set<string>())
  const [tracked, setTracked] = useState<Set<string>>(new Set())
  const [mode, setMode] = useState<Mode>('hidden')
  const [said, setSaid] = useState('')

  // Tareas largas nuevas: se anuncian una vez y, si está activado, abren la ventana.
  useEffect(() => {
    const fresh = newLongJobs(jobs, since.current, announced.current)
    if (!fresh.length) return
    fresh.forEach((j) => announced.current.add(j.id))
    setTracked((prev) => new Set([...prev, ...fresh.map((j) => j.id)]))
    setSaid(`Tarea iniciada: ${labelOf(fresh[0])}`)
    if (enabled) setMode('open')
  }, [jobs, enabled])

  // Si el usuario abre Tareas en el panel lateral, la ventana se pliega (nunca dos paneles de Tareas a la vez).
  useEffect(() => {
    if (sidePanelOpen) setMode((m) => (m === 'open' ? 'min' : m))
  }, [sidePanelOpen])

  // Todo terminó bien: se pliega a la ficha pasados unos segundos. Si algo falló, se queda abierta.
  const settled = allSettledOk(jobs, tracked)
  useEffect(() => {
    if (mode !== 'open' || !settled) return
    const id = window.setTimeout(() => setMode('min'), COLLAPSE_AFTER_MS)
    return () => window.clearTimeout(id)
  }, [mode, settled])

  if (!enabled || sidePanelOpen || mode === 'hidden') return <span className="visually-hidden" aria-live="polite">{said}</span>

  const active = jobs.filter(isActive).length
  const failed = jobs.some((j) => tracked.has(j.id) && j.status === 'failed')
  if (mode === 'min') {
    if (!active && !failed) return <span className="visually-hidden" aria-live="polite">{said}</span>
    return (
      <button className="jobs-dock-pill" onClick={() => setMode('open')} title="Mostrar las tareas">
        <ListChecks size={14} aria-hidden />
        {active ? `${active} ${active === 1 ? 'tarea activa' : 'tareas activas'}` : 'Una tarea falló'}
      </button>
    )
  }
  return (
    <aside className="jobs-dock" aria-label="Tareas en curso" onKeyDown={(e) => e.key === 'Escape' && setMode('min')}>
      <span className="visually-hidden" aria-live="polite">{said}</span>
      <JobsPanel
        actions={
          <span className="row jobs-dock-actions">
            <button className="link small" onClick={onOpenPanel} title="Abrir Tareas en el panel lateral">
              Panel
            </button>
            <button className="icon" onClick={() => setMode('min')} aria-label="Minimizar las tareas" title="Minimizar">
              <Minus size={14} aria-hidden />
            </button>
            <button className="icon" onClick={() => setMode('hidden')} aria-label="Cerrar las tareas" title="Cerrar (se abre otra vez con la próxima tarea)">
              <X size={14} aria-hidden />
            </button>
          </span>
        }
      />
    </aside>
  )
}
