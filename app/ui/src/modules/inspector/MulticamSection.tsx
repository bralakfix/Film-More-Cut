import { useEffect, useRef, useState } from 'react'
import { mediaUrl, post } from '../../api/client'
import type { Clip, MediaItem } from '../../api/types'
import { fileName } from '../../shared/media'
import { useProject } from '../../state/project'
import { useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { type MulticamAngle, angleSeconds, covers, multicamOf, pieceAt } from './multicam'

const DRIFT_PLAYING_S = 0.25
const DRIFT_PAUSED_S = 0.04

/** Una cámara en la cuadrícula: su vídeo (sin sonido) en el mismo instante que el cabezal. */
function AngleView({ angle, media, index, active, time, playing, disabled, onPick }: {
  angle: MulticamAngle; media: MediaItem | undefined; index: number; active: boolean; time: number; playing: boolean; disabled: boolean
  onPick: () => void
}) {
  const ref = useRef<HTMLVideoElement>(null)
  const inside = covers(angle, media, time)
  useEffect(() => {
    const v = ref.current
    if (!v || !inside) return
    const want = angleSeconds(angle, time)
    if (playing) {
      if (v.paused) void v.play().catch(() => undefined)
      if (Math.abs(v.currentTime - want) > DRIFT_PLAYING_S) v.currentTime = want
    } else {
      if (!v.paused) v.pause()
      if (Math.abs(v.currentTime - want) > DRIFT_PAUSED_S) v.currentTime = want
    }
  }, [angle, time, playing, inside])
  return (
    <button className={`mc-angle${active ? ' on' : ''}`} disabled={disabled || !inside} onClick={onPick}
      title={inside ? `Cambiar a esta cámara desde el cabezal (tecla ${index + 1})` : 'Esta cámara no grabó este momento'}>
      {media && <video ref={ref} src={mediaUrl(media.id, 'stream')} muted preload="auto" playsInline />}
      {!inside && <span className="mc-off">Sin imagen aquí</span>}
      <span className="mc-label">{index + 1} · {media ? fileName(media.path) : 'falta el medio'}</span>
    </button>
  )
}

/** Multicámara sin anidar: crearla (cámaras sincronizadas por el sonido) y cambiar de cámara en el cabezal, también
 * mientras se reproduce (teclas 1–9). Cada cambio corta el clip y es un paso deshacible. */
export function MulticamSection({ clip, locked }: { clip: Clip; locked: boolean }) {
  const ed = useEditor()
  const { edit, setError } = useProject()
  const { time, playing } = usePlayerSnapshot(ed.player)
  const [picked, setPicked] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [found, setFound] = useState<{ media_id: string; offset_s: number }[] | null>(null)
  const track = ed.tracks.find((t) => t.clips.some((c) => c.id === clip.id))
  const mc = multicamOf(clip)
  const piece = track ? pieceAt(track, time) : null
  const current = multicamOf(piece ?? undefined)

  const switchTo = (angle: number) => {
    if (!piece || !current || angle >= current.angles.length || angle === current.angle) return
    void edit({ op: 'clip.switch_angle', clip_id: piece.id, angle, time: Math.round(time) })
  }
  const switchRef = useRef(switchTo)
  switchRef.current = switchTo
  useEffect(() => {
    if (!mc) return
    const onKey = (e: KeyboardEvent) => {
      const el = e.target instanceof Element ? e.target : null // el destino puede ser la ventana, que no es un elemento
      if (e.ctrlKey || e.metaKey || e.altKey || el?.closest('input, textarea, select, [contenteditable="true"]')) return
      if (/^[1-9]$/.test(e.key)) {
        e.preventDefault()
        switchRef.current(Number(e.key) - 1)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [mc])

  if (!mc) {
    const others = ed.media.filter((m) => m.kind === 'video' && m.id !== clip.media_id)
    const create = async () => {
      setBusy(true)
      setError(null)
      try {
        const r = await post<{ angles: { media_id: string; offset_s: number }[] }>('/api/multicam', { clip_id: clip.id, media_ids: picked })
        setFound(r.angles)
        setPicked([])
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e))
      } finally {
        setBusy(false)
      }
    }
    return (
      <>
        <h3>Multicámara</h3>
        {others.length === 0 ? (
          <p className="muted small">Importa a la biblioteca los vídeos de las otras cámaras del mismo momento.</p>
        ) : (
          <>
            <p className="muted small">Este clip será la cámara 1. Elige las demás: se sincronizan por el sonido (todas deben haberlo grabado).</p>
            {others.map((m) => (
              <label key={m.id} className="check">
                <input type="checkbox" checked={picked.includes(m.id)} disabled={locked}
                  onChange={(e) => setPicked((p) => (e.target.checked ? [...p, m.id] : p.filter((x) => x !== m.id)))} />
                {fileName(m.path)}
              </label>
            ))}
            <button disabled={locked || busy || picked.length === 0 || picked.length > 8} onClick={() => void create()}>
              {busy ? 'Sincronizando por el sonido…' : picked.length ? `Crear multicámara (${picked.length + 1} cámaras)` : 'Crear multicámara'}
            </button>
          </>
        )}
      </>
    )
  }

  return (
    <>
      <h3>Multicámara</h3>
      {found && (
        <p className="muted small" role="status">
          Sincronizadas: {found.map((f) => `${fileName(ed.mediaById.get(f.media_id)?.path ?? '')} ${f.offset_s >= 0 ? '+' : '−'}${Math.abs(f.offset_s).toFixed(3).replace('.', ',')} s`).join(' · ')}.
          El sonido de la cámara 1 está en su propia pista.
        </p>
      )}
      <div className="mc-grid" role="group" aria-label="Cámaras">
        {(current ?? mc).angles.map((a, i) => (
          <AngleView key={a.media_id} angle={a} media={ed.mediaById.get(a.media_id)} index={i} active={current?.angle === i} time={time}
            playing={playing} disabled={locked || !piece} onPick={() => switchTo(i)} />
        ))}
      </div>
      <p className="muted small">
        Pulsa una cámara (o las teclas 1–{(current ?? mc).angles.length}) para cambiar a ella desde el cabezal; funciona también mientras reproduces. Cada
        cambio corta el clip: los trozos se recortan y se vuelven a cambiar como cualquier clip. Ctrl+Z deshace el último.
      </p>
    </>
  )
}
