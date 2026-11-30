import { useState } from 'react'
import { Undo2, X } from 'lucide-react'
import { post } from '../../api/client'
import type { Clip, Job, MediaItem } from '../../api/types'
import { useProject } from '../../state/project'
import { NumberField } from './Fields'

interface StabilizeParams {
  file: string
  from: number
  to: number
  smoothing: number
}

interface ScenesResult {
  clip_id: string
  media_id: string
  cuts: { media_time: number; time?: number; score: number }[]
  scenes: { start: number; end: number; name: string }[]
}

const ACTIVE = ['queued', 'running', 'cancelling']

/** Trabajo más reciente de ese tipo para este clip (la lista de trabajos va de más nuevo a más viejo). */
function latest(jobs: Job[], type: string, clipId: string): Job | undefined {
  return jobs.find((j) => j.type === type && (j.params as { clip_id?: string }).clip_id === clipId)
}

function Progress({ job }: { job: Job }) {
  return (
    <div className="row small">
      <progress max={1} value={job.progress} />
      <span>
        {Math.round(job.progress * 100)} % {job.message ?? ''}
      </span>
    </div>
  )
}

/** Herramientas del clip de vídeo (Fase 10): estabilizar, detectar escenas y reproducción inversa. */
export function ClipToolsSection({ clip, media, locked }: { clip: Clip; media: MediaItem; locked: boolean }) {
  const { jobs, edit, setError, refresh } = useProject()
  const [smoothing, setSmoothing] = useState(15)
  const [threshold, setThreshold] = useState(10)
  const [dismissed, setDismissed] = useState<string | null>(null)
  const stab = (clip.params ?? {}).stabilize as StabilizeParams | undefined
  const reversed = !!media.reversed_from
  const stabJob = latest(jobs, 'media.stabilize', clip.id)
  const sceneJob = latest(jobs, 'media.scenes', clip.id)
  const revJob = latest(jobs, 'media.reverse', clip.id)
  const scenes = sceneJob?.status === 'done' && sceneJob.id !== dismissed ? (sceneJob.result as unknown as ScenesResult) : null
  const splitTimes = (scenes?.cuts ?? []).map((c) => c.time).filter((t): t is number => typeof t === 'number')

  const run = async (path: string, body?: unknown) => {
    setError(null)
    try {
      await post(path, body)
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  const failed = (job: Job | undefined) => job?.status === 'failed' && <p className="warn-text small">{job.error?.user_message}</p>

  return (
    <div className="clip-tools">
      <h3>Estabilizar</h3>
      <p className="muted small">
        Analiza el temblor de la cámara y lo compensa al exportar (amplía un poco la imagen para que no se vean bordes). La vista previa muestra el
        clip sin estabilizar.
      </p>
      {stab ? (
        <>
          <div className="row small">
            <span className="chip ok">Estabilizado</span>
            <span className="spacer" />
            <button disabled={locked} onClick={() => void edit({ op: 'clip.stabilize', clip_id: clip.id, remove: true })}>
              Quitar
            </button>
          </div>
          <NumberField label="Suavizado" unit="fot." min={1} max={100} step={1} value={stab.smoothing} isDefault={stab.smoothing === 15}
            disabled={locked} onCommit={(v) => void edit({ op: 'clip.stabilize', clip_id: clip.id, smoothing: Math.round(v) })}
            onReset={() => void edit({ op: 'clip.stabilize', clip_id: clip.id, smoothing: 15 })} />
          <p className="muted small">Más suavizado deja la cámara más quieta (y amplía algo más); menos conserva los movimientos intencionados.</p>
        </>
      ) : stabJob && ACTIVE.includes(stabJob.status) ? (
        <Progress job={stabJob} />
      ) : (
        <>
          <label className="field-label">
            Suavizado: {smoothing} fotogramas
            <input type="range" min={1} max={60} step={1} value={smoothing} onChange={(e) => setSmoothing(Number(e.target.value))} />
          </label>
          <button className="primary" disabled={locked}onClick={() => void run(`/api/project/clips/${clip.id}/stabilize`, { smoothing })}>
            Estabilizar el clip
          </button>
          {failed(stabJob)}
        </>
      )}

      <h3>Escenas</h3>
      <p className="muted small">Busca los cambios de plano del vídeo para dividir el clip en sus escenas o guardarlas como secciones del medio.</p>
      {sceneJob && ACTIVE.includes(sceneJob.status) ? (
        <Progress job={sceneJob} />
      ) : (
        <div className="row wrap">
          <label className="field-label">
            Sensibilidad
            <select value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} aria-label="Sensibilidad de la detección de escenas">
              <option value={5}>Alta (también cambios suaves)</option>
              <option value={10}>Normal</option>
              <option value={20}>Baja (solo cortes claros)</option>
            </select>
          </label>
          <button disabled={locked} onClick={() => void run(`/api/project/clips/${clip.id}/scenes`, { threshold })}>
            Detectar escenas
          </button>
        </div>
      )}
      {failed(sceneJob)}
      {scenes && (
        <div className="track-card" data-testid="scenes">
          <div className="row small">
            <strong>{scenes.cuts.length === 0 ? 'No se encontró ningún cambio de escena' : `${scenes.scenes.length} escenas (${scenes.cuts.length} cortes)`}</strong>
            <span className="spacer" />
            <button className="icon" aria-label="Cerrar el resultado" onClick={() => setDismissed(sceneJob!.id)}>
              <X size={14} aria-hidden />
            </button>
          </div>
          {scenes.cuts.length > 0 && (
            <div className="row wrap">
              <button disabled={locked || splitTimes.length === 0}
                title={splitTimes.length === 0 ? 'El clip ya no cubre esos cortes' : 'Divide el clip (y su audio vinculado) en cada corte'}
                onClick={() => void edit({ op: 'clip.split_at', clip_id: clip.id, times: splitTimes }).then((r) => r && setDismissed(sceneJob!.id))}>
                Dividir en {splitTimes.length + 1} clips
              </button>
              <button onClick={() =>
                void edit({ op: 'media.section.add_many', media_id: scenes.media_id, origin: 'scene', sections: scenes.scenes }).then((r) => r && setDismissed(sceneJob!.id))}>
                Guardar como secciones
              </button>
            </div>
          )}
        </div>
      )}

      <h3>Reproducción inversa</h3>
      {revJob && ACTIVE.includes(revJob.status) ? (
        <Progress job={revJob} />
      ) : (
        <>
          <p className="muted small">
            {reversed
              ? 'Este clip se reproduce al revés (imagen y sonido). El vídeo original no se toca.'
              : 'Genera una copia del tramo del clip al revés (imagen y sonido) y el clip pasa a usarla. El original no se toca.'}
          </p>
          <button disabled={locked || (!reversed && (!!clip.link || !!clip.ramp || !!stab))}
            title={!reversed && clip.link ? 'Desvincula el audio primero' : !reversed && stab ? 'Quita la estabilización primero' : ''}
            className="btn-icon" onClick={() => void run(`/api/project/clips/${clip.id}/reverse`)}>
            <Undo2 size={15} aria-hidden />
            {reversed ? 'Volver a la reproducción normal' : 'Reproducir al revés'}
          </button>
          {failed(revJob)}
        </>
      )}
    </div>
  )
}
