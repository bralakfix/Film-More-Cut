import { useState } from 'react'
import { X } from 'lucide-react'
import { post } from '../../api/client'
import { formatTimecode } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { MARKER_COLORS, useEditor, usePlayerSnapshot, type Marker, type MarkerColor } from '../editor/EditorContext'
import { snapFrame } from './math'

/** Editar un marcador (Mayús+M o doble clic en su bandera): nombre, color, comentario, moverlo al cabezal o quitarlo. */
export function MarkerDialog({ marker, onClose }: { marker: Marker; onClose: () => void }) {
  const { edit, refresh, setError } = useProject()
  const ed = useEditor()
  const playhead = snapFrame(usePlayerSnapshot(ed.player).time, ed.rate)
  const [name, setName] = useState(marker.name ?? '')
  const [comment, setComment] = useState(marker.comment ?? '')
  const [color, setColor] = useState<MarkerColor>(marker.color)

  const save = async (extra: Record<string, unknown> = {}) => {
    const changed = name !== (marker.name ?? '') || comment !== (marker.comment ?? '') || color !== marker.color || 'time' in extra
    if (changed) {
      const r = await edit({ op: 'marker.update', marker_id: marker.id, name, comment, color, ...extra })
      if (!r) return
    }
    onClose()
  }

  return (
    <div className="modal-backdrop" onKeyDown={(e) => e.key === 'Escape' && onClose()}>
      <form
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label="Marcador"
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        <div className="panel-head">
          <h2>Marcador en {formatTimecode(marker.time, ed.rate)}</h2>
          <button type="button" className="icon" onClick={onClose} aria-label="Cerrar">
            <X size={14} aria-hidden />
          </button>
        </div>
        <label className="select-field">
          Nombre
          <input autoFocus maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="Sin nombre" />
        </label>
        <div className="row wrap marker-colors" role="radiogroup" aria-label="Color">
          {MARKER_COLORS.map((c) => (
            <button key={c.id} type="button" role="radio" aria-checked={color === c.id} aria-label={c.label} title={c.label}
              className={`swatch ${color === c.id ? 'on' : ''}`} style={{ background: c.css }} onClick={() => setColor(c.id)} />
          ))}
        </div>
        <label className="select-field">
          Comentario
          <textarea maxLength={2000} rows={3} value={comment} onChange={(e) => setComment(e.target.value)} />
        </label>
        <p className="muted small">
          Los marcadores señalan un instante del montaje; no se mueven al recortar o desplazar clips. M añade uno en el cabezal y Mayús+↑/↓ salta al
          anterior o al siguiente. Cada marcador abre un capítulo al exportar (opción «Capítulos» del diálogo de exportar).
        </p>
        <p className="small">
          <button type="button" className="link" disabled={ed.markers.length < 1}
            title="Añade sobre todo el montaje un gráfico con la barra de progreso dividida en capítulos y el título del actual"
            onClick={() => void post('/api/project/chapters/bar').then(() => refresh()).catch((e) => setError(e instanceof Error ? e.message : String(e)))}>
            Añadir la barra de capítulos al vídeo
          </button>
        </p>
        <div className="row">
          <button type="button" className="danger" onClick={() => void edit({ op: 'marker.delete', marker_id: marker.id }).then((r) => r && onClose())}>
            Quitar
          </button>
          <button type="button" disabled={playhead === marker.time} onClick={() => void save({ time: playhead })}>
            Mover al cabezal
          </button>
          <span className="spacer" />
          <button type="button" onClick={onClose}>
            Cancelar
          </button>
          <button type="submit" className="primary">
            Guardar
          </button>
        </div>
      </form>
    </div>
  )
}
