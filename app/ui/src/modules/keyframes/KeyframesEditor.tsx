import { useMemo, useState } from 'react'
import { X } from 'lucide-react'
import type { Clip } from '../../api/types'
import { AUTOMATION_PARAMS, type AutomationParam, type Ease, type Keyframe } from '../../render/automation'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { frameLength } from '../timeline/math'
import { usePlayerSnapshot, useEditor } from '../editor/EditorContext'
import { BezierEditor } from './BezierEditor'
import { DEFAULT_CURVE } from './curve'
import { EASE_LABEL, curveSvgPath, effectiveValue, fromUi, playheadInClip, sortedPoints, toUi } from './helpers'

interface Props {
  clip: Clip
  hasAudio: boolean
  hasVisual: boolean
  /** Un gráfico solo admite opacidad y posición (no zoom: no tiene un cuadro de video que recortar). */
  sceneOnly?: boolean
  locked: boolean
}

/** Keyframes de un clip: elige el parámetro, añade puntos en el cabezal y edita tiempo, valor y suavizado. */
export function KeyframesEditor({ clip, hasAudio, hasVisual, sceneOnly, locked }: Props) {
  const { edit, setError } = useProject()
  const ed = useEditor()
  const time = usePlayerSnapshot(ed.player).time
  const available = useMemo<AutomationParam[]>(
    () => [
      ...(hasAudio ? (['volume_db'] as const) : []),
      ...(hasVisual ? (sceneOnly ? (['opacity', 'x', 'y', 'rotation'] as const) : (['opacity', 'x', 'y', 'rotation', 'zoom', 'focus_x', 'focus_y'] as const)) : []),
    ],
    [hasAudio, hasVisual, sceneOnly],
  )
  const [param, setParam] = useState<AutomationParam>(available[0] ?? 'volume_db')
  const current: AutomationParam = available.includes(param) ? param : available[0]
  if (!current) return null
  const meta = AUTOMATION_PARAMS[current]
  const points = sortedPoints(clip, current)
  const frame = frameLength(ed.rate)

  const save = (next: Keyframe[]) =>
    void edit({ op: 'clip.automation.set', clip_id: clip.id, param: current, points: next.map((p) => ({ t: p.t, v: p.v, ease: p.ease ?? 'linear', ...(p.ease === 'custom' ? { curve: p.curve ?? DEFAULT_CURVE } : {}) })) })

  const add = () => {
    const t = playheadInClip(clip, time, frame)
    const v = effectiveValue(clip, current, time)
    if (points.some((p) => p.t === t)) {
      setError('Ya hay un keyframe en ese fotograma: muévete a otro instante o edítalo en la lista.')
      return
    }
    save([...points, { t, v, ease: 'linear' }])
  }

  const setPoint = (index: number, patch: Partial<Keyframe>) => {
    const next = points.map((p, i) => (i === index ? { ...p, ...patch } : p)).sort((a, b) => a.t - b.t)
    if (new Set(next.map((p) => p.t)).size !== next.length) {
      setError('Dos keyframes no pueden estar en el mismo instante.')
      return
    }
    save(next)
  }

  return (
    <div className="keyframes">
      <h3>Keyframes</h3>
      <div className="row small">
        <select value={current} onChange={(e) => setParam(e.target.value as AutomationParam)} aria-label="Parámetro con keyframes">
          {available.map((p) => (
            <option key={p} value={p}>
              {AUTOMATION_PARAMS[p].label}
              {sortedPoints(clip, p).length ? ` (${sortedPoints(clip, p).length})` : ''}
            </option>
          ))}
        </select>
        <button onClick={add} disabled={locked} title="Añade un keyframe con el valor actual en la posición del cabezal">
          ◆ Añadir en el cabezal
        </button>
      </div>
      {points.length === 0 ? (
        <p className="muted small">
          Sin keyframes: {meta.label.toLowerCase()} es fijo en todo el clip. Mueve el cabezal, añade un keyframe y cambia su valor para animarlo.
        </p>
      ) : (
        <>
          {points.length >= 2 && (() => {
            const curve = curveSvgPath(points, clip.duration)
            return (
              <svg
                className="kf-curve-preview"
                data-testid="keyframe-curve-preview"
                viewBox="0 0 220 44"
                width="100%"
                height="44"
                aria-label={`Curva de ${meta.label.toLowerCase()}`}
              >
                <path d={curve.d} fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.85" />
                {curve.dots.map((dot, idx) => (
                  <circle key={idx} cx={dot.x} cy={dot.y} r="3" fill="currentColor" />
                ))}
              </svg>
            )
          })()}
          <ol className="kf-list">
          {points.map((p, i) => (
            <li key={p.t}>
              <button className="link" title="Ir a este keyframe" onClick={() => ed.actions.seek(clip.timeline_start + p.t)}>
                ◆
              </button>
              <input
                aria-label="Instante (s)"
                className="kf-num"
                defaultValue={(p.t / F).toFixed(2)}
                disabled={locked}
                onBlur={(e) => {
                  const t = Math.round((Number(e.target.value.replace(',', '.')) * F) / frame) * frame
                  if (Number.isFinite(t) && t >= 0 && t <= clip.duration && t !== p.t) setPoint(i, { t })
                  else e.target.value = (p.t / F).toFixed(2)
                }}
                onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
              />
              <span className="muted small">s</span>
              <input
                aria-label={`${meta.label} (${meta.unit})`}
                className="kf-num"
                defaultValue={String(toUi(current, p.v))}
                disabled={locked}
                onBlur={(e) => {
                  const ui = Number(e.target.value.replace(',', '.'))
                  const v = fromUi(current, Math.min(meta.max, Math.max(meta.min, ui)))
                  if (Number.isFinite(v) && v !== p.v) setPoint(i, { v })
                  else e.target.value = String(toUi(current, p.v))
                }}
                onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
              />
              <span className="muted small">{meta.unit}</span>
              <select
                aria-label="Suavizado"
                value={p.ease ?? 'linear'}
                disabled={locked || i === points.length - 1}
                title={i === points.length - 1 ? 'El último punto no tiene tramo siguiente' : 'Cómo se llega al siguiente punto'}
                onChange={(e) => {
                  const ease = e.target.value as Ease
                  setPoint(i, ease === 'custom' ? { ease, curve: p.curve ?? DEFAULT_CURVE } : { ease, curve: undefined })
                }}
              >
                {(Object.keys(EASE_LABEL) as Ease[]).map((k) => (
                  <option key={k} value={k}>
                    {EASE_LABEL[k]}
                  </option>
                ))}
              </select>
              <button className="link" aria-label="Quitar keyframe" disabled={locked} onClick={() => save(points.filter((_, j) => j !== i))}>
                <X size={14} aria-hidden />
              </button>
              {p.ease === 'custom' && i < points.length - 1 && (
                <BezierEditor curve={p.curve ?? DEFAULT_CURVE} disabled={locked} onChange={(curve) => setPoint(i, { curve })} />
              )}
            </li>
          ))}
          </ol>
        </>
      )}
      {points.length > 0 && (
        <button className="link small" disabled={locked} onClick={() => save([])}>
          Quitar todos los keyframes de {meta.label.toLowerCase()}
        </button>
      )}
      {current === 'volume_db' && (
        <p className="muted small">Los keyframes de volumen se suman (en dB) al volumen fijo del clip. «Bajar la música bajo la voz» los crea automáticamente.</p>
      )}
    </div>
  )
}
