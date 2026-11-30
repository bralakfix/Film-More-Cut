import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import type { HistoryEntry } from '../../api/types'
import { useProject } from '../../state/project'

export function HistoryPanel() {
  const { project } = useProject()
  const [history, setHistory] = useState<HistoryEntry[]>([])

  useEffect(() => {
    if (!project) return
    api<{ history: HistoryEntry[] }>('/api/project/history')
      .then((r) => setHistory(r.history))
      .catch(() => setHistory([]))
  }, [project?.version, project])

  return (
    <section className="side-panel">
      <div className="panel-head">
        <h2>Historial</h2>
      </div>
      {history.length === 0 ? (
        <p className="muted small">Sin cambios todavía.</p>
      ) : (
        <ol className="history">
          {history.map((h) => (
            <li key={h.seq} className={h.state === 'undone' ? 'undone' : ''}>
              {h.label}
              <span className="muted small"> · {new Date(h.ts).toLocaleTimeString('es-MX')}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
