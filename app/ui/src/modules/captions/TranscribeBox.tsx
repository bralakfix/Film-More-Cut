import { useEffect, useMemo, useState } from 'react'
import { post } from '../../api/client'
import type { AsrProfile, Job, ModelsListing } from '../../api/types'
import { fileName } from '../../shared/media'
import { useApi } from '../../shared/useApi'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { languageLabel } from './helpers'

interface Result {
  applied: boolean
  reason?: string
  words?: number
  segments?: number
  uncertain?: number
  language?: string
  cached?: boolean
  engine?: { device?: string; compute_type?: string; fallback?: string | null }
  stats?: { realtime_factor?: number; audio_s?: number; transcribe_s?: number }
}

/** Genera la transcripción de un medio con el modelo activo (GPU o CPU) y muestra su progreso y resultado. */
export function TranscribeBox() {
  const ed = useEditor()
  const { jobs, cancelJob, setError } = useProject()
  const models = useApi<ModelsListing>('/api/models')
  const profiles = useApi<{ default: string; profiles: AsrProfile[] }>('/api/asr/profiles')
  const candidates = useMemo(
    () => ed.media.filter((m) => m.kind === 'audio' || (m.kind === 'video' && m.probe.audio)),
    [ed.media],
  )
  const [mediaId, setMediaId] = useState('')
  const [profile, setProfile] = useState('')
  const [autoAdjust, setAutoAdjust] = useState(true)
  const [starting, setStarting] = useState(false)

  useEffect(() => {
    if (!mediaId || !candidates.some((m) => m.id === mediaId)) {
      const selectedClip = ed.tracks.flatMap((t) => t.clips).find((c) => ed.selection.has(c.id))
      setMediaId(candidates.find((m) => m.id === selectedClip?.media_id)?.id ?? candidates[0]?.id ?? '')
    }
  }, [candidates, mediaId, ed.tracks, ed.selection])
  useEffect(() => {
    if (!profile && profiles.data) setProfile(profiles.data.default)
  }, [profile, profiles.data])

  const jobsNow = jobs.filter((j) => j.type === 'asr.transcribe')
  const running = jobsNow.find((j) => ['queued', 'running', 'cancelling'].includes(j.status))
  const last: Job | undefined = jobsNow.find((j) => j.status === 'done' || j.status === 'failed')
  const result = last?.status === 'done' ? (last.result as unknown as Result) : null
  const active = models.data?.models.find((m) => m.active)

  const start = async () => {
    setStarting(true)
    setError(null)
    try {
      await post('/api/project/captions/transcribe', { media_id: mediaId, profile, auto_adjust: autoAdjust })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setStarting(false)
    }
  }

  if (candidates.length === 0) {
    return <p className="muted small">Importa un video o un audio con voz para generar subtítulos.</p>
  }
  if (!models.data) return <p className="muted small">Comprobando los modelos de voz…</p>

  return (
    <div className="transcribe">
      {!active ? (
        <div className="banner small">
          Para transcribir hace falta un modelo de voz local (se descarga una sola vez, con tu confirmación).{' '}
          <button className="link" onClick={ed.openModels}>
            Abrir modelos de voz
          </button>
        </div>
      ) : (
        <p className="muted small">
          Modelo: <strong>{active.name}</strong> ·{' '}
          {models.data?.gpu && active.devices.includes('gpu') ? 'se usará la GPU si tiene memoria libre' : 'se usará la CPU'} ·{' '}
          <button className="link" onClick={ed.openModels}>
            cambiar
          </button>
        </p>
      )}
      <label className="select-field">
        Medio a transcribir
        <select value={mediaId} onChange={(e) => setMediaId(e.target.value)} disabled={!!running}>
          {candidates.map((m) => (
            <option key={m.id} value={m.id}>
              {fileName(m.path)}
            </option>
          ))}
        </select>
      </label>
      <label className="select-field">
        Idioma
        <select value={profile} onChange={(e) => setProfile(e.target.value)} disabled={!!running}>
          {profiles.data?.profiles.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </label>
      <label className="check">
        <input type="checkbox" checked={autoAdjust} onChange={(e) => setAutoAdjust(e.target.checked)} disabled={!!running} />
        Ajustar la longitud y las pausas de los subtítulos automáticamente
      </label>
      {running ? (
        <div>
          <div className="row small">
            <progress max={1} value={running.progress} />
            <span>{Math.round(running.progress * 100)} %</span>
            <button className="link" onClick={() => void cancelJob(running.id)}>
              Cancelar
            </button>
          </div>
          <p className="muted small">{running.message && !['Completado', 'Falló', 'Cancelado'].includes(running.message) ? running.message : 'Transcribiendo…'}</p>
        </div>
      ) : (
        <button className="primary" onClick={() => void start()} disabled={!active || !mediaId || starting}>
          Transcribir
        </button>
      )}
      {last?.status === 'failed' && !running && <div className="banner error small">{last.error?.user_message}</div>}
      {result && !running && (
        <div className="banner small" role="status">
          {result.applied ? (
            <>
              <strong>Listo:</strong> {result.words} palabras en {result.segments} subtítulos ({languageLabel(result.language)}
              {result.cached ? ', reutilizada de la caché' : ''}).{' '}
              {result.uncertain ? `${result.uncertain} palabras dudosas para revisar. ` : 'Sin palabras dudosas. '}
              {result.stats?.realtime_factor ? `Velocidad: ${result.stats.realtime_factor}× el tiempo real en ${result.engine?.device === 'cuda' ? 'la GPU' : 'la CPU'}.` : ''}
              {result.engine?.fallback ? ` ${result.engine.fallback}` : ''}
            </>
          ) : (
            result.reason
          )}
        </div>
      )}
    </div>
  )
}
