import { useEffect, useRef, useState } from 'react'
import { NumberField } from '../inspector/Fields'
import { EQ_FREQ, EQ_GAIN, EQ_MAX_BANDS, EQ_Q, EQ_TYPES, type EqBand, type EqType, curvePath, freqToX, newBand, xToFreq } from './eq'

const W = 320
const H = 120
const RANGE = 18
const GRID_FREQS = [100, 1000, 10000]
const y = (db: number) => (0.5 - db / (2 * RANGE)) * H

/** Ecualizador paramétrico: la curva total (la misma fórmula que se exporta y que suena al reproducir), con un punto por
 * banda que se arrastra (izquierda/derecha: frecuencia; arriba/abajo: ganancia), y los campos de cada banda. */
export function ParametricEq({ bands, disabled, onChange }: { bands: EqBand[]; disabled: boolean; onChange: (bands: EqBand[]) => void }) {
  const [draft, setDraft] = useState(bands)
  const drag = useRef<{ index: number; moved: boolean } | null>(null)
  const svg = useRef<SVGSVGElement>(null)
  const key = JSON.stringify(bands)
  useEffect(() => setDraft(bands), [key]) // eslint-disable-line react-hooks/exhaustive-deps

  const update = (i: number, patch: Partial<EqBand>) => onChange(draft.map((b, j) => (j === i ? { ...b, ...patch } : b)))
  const pointAt = (e: React.PointerEvent): { freq: number; gain: number } => {
    const r = svg.current!.getBoundingClientRect()
    const fx = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width))
    const fy = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))
    const gain = Math.round((0.5 - fy) * 2 * RANGE * 2) / 2
    return { freq: Math.round(xToFreq(fx)), gain: Math.min(EQ_GAIN[1], Math.max(EQ_GAIN[0], gain)) }
  }

  return (
    <div className="peq">
      <div className="scope-box peq-graph">
        <svg ref={svg} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="Curva del ecualizador paramétrico"
          onPointerMove={(e) => {
            if (!drag.current) return
            drag.current.moved = true
            const p = pointAt(e)
            setDraft((d) => d.map((b, j) => (j === drag.current!.index ? { ...b, ...p } : b)))
          }}
          onPointerUp={() => {
            if (drag.current?.moved) onChange(draft)
            drag.current = null
          }}
        >
          {GRID_FREQS.map((f) => (
            <line key={f} className="peq-grid" x1={freqToX(f) * W} x2={freqToX(f) * W} y1={0} y2={H} />
          ))}
          {[-12, 0, 12].map((db) => (
            <line key={db} className={db ? 'peq-grid' : 'peq-zero'} x1={0} x2={W} y1={y(db)} y2={y(db)} />
          ))}
          <path className="peq-curve" d={curvePath(draft, W, H, RANGE)} />
          {draft.map((b, i) => (
            <circle key={i} className="peq-point" cx={freqToX(b.freq) * W} cy={y(b.gain)} r={5} aria-label={`Banda ${i + 1}`}
              onPointerDown={(e) => {
                if (disabled) return
                ;(e.target as Element).setPointerCapture?.(e.pointerId)
                drag.current = { index: i, moved: false }
              }}
            />
          ))}
        </svg>
        <span className="peq-label" style={{ left: 2, top: 2 }}>+{RANGE} dB</span>
        <span className="peq-label" style={{ left: 2, bottom: 2 }}>−{RANGE} dB</span>
        {GRID_FREQS.map((f) => (
          <span key={f} className="peq-label" style={{ left: `${freqToX(f) * 100}%`, bottom: 2 }}>{f >= 1000 ? `${f / 1000} kHz` : `${f} Hz`}</span>
        ))}
      </div>
      {draft.map((b, i) => (
        <fieldset key={i} className="peq-band">
          <legend>
            Banda {i + 1}
            <button className="link small" disabled={disabled} onClick={() => onChange(draft.filter((_, j) => j !== i))}>Quitar</button>
          </legend>
          <label className="select-field">
            Tipo
            <select value={b.type} disabled={disabled} onChange={(e) => update(i, { type: e.target.value as EqType })}>
              {EQ_TYPES.map((t) => (
                <option key={t.value} value={t.value}>{t.label}</option>
              ))}
            </select>
          </label>
          <NumberField label="Frecuencia" unit="Hz" min={EQ_FREQ[0]} max={EQ_FREQ[1]} step={10} value={b.freq} disabled={disabled} isDefault
            onCommit={(v) => update(i, { freq: v })} />
          <NumberField label="Ganancia" unit="dB" min={EQ_GAIN[0]} max={EQ_GAIN[1]} step={0.5} value={b.gain} disabled={disabled} isDefault={b.gain === 0}
            onCommit={(v) => update(i, { gain: v })} onReset={() => update(i, { gain: 0 })} />
          {b.type === 'peak' && (
            <NumberField label="Anchura (Q)" unit="" min={EQ_Q[0]} max={EQ_Q[1]} step={0.1} value={b.q} disabled={disabled} isDefault={b.q === 1}
              onCommit={(v) => update(i, { q: v })} onReset={() => update(i, { q: 1 })} />
          )}
        </fieldset>
      ))}
      <div className="row small">
        <button disabled={disabled || draft.length >= EQ_MAX_BANDS} onClick={() => onChange([...draft, newBand(draft)])}>
          Añadir banda
        </button>
        {draft.length > 0 && (
          <button disabled={disabled} onClick={() => onChange([])}>
            Quitar todas
          </button>
        )}
      </div>
      <p className="muted small">
        Arrastra los puntos de la curva o escribe los valores. Q alto = campana estrecha. Se oye ya al reproducir, igual que al exportar.
      </p>
    </div>
  )
}
