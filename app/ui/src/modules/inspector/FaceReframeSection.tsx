import { useCallback, useEffect, useState } from 'react'
import { X } from 'lucide-react'
import { api, del, post } from '../../api/client'
import type { Clip } from '../../api/types'
import { useProject } from '../../state/project'

interface Person {
  index: number
  presence: number
  mean_size: number
  mean_x: number
}
interface FacesInfo {
  id: string
  clip_id: string
  frames: number
  seconds: number
  notes: string[]
  people: Person[]
}

/** Reencuadre y mosaico por caras (YuNet): busca las caras del clip; hace que la ventana de zoom siga a la elegida o
 * pixela las caras elegidas mientras se mueven (el mosaico solo se ve al exportar). */
export function FaceReframeSection({ clip, locked }: { clip: Clip; locked: boolean }) {
  const { jobs, setError, project, edit } = useProject()
  const [hidden, setHidden] = useState<number[]>([]) // personas que NO se pixelan (por defecto, todas sí)
  const mosaic = (clip.params as Record<string, unknown> | undefined)?.face_mosaic as { boxes: unknown[] } | undefined
  const [analyses, setAnalyses] = useState<FacesInfo[]>([])
  const [smooth, setSmooth] = useState(1)
  const [zoom, setZoom] = useState<number | null>(null)
  const [person, setPerson] = useState(0)
  const running = jobs.find((j) => j.type === 'vision.faces' && ['queued', 'running', 'cancelling'].includes(j.status))
  const lastDone = jobs.find((j) => j.type === 'vision.faces' && j.status === 'done')
  const version = project?.version

  const reload = useCallback(
    () => api<{ faces: FacesInfo[] }>('/api/vision/faces').then((r) => setAnalyses(r.faces.filter((f) => f.clip_id === clip.id))).catch(() => setAnalyses([])),
    [clip.id],
  )
  useEffect(() => {
    void reload()
  }, [reload, lastDone?.id, version])

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
    void reload()
  }

  return (
    <div className="tracking" data-testid="face-reframe">
      <h3>Caras: reencuadre y mosaico</h3>
      <p className="muted small">
        Busca las caras del clip con el modelo YuNet (en este equipo). Puedes hacer que el zoom siga a una persona (pasar un vídeo horizontal a vertical sin
        perder a quien habla) o pixelar las caras que no deban verse; el mosaico las sigue cuando se mueven.
      </p>
      {running ? (
        <div className="row small">
          <progress max={1} value={running.progress} />
          <span>{Math.round(running.progress * 100)} %</span>
        </div>
      ) : (
        <button className="primary" disabled={locked} onClick={() => void guard(() => post('/api/vision/faces', { clip_id: clip.id }))}>
          Buscar caras en el clip
        </button>
      )}
      {mosaic && (
        <p className="small">
          Mosaico de caras: {mosaic.boxes.length} tramo{mosaic.boxes.length === 1 ? '' : 's'}. Solo se ve al exportar (compruébalo con «Fotograma»).{' '}
          <button className="link" disabled={locked} onClick={() => void edit({ op: 'clip.update', clip_ids: [clip.id], params: { face_mosaic: null } })}>
            Quitar mosaico
          </button>
        </p>
      )}
      {analyses.map((a) => (
        <div key={a.id} className="track-card" data-testid="faces-analysis">
          <div className="row wrap small">
            <strong>{a.people.length === 0 ? 'Sin caras' : `${a.people.length} persona${a.people.length > 1 ? 's' : ''}`}</strong>
            <span className="muted">{a.seconds} s</span>
            <span className="spacer" />
            <button className="icon" aria-label="Borrar análisis de caras" onClick={() => void guard(() => del(`/api/vision/faces/${a.id}`))}>
              <X size={14} aria-hidden />
            </button>
          </div>
          {a.notes.map((n) => (
            <p key={n} className="warn-text small">
              {n}
            </p>
          ))}
          {a.people.length > 0 && (
            <>
              <label className="field-label">
                Persona a seguir
                <select value={person} onChange={(e) => setPerson(Number(e.target.value))}>
                  {a.people.map((p) => (
                    <option key={p.index} value={p.index}>
                      Persona {p.index + 1} · en pantalla el {Math.round(p.presence * 100)} % del clip · {p.mean_x < 0.4 ? 'a la izquierda' : p.mean_x > 0.6 ? 'a la derecha' : 'al centro'}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field-label">
                Suavizado de la cámara: {smooth.toFixed(1).replace('.', ',')} s
                <input type="range" min={0} max={3} step={0.2} value={smooth} onChange={(e) => setSmooth(Number(e.target.value))} />
              </label>
              <label className="field-label">
                Zoom: {zoom === null ? 'automático (llena el cuadro)' : `${zoom.toFixed(1).replace('.', ',')}×`}
                <input type="range" min={1.1} max={6} step={0.1} value={zoom ?? 1.5} onChange={(e) => setZoom(Number(e.target.value))} />
                {zoom !== null && (
                  <button className="link small" onClick={() => setZoom(null)}>
                    Volver al automático
                  </button>
                )}
              </label>
              <button disabled={locked} onClick={() => void guard(() => post(`/api/vision/faces/${a.id}/reframe`, { person, smooth_s: smooth, zoom }))}>
                Reencuadrar sobre esta persona
              </button>
              <h4 className="small">Pixelar caras</h4>
              <div className="row wrap small">
                {a.people.map((p) => (
                  <label key={p.index} className="check">
                    <input type="checkbox" checked={!hidden.includes(p.index)}
                      onChange={(e) => setHidden(e.target.checked ? hidden.filter((i) => i !== p.index) : [...hidden, p.index])} />
                    Persona {p.index + 1}
                  </label>
                ))}
              </div>
              <button disabled={locked || a.people.every((p) => hidden.includes(p.index))}
                onClick={() => void guard(() => post(`/api/vision/faces/${a.id}/mosaic`, { people: a.people.map((p) => p.index).filter((i) => !hidden.includes(i)) }))}>
                Pixelar las caras elegidas
              </button>
            </>
          )}
        </div>
      ))}
    </div>
  )
}
