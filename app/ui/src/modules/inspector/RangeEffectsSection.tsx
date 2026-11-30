// «Efectos por tramo» en el inspector del clip (etapa 12 del plan A–H).

import { useState } from 'react'
import { useProject } from '../../state/project'
import { FLICKS_PER_SECOND as F, formatTimecode } from '../../shared/timebase'
import { useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { COLOR_PRESETS, defaultRange, KIND_LABELS, listEffects, valueLabel, type RangeKind } from './rangeEffects'

interface Props {
  clip: { id: string; timeline_start: number; duration: number }
  visual: boolean
  audio: boolean
  locked: boolean
}

export function RangeEffectsSection({ clip, visual, audio, locked }: Props) {
  const { edit } = useProject()
  const ed = useEditor()
  const playhead = usePlayerSnapshot(ed.player).time
  const clipEnd = clip.timeline_start + clip.duration
  const [range, setRange] = useState<[number, number] | null>(null)
  const [start, end] = range ?? defaultRange(clip.timeline_start, clipEnd, playhead, F)
  const kinds = (['color', 'volume', 'speed'] as RangeKind[]).filter((k) => (k === 'color' ? visual : k === 'volume' ? audio : true))
  const [kind, setKind] = useState<RangeKind>(kinds[0] ?? 'speed')
  const [preset, setPreset] = useState(COLOR_PRESETS[0].key)
  const [volume, setVolume] = useState(-12)
  const [speed, setSpeed] = useState(200)
  const effects = listEffects(ed.tracks as never)

  const secs = (f: number) => Math.round((f / F) * 100) / 100
  const setSecs = (which: 0 | 1, s: number) => {
    const v = Math.round(Math.min(clipEnd, Math.max(clip.timeline_start, s * F)))
    setRange(which === 0 ? [v, Math.max(v, end)] : [start, Math.max(start, v)])
  }

  const apply = () => {
    const value = kind === 'color' ? COLOR_PRESETS.find((p) => p.key === preset)!.value : kind === 'volume' ? volume : speed / 100
    void edit({ op: 'clip.range_effect', clip_id: clip.id, start, end, kind, value }).then((r) => r && setRange(null))
  }

  return (
    <div className="range-effects" data-testid="range-effects">
      <h3>Efectos por tramo</h3>
      <p className="muted small">Solo entre dos instantes del clip: el clip se corta en los bordes del tramo y el resto no cambia.</p>
      <div className="row wrap">
        <label className="select-field">
          Desde (s)
          <input type="number" step={0.1} min={secs(clip.timeline_start)} max={secs(clipEnd)} value={secs(start)} disabled={locked}
            onChange={(e) => setSecs(0, Number(e.target.value))} />
        </label>
        <label className="select-field">
          Hasta (s)
          <input type="number" step={0.1} min={secs(clip.timeline_start)} max={secs(clipEnd)} value={secs(end)} disabled={locked}
            onChange={(e) => setSecs(1, Number(e.target.value))} />
        </label>
        <button className="link" disabled={locked} onClick={() => setRange(defaultRange(clip.timeline_start, clipEnd, playhead, F))}
          title="Desde el cabezal, 2 s">
          Desde el cabezal
        </button>
      </div>
      <div className="row wrap">
        <select value={kind} onChange={(e) => setKind(e.target.value as RangeKind)} aria-label="Tipo de efecto por tramo" disabled={locked}>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {KIND_LABELS[k]}
            </option>
          ))}
        </select>
        {kind === 'color' && (
          <select value={preset} onChange={(e) => setPreset(e.target.value)} aria-label="Ajuste de color del tramo" disabled={locked}>
            {COLOR_PRESETS.map((p) => (
              <option key={p.key} value={p.key}>
                {p.label}
              </option>
            ))}
          </select>
        )}
        {kind === 'volume' && (
          <label className="select-field">
            dB
            <input type="number" min={-60} max={24} step={1} value={volume} disabled={locked} onChange={(e) => setVolume(Number(e.target.value))} />
          </label>
        )}
        {kind === 'speed' && (
          <label className="select-field">
            %
            <input type="number" min={25} max={400} step={5} value={speed} disabled={locked} onChange={(e) => setSpeed(Number(e.target.value))} />
          </label>
        )}
        <button className="primary" disabled={locked || end - start <= 0} onClick={apply}>
          Aplicar al tramo
        </button>
      </div>
      {kind === 'speed' && <p className="muted small">La velocidad desplaza los clips siguientes de la pista. No se puede en clips vinculados a su audio.</p>}
      {effects.length > 0 && (
        <ul className="range-list small">
          {effects.map((e) => (
            <li key={e.id}>
              <button className="link" onClick={() => ed.actions.seek(e.start)} title="Ir al tramo">
                {formatTimecode(e.start, ed.rate)}–{formatTimecode(e.end, ed.rate)}
              </button>
              <span>
                {KIND_LABELS[e.kind]}: {valueLabel(e)}
              </span>
              <button className="link" disabled={locked} onClick={() => void edit({ op: 'clip.range_effect_remove', effect_id: e.id })}>
                Quitar
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
