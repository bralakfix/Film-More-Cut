import { useCallback, useEffect, useMemo, useState } from 'react'
import { X } from 'lucide-react'
import { api, del, post } from '../../api/client'
import type { Clip, MediaItem } from '../../api/types'
import { useProject } from '../../state/project'
import { useEditor, usePlayerSnapshot, type PreviewClick } from '../editor/EditorContext'
import { pointInSource } from '../keyframes/helpers'

interface TrackInfo {
  id: string
  clip_id: string
  frames: number
  lost_at: number | null
  notes: string[]
  seconds: number
  created_at: string
}

/** Seguimiento de movimiento: marca un objeto en el cabezal, síguelo hasta el final del clip y haz que un gráfico (o el zoom) lo siga. */
export function TrackingSection({ clip, media, locked }: { clip: Clip; media: MediaItem; locked: boolean }) {
  const { jobs, setError, project } = useProject()
  const ed = useEditor()
  const playhead = usePlayerSnapshot(ed.player).time
  const [center, setCenter] = useState<{ x: number; y: number } | null>(null)
  const [size, setSize] = useState(15)
  const [algorithm, setAlgorithm] = useState('csrt')
  const [tracks, setTracks] = useState<TrackInfo[]>([])
  const [smooth, setSmooth] = useState(5)
  const [zoom, setZoom] = useState(1.6)
  const [target, setTarget] = useState('')
  const running = jobs.find((j) => j.type === 'vision.track' && ['queued', 'running', 'cancelling'].includes(j.status))
  const lastDone = jobs.find((j) => j.type === 'vision.track' && j.status === 'done')
  const version = project?.version

  const reload = useCallback(
    () => api<{ tracks: TrackInfo[] }>('/api/vision/tracks').then((r) => setTracks(r.tracks.filter((t) => t.clip_id === clip.id))).catch(() => setTracks([])),
    [clip.id],
  )
  useEffect(() => {
    void reload()
  }, [reload, lastDone?.id, version])

  const others = useMemo(
    () => ed.tracks.flatMap((t) => t.clips.filter((c) => c.id !== clip.id && (c.scene || c.media_id)).map((c) => ({ id: c.id, label: `${t.name} · ${c.name ?? ed.mediaById.get(c.media_id ?? '')?.path.split(/[\\/]/).pop() ?? 'clip'}` }))),
    [ed.tracks, ed.mediaById, clip.id],
  )
  useEffect(() => {
    if (!target && others.length > 0) setTarget(others[0].id)
  }, [others, target])

  const inside = playhead >= clip.timeline_start && playhead < clip.timeline_start + clip.duration
  const pick = (click: PreviewClick) => {
    ed.setEyedropper(null)
    const v = media.probe.video
    const rotated = v?.rotation === 90 || v?.rotation === 270
    const w = (rotated ? v?.height : v?.width) ?? 16
    const h = (rotated ? v?.width : v?.height) ?? 9
    const point = pointInSource(click.box, w / h, click.px, click.py)
    if (!point) setError('Ese punto cae en las barras negras: haz clic sobre la imagen.')
    else setCenter(point)
  }

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
    void reload()
  }

  const start = () =>
    guard(async () => {
      const half = size / 200
      const x = Math.min(1 - 2 * half, Math.max(0, center!.x - half))
      const y = Math.min(1 - 2 * half, Math.max(0, center!.y - half))
      await post('/api/vision/track', { clip_id: clip.id, box: { x, y, w: 2 * half, h: 2 * half }, time: playhead, algorithm })
    })

  return (
    <div className="tracking">
      <h3>Seguimiento de movimiento</h3>
      <p className="muted small">
        Marca un objeto en el cabezal y el programa lo sigue hasta el final del clip (en este equipo, sin modelos). Después puedes pegarle un gráfico o hacer que el zoom lo siga.
      </p>
      <div className="row wrap">
        <button className={ed.eyedropper ? 'on' : ''} disabled={locked || !inside} onClick={() => ed.setEyedropper(ed.eyedropper ? null : pick)}
          title={inside ? '' : 'Pon el cabezal dentro del clip'}>
          {ed.eyedropper ? 'Haz clic en el objeto…' : center ? 'Cambiar el objeto' : 'Elegir el objeto en la vista previa'}
        </button>
        {center && <span className="muted small">en {Math.round(center.x * 100)} %, {Math.round(center.y * 100)} %</span>}
      </div>
      <label className="field-label">
        Tamaño del objeto: {size} % del cuadro
        <input type="range" min={4} max={60} step={1} value={size} onChange={(e) => setSize(Number(e.target.value))} />
      </label>
      <label className="field-label">
        Seguidor
        <select value={algorithm} onChange={(e) => setAlgorithm(e.target.value)}>
          <option value="csrt">Preciso (CSRT)</option>
          <option value="kcf">Rápido (KCF)</option>
        </select>
      </label>
      {running ? (
        <div className="row small">
          <progress max={1} value={running.progress} />
          <span>{Math.round(running.progress * 100)} %</span>
        </div>
      ) : (
        <button className="primary" disabled={locked || !center || !inside} onClick={() => void start()}>
          Seguir desde el cabezal
        </button>
      )}
      {tracks.map((t) => (
        <div key={t.id} className="track-card" data-testid="track">
          <div className="row wrap small">
            <strong>{t.frames} fotogramas</strong>
            <span className="muted">{t.seconds} s</span>
            <span className="spacer" />
            <button className="icon" aria-label="Borrar seguimiento" onClick={() => void guard(() => del(`/api/vision/tracks/${t.id}`))}>
              <X size={14} aria-hidden />
            </button>
          </div>
          {t.notes.map((n) => (
            <p key={n} className="warn-text small">
              {n}
            </p>
          ))}
          <label className="field-label">
            Suavizado: {smooth} fotogramas
            <input type="range" min={1} max={15} step={2} value={smooth} onChange={(e) => setSmooth(Number(e.target.value))} />
          </label>
          <label className="field-label">
            Pegar este clip al objeto
            <select value={target} onChange={(e) => setTarget(e.target.value)}>
              {others.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
          <button disabled={locked || !target} onClick={() => void guard(() => post(`/api/vision/tracks/${t.id}/apply`, { mode: 'graphic', target_id: target, smooth }))}>
            Pegar al objeto
          </button>
          <label className="field-label">
            Zoom: {zoom.toFixed(1).replace('.', ',')}×
            <input type="range" min={1.1} max={4} step={0.1} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />
          </label>
          <button disabled={locked} onClick={() => void guard(() => post(`/api/vision/tracks/${t.id}/apply`, { mode: 'zoom', zoom, smooth }))}>
            Seguir con el zoom
          </button>
        </div>
      ))}
    </div>
  )
}
