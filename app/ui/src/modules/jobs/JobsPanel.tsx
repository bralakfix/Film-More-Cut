import { useEffect, useState, type ReactNode } from 'react'
import type { Job } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { useProject } from '../../state/project'
import {
  blockersOf, detailLines, elapsedSeconds, formatDuration, isActive, jobReport, labelOf, resourcesLabel, retryBlock,
  retryHint, statusLine,
} from './jobInfo'

const STATUS: Record<Job['status'], { text: string; tone: string }> = {
  queued: { text: 'En cola', tone: 'info' },
  running: { text: 'En curso', tone: 'warn' },
  cancelling: { text: 'Cancelando', tone: 'warn' },
  cancelled: { text: 'Cancelada', tone: 'off' },
  failed: { text: 'Falló', tone: 'bad' },
  done: { text: 'Lista', tone: 'ok' },
}

function eta(seconds: number | null | undefined): string {
  if (seconds == null) return ''
  return `quedan ${formatDuration(Math.ceil(seconds))}`
}

/** Hora actual que avanza cada segundo SOLO mientras hay tareas en marcha (el tiempo transcurrido). Así el reloj no
 *  redibuja nada cuando no hay tareas, y solo redibuja este panel, no el editor. */
function useNow(ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!ticking) return
    setNow(Date.now())
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [ticking])
  return now
}

/** Panel «Tareas». Es el MISMO componente en el panel lateral y en la ventana flotante (nunca los dos a la vez).
 *  `actions`: botones extra de la cabecera (los de la ventana flotante). */
export function JobsPanel({ actions }: { actions?: ReactNode } = {}) {
  const { jobs, cancelJob, retryJob } = useProject()
  const active = jobs.filter(isActive)
  const recent = jobs.filter((j) => !active.includes(j)).slice(0, 8)
  const now = useNow(active.some((j) => j.status === 'running' || j.status === 'cancelling'))
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState<Set<string>>(new Set())
  const [copied, setCopied] = useState<string | null>(null)

  const retry = (id: string) => {
    setBusy((s) => new Set(s).add(id))
    retryJob(id)
      .catch(() => undefined) // el motivo ya se muestra en la barra de errores del proyecto
      .finally(() => setBusy((s) => {
        const next = new Set(s)
        next.delete(id)
        return next
      }))
  }
  const copy = (job: Job) => {
    const text = jobReport(job, now)
    navigator.clipboard?.writeText(text).then(
      () => setCopied(job.id),
      () => setCopied(null),
    )
  }

  return (
    <section className="side-panel">
      <div className="panel-head">
        <h2>Tareas</h2>
        <span className="muted small">{active.length ? `${active.length} activas` : 'Sin tareas activas'}</span>
        {actions}
      </div>
      <ul className="jobs">
        {[...active, ...recent].map((j) => {
          const elapsed = elapsedSeconds(j, now)
          const resources = resourcesLabel(j.resources)
          const blocked = retryBlock(j)
          const finished = j.status === 'failed' || j.status === 'cancelled'
          return (
            <li key={j.id} data-testid="job-row">
              <div className="row">
                <span className="job-label" title={j.message ?? j.type}>
                  {labelOf(j)}
                </span>
                {j.retry_of && <Chip text="Reintento" tone="info" />}
                <Chip text={STATUS[j.status].text} tone={STATUS[j.status].tone} />
              </div>
              {(j.status === 'running' || j.status === 'queued') && (
                <div className="row">
                  <progress max={1} value={j.progress} />
                  <span className="muted small">
                    {Math.round(j.progress * 100)} % {eta(j.eta_s)}
                  </span>
                  <button className="link" onClick={() => void cancelJob(j.id).catch(() => undefined)}>
                    Cancelar
                  </button>
                </div>
              )}
              <div className="small muted job-meta">
                {elapsed != null && <span>{isActive(j) ? 'lleva' : 'tardó'} {formatDuration(elapsed)}</span>}
                {resources && <span title="Lo que la tarea reserva en la cola">{resources}</span>}
              </div>
              {j.status === 'running' && j.message && !['Completado', 'Falló', 'Cancelado'].includes(j.message) && !j.message.startsWith(labelOf(j).split(':')[0]) && (
                <div className="small muted">{j.message}</div>
              )}
              {blockersOf(j, jobs).length > 0 && <div className="small muted">{statusLine(j, jobs)}</div>}
              {j.error && <div className="small bad-text">{j.error.user_message}</div>}
              <div className="row job-actions">
                {finished && blocked === null && (
                  <button className="link" disabled={busy.has(j.id)} title={retryHint(j)} onClick={() => retry(j.id)}>
                    {busy.has(j.id) ? 'Reintentando…' : 'Reintentar'}
                  </button>
                )}
                {finished && blocked !== null && <span className="small muted">{blocked}</span>}
                <button className="link" aria-expanded={open === j.id} onClick={() => setOpen(open === j.id ? null : j.id)}>
                  {open === j.id ? 'Ocultar detalles' : 'Detalles'}
                </button>
              </div>
              {open === j.id && (
                <div className="job-details small">
                  <dl>
                    {detailLines(j, now).map(([k, v]) => (
                      <div key={k}>
                        <dt>{k}</dt>
                        <dd>{v}</dd>
                      </div>
                    ))}
                  </dl>
                  <button className="link" onClick={() => copy(j)}>
                    {copied === j.id ? 'Informe copiado' : 'Copiar informe'}
                  </button>
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
