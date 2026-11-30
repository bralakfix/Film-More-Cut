import { useEffect, useRef, useState } from 'react'
import type { Track } from '../../api/types'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { panLabel } from './eq'
import { METER_FLOOR_DB, dbText, meterFraction, meterStep, mixerTracks } from './mixerMath'

const METER_MS = 50

/** Deslizador que envía el valor al soltarlo (evento `change` nativo), no en cada paso del arrastre. */
function Slider({ value, min, max, step, label, vertical, disabled, onCommit }: {
  value: number; min: number; max: number; step: number; label: string; vertical?: boolean; disabled?: boolean; onCommit: (v: number) => void
}) {
  const ref = useRef<HTMLInputElement>(null)
  const [draft, setDraft] = useState(value)
  const commit = useRef(onCommit)
  commit.current = onCommit
  useEffect(() => setDraft(value), [value])
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const onChange = () => commit.current(Number(el.value))
    el.addEventListener('change', onChange)
    return () => el.removeEventListener('change', onChange)
  }, [])
  return (
    <input ref={ref} type="range" className={vertical ? 'mixer-fader' : 'mixer-pan'} min={min} max={max} step={step} value={draft} aria-label={label}
      disabled={disabled} onChange={(e) => setDraft(Number(e.target.value))} onDoubleClick={() => commit.current(0)} />
  )
}

function Meter({ db, label }: { db: number; label: string }) {
  return (
    <div className="mixer-meter" role="meter" aria-label={label} aria-valuemin={METER_FLOOR_DB} aria-valuemax={0} aria-valuenow={Math.round(db)}>
      <div className={`mixer-meter-fill${db >= -0.1 ? ' clip' : db > -6 ? ' hot' : ''}`} style={{ height: `${meterFraction(db) * 100}%` }} />
    </div>
  )
}

/** Mezclador: una tira por pista con sonido (medidor en vivo, volumen, panorámica, silencio y solo) y el medidor general.
 * Lo que se cambia aquí es de la pista y se aplica igual al reproducir y al exportar. */
export function Mixer() {
  const ed = useEditor()
  const { edit } = useProject()
  const tracks = mixerTracks(ed.tracks, ed.mediaById)
  const [levels, setLevels] = useState<{ tracks: Record<string, number>; master: number }>({ tracks: {}, master: METER_FLOOR_DB })
  const shown = useRef(levels)

  useEffect(() => {
    let last = performance.now()
    const id = window.setInterval(() => {
      const now = performance.now()
      const dt = (now - last) / 1000
      last = now
      const raw = ed.player?.audioLevels() ?? { tracks: {}, master: 0 }
      const prev = shown.current
      const next = { tracks: {} as Record<string, number>, master: meterStep(prev.master, raw.master, dt) }
      for (const t of tracks) next.tracks[t.id] = meterStep(prev.tracks[t.id] ?? METER_FLOOR_DB, raw.tracks[t.id] ?? 0, dt)
      const same = next.master === prev.master && tracks.every((t) => next.tracks[t.id] === prev.tracks[t.id])
      shown.current = next
      if (!same) setLevels(next)
    }, METER_MS)
    return () => window.clearInterval(id)
  }, [ed.player, tracks.map((t) => t.id).join()]) // eslint-disable-line react-hooks/exhaustive-deps

  const update = (t: Track, patch: Record<string, unknown>) => void edit({ op: 'track.update', track_id: t.id, ...patch })
  if (!tracks.length) return <p className="muted small">No hay pistas con sonido.</p>
  return (
    <div className="mixer" role="group" aria-label="Mezclador">
      {tracks.map((t) => (
        <div key={t.id} className={`mixer-strip${t.muted ? ' muted' : ''}`}>
          <span className="mixer-name" title={t.name}>{t.name ?? t.kind}</span>
          <div className="mixer-body">
            <Meter db={levels.tracks[t.id] ?? METER_FLOOR_DB} label={`Nivel de ${t.name}`} />
            <Slider vertical min={-60} max={12} step={0.5} value={t.volume_db ?? 0} label={`Volumen de ${t.name}`} disabled={t.locked}
              onCommit={(v) => update(t, { volume_db: v })} />
          </div>
          <span className="small">{dbText(t.volume_db ?? 0)}</span>
          <Slider min={-100} max={100} step={5} value={Math.round((t.pan ?? 0) * 100)} label={`Panorámica de ${t.name}`} disabled={t.locked}
            onCommit={(v) => update(t, { pan: v / 100 })} />
          <span className="muted small">{panLabel(t.pan ?? 0)}</span>
          <div className="row small">
            <button className={t.muted ? 'on' : ''} aria-pressed={!!t.muted} title="Silenciar la pista" onClick={() => update(t, { muted: !t.muted })}>M</button>
            <button className={t.solo ? 'on' : ''} aria-pressed={!!t.solo} title="Solo: oír solo esta pista (y las demás en solo)" onClick={() => update(t, { solo: !t.solo })}>S</button>
          </div>
        </div>
      ))}
      <div className="mixer-strip master">
        <span className="mixer-name">General</span>
        <div className="mixer-body">
          <Meter db={levels.master} label="Nivel de la salida general" />
        </div>
        <span className={`small${levels.master >= -0.1 ? ' bad-text' : ''}`}>{levels.master <= METER_FLOOR_DB ? '—' : dbText(levels.master)}</span>
      </div>
    </div>
  )
}
