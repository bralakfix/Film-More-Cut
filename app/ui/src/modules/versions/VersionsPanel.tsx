import { useCallback, useEffect, useState } from 'react'
import { api, del, patch, post } from '../../api/client'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { useProject } from '../../state/project'

interface VersionInfo {
  id: string
  name: string
  kind: 'manual' | 'short' | 'clean'
  created_at: string
  duration: number
  clips: number
  delta: number
  meta: {
    target_s?: number | null
    removed_s?: number
    reached?: boolean
    method?: string
    notes?: string[]
    cleanup?: Record<string, number>
    dropped?: { text: string; at_s: number; seconds: number; score: number }[]
  }
}
interface VersionList {
  versions: VersionInfo[]
  current_duration: number
  has_captions: boolean
  llm: { ready: boolean; model: string | null }
}

const KIND: Record<VersionInfo['kind'], string> = { manual: 'Guardada', short: 'Corta', clean: 'Limpia' }
const CATEGORY: Record<string, string> = { silence: 'pausas', filler: 'muletillas', repetition: 'repeticiones', false_start: 'falsos arranques' }
const secs = (flicks: number) => (flicks / F).toFixed(1).replace('.', ',')

/** Versiones alternativas del montaje: guardar la actual, generar una corta o limpia, restaurar y exportar. */
export function VersionsPanel() {
  const { project, jobs, setError } = useProject()
  const [data, setData] = useState<VersionList | null>(null)
  const [target, setTarget] = useState(60)
  const [useLlm, setUseLlm] = useState(true)
  const [name, setName] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  // Renombrar en la propia tarjeta: Electron no admite window.prompt.
  const [renaming, setRenaming] = useState<{ id: string; value: string } | null>(null)
  const running = jobs.find((j) => j.type === 'versions.generate' && ['queued', 'running', 'cancelling'].includes(j.status))
  const lastDone = jobs.find((j) => j.type === 'versions.generate' && j.status === 'done')
  const failed = jobs.find((j) => j.type === 'versions.generate' && j.status === 'failed')
  const version = project?.version

  const reload = useCallback(() => api<VersionList>('/api/versions').then(setData).catch(() => setData(null)), [])
  useEffect(() => {
    void reload()
  }, [reload, version, lastDone?.id])

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
    void reload()
  }

  const commitRename = () => {
    if (!renaming) return
    const v = data?.versions.find((x) => x.id === renaming.id)
    const next = renaming.value.trim()
    setRenaming(null)
    if (v && next && next !== v.name) void guard(() => patch(`/api/versions/${v.id}`, { name: next }))
  }

  const exportVersion = (v: VersionInfo, profile: string) =>
    guard(async () => {
      await post(`/api/versions/${v.id}/export`, { profile_id: profile })
      setNotice(`Exportando «${v.name}»: sigue el avance en la pestaña Tareas; el archivo queda en la carpeta de exportaciones.`)
    })

  return (
    <section className="side-panel versions">
      <div className="panel-head">
        <h2>Versiones</h2>
        <span className="muted small">{data?.versions.length ?? 0}</span>
      </div>
      <p className="muted small">
        Una versión es una copia de la línea de tiempo. Puedes guardar la actual, generar una <strong>corta</strong> (a la duración que pidas) o una <strong>limpia</strong>,
        compararlas y exportar la que prefieras sin perder las demás. Generar no cambia tu montaje.
      </p>

      <div className="row">
        <input type="text" value={name} maxLength={80} placeholder="Nombre (opcional)" onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
        <button disabled={!data || data.current_duration === 0} onClick={() => void guard(async () => { await post('/api/versions', { name: name.trim() || null }); setName('') })}>
          Guardar la actual
        </button>
      </div>

      <h3>Generar con IA</h3>
      {data && !data.has_captions && <p className="banner small">Primero genera los subtítulos del video (pestaña Subtítulos): las versiones se basan en lo que se dice.</p>}
      <label className="field-label">
        Duración de la versión corta: {target} s
        <input type="range" min={10} max={Math.max(120, Math.round((data?.current_duration ?? 0) / F))} step={5} value={target} onChange={(e) => setTarget(Number(e.target.value))} />
      </label>
      <label className="check" title={data?.llm.ready ? '' : 'Instala el modelo de lenguaje desde «Modelos de IA».'}>
        <input type="checkbox" checked={useLlm && !!data?.llm.ready} disabled={!data?.llm.ready} onChange={(e) => setUseLlm(e.target.checked)} />
        Valorar la importancia de cada frase con el modelo local
      </label>
      {running ? (
        <div className="row small">
          <progress max={1} value={running.progress} />
          <span>{Math.round(running.progress * 100)} %</span>
          <span className="muted">{running.message}</span>
        </div>
      ) : (
        <div className="row wrap">
          <button className="primary" disabled={!data?.has_captions} onClick={() => void guard(() => post('/api/versions/generate', { kind: 'short', target_s: target, use_llm: useLlm && !!data?.llm.ready }))}>
            Generar versión corta
          </button>
          <button disabled={!data?.has_captions} onClick={() => void guard(() => post('/api/versions/generate', { kind: 'clean', use_llm: false }))}>
            Generar versión limpia
          </button>
        </div>
      )}
      {failed && !running && <div className="banner error small">{failed.error?.user_message}</div>}

      {notice && <p className="banner info small">{notice}</p>}
      <h3>Tus versiones</h3>
      {data?.versions.length === 0 && <p className="muted small">Aún no hay versiones.</p>}
      {data?.versions.map((v) => (
        <div key={v.id} className="version-card" data-testid="version">
          <div className="row wrap small">
            {renaming?.id === v.id ? (
              <input
                type="text"
                autoFocus
                aria-label="Nuevo nombre de la versión"
                value={renaming.value}
                maxLength={80}
                onChange={(e) => setRenaming({ id: v.id, value: e.target.value })}
                onBlur={commitRename}
                onKeyDown={(e) => {
                  e.stopPropagation()
                  if (e.key === 'Enter') commitRename()
                  else if (e.key === 'Escape') setRenaming(null)
                }}
              />
            ) : (
              <strong>{v.name}</strong>
            )}
            <span className="chip info">{KIND[v.kind]}</span>
            <span className="muted">{secs(v.duration)} s</span>
            {v.delta !== 0 && <span className={`chip ${v.delta < 0 ? 'ok' : 'warn'}`}>{v.delta < 0 ? '−' : '+'}{secs(Math.abs(v.delta))} s frente a la actual</span>}
          </div>
          {v.meta.notes?.map((n) => (
            <p key={n} className="warn-text small">
              {n}
            </p>
          ))}
          {v.kind === 'short' && v.meta.reached === false && <p className="warn-text small">No llega a la duración pedida ({v.meta.target_s} s).</p>}
          <div className="row wrap">
            <button className="primary" onClick={() => void guard(() => post(`/api/versions/${v.id}/restore`))} title="Pone esta versión como el montaje (se puede deshacer)">
              Usar como montaje
            </button>
            <button onClick={() => void exportVersion(v, 'review-540p')} title="Exporta esta versión en baja resolución para verla">
              Vista previa
            </button>
            <button onClick={() => void exportVersion(v, 'youtube-1080p')}>Exportar 1080p</button>
            <button onClick={() => setOpen(open === v.id ? null : v.id)}>{open === v.id ? 'Ocultar detalle' : 'Detalle'}</button>
            <button onClick={() => setRenaming({ id: v.id, value: v.name })}>Renombrar</button>
            <button onClick={() => void guard(() => del(`/api/versions/${v.id}`))}>Borrar</button>
          </div>
          {open === v.id && (
            <div className="small">
              <p className="muted">
                {v.clips} clips · método: {v.meta.method === 'llm' ? 'modelo de lenguaje local' : v.meta.method === 'heuristic' ? 'heurística sin modelo' : '—'}
                {v.meta.removed_s !== undefined ? ` · se quitaron ${String(v.meta.removed_s).replace('.', ',')} s` : ''}
              </p>
              {v.meta.cleanup && Object.keys(v.meta.cleanup).length > 0 && (
                <p>Limpieza: {Object.entries(v.meta.cleanup).map(([k, n]) => `${n} ${CATEGORY[k] ?? k}`).join(', ')}.</p>
              )}
              {v.meta.dropped && v.meta.dropped.length > 0 && (
                <>
                  <strong>Frases quitadas</strong>
                  <ul>
                    {v.meta.dropped.map((d) => (
                      <li key={`${d.at_s}-${d.text}`}>
                        <span className="muted">{d.at_s.toFixed(1).replace('.', ',')} s · {d.seconds.toFixed(1).replace('.', ',')} s</span> «{d.text}»
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
        </div>
      ))}
    </section>
  )
}
