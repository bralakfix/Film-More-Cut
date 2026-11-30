import { useEffect, useMemo, useState } from 'react'
import { X } from 'lucide-react'
import type { Clip } from '../../api/types'
import { useProject } from '../../state/project'

interface Point {
  at: number // 0–1 del material del clip
  speed: number
}

const PRESETS: { id: string; label: string; points: Point[] }[] = [
  { id: 'speed-up', label: 'Acelerar (1× → 3×)', points: [{ at: 0, speed: 1 }, { at: 1, speed: 3 }] },
  { id: 'slow-down', label: 'Frenar (1× → 0,5×)', points: [{ at: 0, speed: 1 }, { at: 1, speed: 0.5 }] },
  { id: 'bullet', label: 'Cámara lenta en el medio', points: [{ at: 0, speed: 1 }, { at: 0.35, speed: 1 }, { at: 0.5, speed: 0.25 }, { at: 0.65, speed: 1 }, { at: 1, speed: 1 }] },
  { id: 'burst', label: 'Arranque lento, final rápido', points: [{ at: 0, speed: 0.5 }, { at: 0.7, speed: 1 }, { at: 1, speed: 3 }] },
]
const MIN = 0.25
const MAX = 4

const speedAt = (points: Point[], u: number): number => {
  if (u <= points[0].at) return points[0].speed
  for (let i = 1; i < points.length; i++) {
    if (u <= points[i].at) {
      const f = (u - points[i - 1].at) / (points[i].at - points[i - 1].at)
      const s = f * f * (3 - 2 * f)
      return points[i - 1].speed + (points[i].speed - points[i - 1].speed) * s
    }
  }
  return points[points.length - 1].speed
}

/** Curva de velocidad sobre el material del clip (eje X) con la línea de 1× como referencia. */
function Curve({ points }: { points: Point[] }) {
  const w = 220
  const h = 70
  const y = (s: number) => h - ((Math.log2(s) - Math.log2(MIN)) / (Math.log2(MAX) - Math.log2(MIN))) * h
  const path = useMemo(
    () => Array.from({ length: 61 }, (_, i) => `${i === 0 ? 'M' : 'L'}${(i / 60) * w},${y(Math.min(MAX, Math.max(MIN, speedAt(points, i / 60)))).toFixed(1)}`).join(' '),
    [points],
  )
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="ramp-curve" role="img" aria-label="Curva de velocidad">
      <line x1={0} x2={w} y1={y(1)} y2={y(1)} stroke="currentColor" strokeOpacity={0.3} strokeDasharray="3 3" />
      <path d={path} fill="none" stroke="var(--accent)" strokeWidth={2} />
      {points.map((p) => (
        <circle key={`${p.at}-${p.speed}`} cx={p.at * w} cy={y(p.speed)} r={3.5} fill="var(--accent)" />
      ))}
    </svg>
  )
}

/** Rampa de velocidad de un clip de video: la velocidad cambia a lo largo del material (en escalones suaves). */
export function RampEditor({ clip, locked }: { clip: Clip; locked: boolean }) {
  const { edit } = useProject()
  const ramp = clip.ramp
  const initial = (ramp?.points as Point[] | undefined) ?? PRESETS[0].points
  const [points, setPoints] = useState<Point[]>(initial)
  const [ripple, setRipple] = useState(true)
  useEffect(() => setPoints(initial), [clip.id, ramp?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const valid = points.length >= 2 && points.every((p) => p.speed >= MIN && p.speed <= MAX && p.at >= 0 && p.at <= 1) && points.every((p, i) => i === 0 || p.at > points[i - 1].at)
  const update = (i: number, patch: Partial<Point>) => setPoints(points.map((p, j) => (j === i ? { ...p, ...patch } : p)))

  return (
    <div className="ramp-editor">
      <h3>Rampa de velocidad</h3>
      {ramp && (
        <p className="muted small">
          Este clip es un tramo de una rampa de {ramp.of} escalones: la velocidad cambia suavemente a lo largo del material (el audio conserva su tono).
        </p>
      )}
      <select
        aria-label="Plantilla de rampa"
        value=""
        disabled={locked}
        onChange={(e) => {
          const p = PRESETS.find((x) => x.id === e.target.value)
          if (p) setPoints(p.points)
        }}
      >
        <option value="">Empezar desde una plantilla…</option>
        {PRESETS.map((p) => (
          <option key={p.id} value={p.id}>
            {p.label}
          </option>
        ))}
      </select>
      <Curve points={valid ? points : PRESETS[0].points} />
      <table className="ramp-points small">
        <thead>
          <tr>
            <th>Posición en el clip (%)</th>
            <th>Velocidad (×)</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {points.map((p, i) => (
            <tr key={i}>
              <td>
                <input type="number" min={0} max={100} step={5} value={Math.round(p.at * 100)} disabled={locked} aria-label={`Posición ${i + 1}`}
                  onChange={(e) => update(i, { at: Number(e.target.value) / 100 })} onKeyDown={(e) => e.stopPropagation()} />
              </td>
              <td>
                <input type="number" min={MIN} max={MAX} step={0.05} value={p.speed} disabled={locked} aria-label={`Velocidad ${i + 1}`}
                  onChange={(e) => update(i, { speed: Number(e.target.value) })} onKeyDown={(e) => e.stopPropagation()} />
              </td>
              <td>
                <button className="icon" disabled={locked || points.length <= 2} aria-label="Quitar punto" onClick={() => setPoints(points.filter((_, j) => j !== i))}>
                  <X size={14} aria-hidden />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row wrap">
        <button
          disabled={locked || points.length >= 8}
          onClick={() => setPoints([...points, { at: Math.min(1, (points[points.length - 1]?.at ?? 0) + 0.1), speed: 1 }].sort((a, b) => a.at - b.at))}
        >
          + Punto
        </button>
        <label className="check small" title="Los clips siguientes de la pista se desplazan en vez de chocar">
          <input type="checkbox" checked={ripple} onChange={(e) => setRipple(e.target.checked)} />
          Mover los clips siguientes
        </label>
      </div>
      {!valid && <p className="warn-text small">Las posiciones deben ir en orden y las velocidades estar entre 0,25× y 4×.</p>}
      <div className="row wrap">
        <button className="primary" disabled={locked || !valid} onClick={() => void edit({ op: 'clip.speed_ramp', clip_id: clip.id, points, ripple })}>
          {ramp ? 'Rehacer la rampa' : 'Aplicar rampa'}
        </button>
        {ramp && (
          <button disabled={locked} onClick={() => void edit({ op: 'clip.speed_ramp_clear', clip_id: clip.id, ripple })}>
            Quitar rampa
          </button>
        )}
      </div>
    </div>
  )
}
