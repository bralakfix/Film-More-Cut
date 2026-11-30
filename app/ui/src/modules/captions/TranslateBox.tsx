import { useEffect, useState } from 'react'
import { api, bridge, post } from '../../api/client'
import { useProject } from '../../state/project'

interface TranslateResult {
  target: string
  translated: number
  reviewed: number
  sets: Record<string, { translations: Record<string, string>; discarded: number }>
}

/** Traducción de los subtítulos con el modelo de lenguaje local: se exporta el SRT/VTT traducido sin tocar el proyecto, o
 * se usa en el montaje (sustituye los subtítulos en un paso que se deshace). */
export function TranslateBox() {
  const { jobs, setError, refresh } = useProject()
  const [languages, setLanguages] = useState<{ id: string; name: string }[]>([])
  const [target, setTarget] = useState('en')
  const [jobId, setJobId] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const job = jobs.find((j) => j.id === jobId)
  const running = job && ['queued', 'running', 'cancelling'].includes(job.status)
  const result = job?.status === 'done' ? (job.result as unknown as TranslateResult) : null
  const sample = result ? Object.values(result.sets).flatMap((s) => Object.values(s.translations)).slice(0, 3) : []
  const name = (id: string) => languages.find((l) => l.id === id)?.name ?? id

  useEffect(() => {
    api<{ languages: { id: string; name: string }[] }>('/api/captions/translate/languages')
      .then((r) => setLanguages(r.languages))
      .catch(() => setLanguages([]))
  }, [])

  const run = async (fn: () => Promise<void>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const start = () =>
    run(async () => {
      setNote(null)
      setJobId((await post<{ id: string }>('/api/captions/translate', { target })).id)
    })

  const exportAs = (format: 'srt' | 'vtt') =>
    run(async () => {
      const r = await post<{ path: string; cues: number; untranslated: number }>(`/api/captions/translate/${jobId}/export`, { format })
      setNote(`Guardado ${r.path} (${r.cues} subtítulos${r.untranslated ? `; ${r.untranslated} sin traducir, en el idioma original` : ''}).`)
      const reveal = bridge().revealPath
      if (reveal) void reveal(r.path)
    })

  const use = () =>
    run(async () => {
      const r = await post<{ untranslated: number }>(`/api/captions/translate/${jobId}/use`)
      setNote(`Los subtítulos del montaje están ahora en ${name(result!.target)}${r.untranslated ? ` (${r.untranslated} sin traducir)` : ''}. Ctrl+Z vuelve al original.`)
      setJobId(null)
      await refresh()
    })

  return (
    <div className="proofread">
      <h4>Traducir (modelo de lenguaje local)</h4>
      <p className="muted small">
        Traduce cada subtítulo y lo deja en el mismo tiempo que el original. Puedes guardar el SRT o VTT traducido sin cambiar el proyecto (para subirlo a
        YouTube, por ejemplo) o usar la traducción en el montaje. Revísala: el modelo local puede equivocarse.
      </p>
      {running ? (
        <div className="row small">
          <progress max={1} value={job?.progress ?? 0} />
          <span>{job?.message ?? 'En cola…'}</span>
        </div>
      ) : (
        <div className="row small">
          <select value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Idioma de destino">
            {languages.map((l) => (
              <option key={l.id} value={l.id}>
                {l.name}
              </option>
            ))}
          </select>
          <button onClick={() => void start()}>Traducir</button>
        </div>
      )}
      {job?.status === 'failed' && <p className="warn-text small">{job.error?.user_message}</p>}
      {result && (
        <>
          <p className="small">
            Traducidos {result.translated} de {result.reviewed} al {name(result.target)}
            {result.translated < result.reviewed ? '; el resto se queda en el idioma original' : ''}.
          </p>
          {sample.length > 0 && (
            <ul className="small muted translate-sample">
              {sample.map((t) => (
                <li key={t}>{t}</li>
              ))}
            </ul>
          )}
          <div className="row small wrap">
            <button onClick={() => void exportAs('srt')}>Guardar SRT</button>
            <button onClick={() => void exportAs('vtt')}>Guardar VTT</button>
            <button className="primary" onClick={() => void use()}>
              Usar en el montaje
            </button>
          </div>
        </>
      )}
      {note && <p className="small">{note}</p>}
    </div>
  )
}
