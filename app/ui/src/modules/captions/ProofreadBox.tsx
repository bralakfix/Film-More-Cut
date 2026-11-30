import { useEffect, useState } from 'react'
import { post } from '../../api/client'
import { useProject } from '../../state/project'

interface Suggestion {
  set_id: string
  segment_id: string
  original: string
  text: string
  changes: { from: string; to: string }[]
}

interface ProofreadResult {
  suggestions: Suggestion[]
  reviewed: number
  rejected: number
}

const key = (s: Suggestion) => `${s.set_id}/${s.segment_id}`

/** Revisión ortográfica de los subtítulos con el modelo de lenguaje local: propone, tú eliges y se aplica en un paso. */
export function ProofreadBox() {
  const { jobs, setError, refresh } = useProject()
  const [jobId, setJobId] = useState<string | null>(null)
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [applied, setApplied] = useState<string | null>(null)
  const job = jobs.find((j) => j.id === jobId)
  const running = job && ['queued', 'running', 'cancelling'].includes(job.status)
  const result = job?.status === 'done' ? (job.result as unknown as ProofreadResult) : null

  // Al terminar, se marcan todas las propuestas (se pueden desmarcar antes de aplicar).
  useEffect(() => {
    if (result) setChosen(new Set(result.suggestions.map(key)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.status])

  const start = async () => {
    setError(null)
    setApplied(null)
    try {
      setJobId((await post<{ id: string }>('/api/captions/proofread')).id)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const apply = async () => {
    if (!result) return
    try {
      const items = result.suggestions.filter((s) => chosen.has(key(s)))
      const r = await post<{ applied: number; skipped: number }>('/api/captions/proofread/apply', { items })
      setApplied(`Corregidos ${r.applied} subtítulos${r.skipped ? ` (${r.skipped} habían cambiado y se omitieron)` : ''}. Se puede deshacer.`)
      setJobId(null)
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <div className="proofread">
      <h4>Ortografía (modelo de lenguaje local)</h4>
      <p className="muted small">
        Propone correcciones de tildes, letras confundidas y palabras mal reconocidas. No cambia la forma de hablar; lo que reescribe demasiado se
        descarta. Nada se aplica hasta que lo aceptes.
      </p>
      {running ? (
        <div className="row small">
          <progress max={1} value={job?.progress ?? 0} />
          <span>{job?.message ?? 'En cola…'}</span>
        </div>
      ) : (
        <button onClick={() => void start()}>Revisar ortografía</button>
      )}
      {job?.status === 'failed' && <p className="warn-text small">{job.error?.user_message}</p>}
      {applied && <p className="small">{applied}</p>}
      {result && (
        <>
          <p className="small">
            {result.suggestions.length === 0
              ? `Revisados ${result.reviewed} subtítulos: sin faltas que corregir.`
              : `${result.suggestions.length} correcciones en ${result.reviewed} subtítulos.`}
            {result.rejected > 0 && <span className="muted"> {result.rejected} propuestas descartadas por cambiar demasiado.</span>}
          </p>
          <ul className="proofread-list">
            {result.suggestions.map((s) => (
              <li key={key(s)}>
                <label className="check">
                  <input type="checkbox" checked={chosen.has(key(s))}
                    onChange={(e) => {
                      const next = new Set(chosen)
                      if (e.target.checked) next.add(key(s))
                      else next.delete(key(s))
                      setChosen(next)
                    }} />
                  <span>
                    {s.changes.map((c, i) => (
                      <span key={i} className="change">
                        {c.from && <del>{c.from}</del>} {c.to && <ins>{c.to}</ins>}
                      </span>
                    ))}
                    <span className="muted small"> — {s.text}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          {result.suggestions.length > 0 && (
            <div className="row">
              <button className="primary" disabled={chosen.size === 0} onClick={() => void apply()}>
                Aplicar {chosen.size}
              </button>
              <button onClick={() => setJobId(null)}>Descartar</button>
            </div>
          )}
        </>
      )}
    </div>
  )
}
