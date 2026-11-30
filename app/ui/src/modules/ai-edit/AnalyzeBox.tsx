import { useEffect, useMemo, useState } from 'react'
import { post } from '../../api/client'
import type { AiStatus } from '../../api/types'
import { fileName } from '../../shared/media'
import { useDefaults } from '../../shared/useDefaults'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'

interface Props {
  status: AiStatus
}

/** Opciones y botón para analizar la voz de un medio: pausas, muletillas, repeticiones y falsos arranques. */
export function AnalyzeBox({ status }: Props) {
  const ed = useEditor()
  const { jobs, cancelJob, setError } = useProject()
  const candidates = useMemo(
    () => ed.media.filter((m) => m.kind === 'audio' || (m.kind === 'video' && m.probe.audio)),
    [ed.media],
  )
  const [mediaId, setMediaId] = useState('')
  const [preset, setPreset] = useState('balanced')
  const [flags, setFlags] = useState({ pauses: true, fillers: true, repetitions: true, false_starts: true })
  const [useLlm, setUseLlm] = useState(true)
  const [insights, setInsights] = useState(false)
  const [starting, setStarting] = useState(false)
  const habitual = useDefaults()['analysis.preset']

  useEffect(() => {
    if (typeof habitual === 'string') setPreset(habitual) // tu nivel habitual (memoria o perfil) es el punto de partida
  }, [habitual])

  useEffect(() => {
    if (!mediaId || !candidates.some((m) => m.id === mediaId)) {
      const clip = ed.tracks.flatMap((t) => t.clips).find((c) => candidates.some((m) => m.id === c.media_id))
      setMediaId(clip?.media_id ?? candidates[0]?.id ?? '')
    }
  }, [candidates, mediaId, ed.tracks])

  const running = jobs.find((j) => j.type === 'ai.analyze' && ['queued', 'running', 'cancelling'].includes(j.status))
  const failed = jobs.find((j) => j.type === 'ai.analyze' && j.status === 'failed')
  const current = status.presets.find((p) => p.id === preset)
  const llmReady = status.llm.ready
  const onTimeline = ed.tracks.some((t) => t.clips.some((c) => c.media_id === mediaId))

  const start = async () => {
    setStarting(true)
    setError(null)
    try {
      await post('/api/ai/analyze', { media_id: mediaId, options: { preset, ...flags, use_llm: useLlm && llmReady }, insights: insights && llmReady })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setStarting(false)
    }
  }

  if (candidates.length === 0) return <p className="muted small">Importa un video o un audio con voz para analizarlo.</p>

  return (
    <div className="analyze">
      {!status.can_analyze ? (
        <div className="banner small">
          Para analizar la voz hace falta un modelo de voz local (se descarga una sola vez, con tu confirmación).{' '}
          <button className="link" onClick={ed.openModels}>
            Abrir modelos de IA
          </button>
        </div>
      ) : (
        <p className="muted small">
          Todo se hace en este equipo, sin conexión. Voz: <strong>{status.asr_model}</strong> · Modelo de lenguaje:{' '}
          {llmReady ? <strong>{status.llm.model}</strong> : 'no instalado'} ·{' '}
          <button className="link" onClick={ed.openModels}>
            modelos
          </button>
        </p>
      )}
      <label className="select-field">
        Medio a analizar
        <select value={mediaId} onChange={(e) => setMediaId(e.target.value)} disabled={!!running}>
          {candidates.map((m) => (
            <option key={m.id} value={m.id}>
              {fileName(m.path)}
            </option>
          ))}
        </select>
      </label>
      {mediaId && !onTimeline && (
        <p className="muted small">Este medio no está en la línea de tiempo: puedes analizarlo, pero para aplicar el plan tendrás que añadirlo.</p>
      )}
      <label className="select-field">
        Nivel de ajuste
        <select value={preset} onChange={(e) => setPreset(e.target.value)} disabled={!!running}>
          {status.presets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </label>
      {current && (
        <p className="muted small">
          Acorta pausas de más de {current.min_pause_s.toString().replace('.', ',')} s dejando {current.keep_pause_s.toString().replace('.', ',')} s; revisión
          manual por debajo de {Math.round(current.review_below * 100)} % de confianza.
        </p>
      )}
      <fieldset className="checks" disabled={!!running}>
        <legend>Qué buscar</legend>
        {(
          [
            ['pauses', 'Pausas largas'],
            ['fillers', 'Muletillas («eh», «este», «o sea»…)'],
            ['repetitions', 'Repeticiones'],
            ['false_starts', 'Falsos arranques'],
          ] as const
        ).map(([key, label]) => (
          <label key={key} className="check">
            <input type="checkbox" checked={flags[key]} onChange={(e) => setFlags({ ...flags, [key]: e.target.checked })} />
            {label}
          </label>
        ))}
        <label className="check" title={llmReady ? '' : 'Instala llama.cpp y un modelo de lenguaje desde «modelos».'}>
          <input type="checkbox" checked={useLlm && llmReady} disabled={!llmReady} onChange={(e) => setUseLlm(e.target.checked)} />
          Segunda opinión del modelo de lenguaje en los casos dudosos
        </label>
        <label className="check">
          <input type="checkbox" checked={insights && llmReady} disabled={!llmReady} onChange={(e) => setInsights(e.target.checked)} />
          Resumen y títulos sugeridos
        </label>
      </fieldset>
      {running ? (
        <div>
          <div className="row small">
            <progress max={1} value={running.progress} />
            <span>{Math.round(running.progress * 100)} %</span>
            <button className="link" onClick={() => void cancelJob(running.id)}>
              Cancelar
            </button>
          </div>
          <p className="muted small">{running.message && !['Completado', 'Falló', 'Cancelado'].includes(running.message) ? running.message : 'Analizando…'}</p>
        </div>
      ) : (
        <button className="primary" onClick={() => void start()} disabled={!status.can_analyze || !mediaId || starting}>
          Analizar la voz
        </button>
      )}
      {failed && !running && <div className="banner error small">{failed.error?.user_message}</div>}
    </div>
  )
}
