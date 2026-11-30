import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'
import type { Clip } from '../../api/types'
import { maskAlpha, type MaskExtra, type MaskShapeName, type MaskSpec } from '../../render/mask'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { NumberField } from '../inspector/Fields'

const SHAPES: [MaskShapeName, string][] = [
  ['ellipse', 'Elipse'],
  ['rect', 'Rectángulo'],
  ['rounded', 'Rectángulo redondeado'],
  ['polygon', 'Polígono regular'],
  ['star', 'Estrella'],
  ['free', 'Polígono libre (puntos)'],
]
const OPS: [NonNullable<MaskExtra['op']>, string][] = [
  ['add', 'Sumar'],
  ['subtract', 'Restar'],
  ['intersect', 'Intersecar'],
]
const BASE = { shape: 'ellipse', x: 0.5, y: 0.5, w: 0.6, h: 0.6, feather: 0.05 } as const
const TRIANGLE: [number, number][] = [[0.5, 0.15], [0.85, 0.85], [0.15, 0.85]]
const pct = (v: number | undefined, fallback: number) => Math.round((v ?? fallback) * 100)

/** Miniatura de la máscara (lo que se ve en blanco es lo que queda del clip), calculada con la misma fórmula que la exportación. */
function Thumb({ mask, aspect }: { mask: MaskSpec; aspect: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const w = 160
    const h = Math.max(40, Math.round(w / aspect))
    canvas.width = w
    canvas.height = h
    const a = maskAlpha(mask, w, h)
    const img = new ImageData(w, h)
    for (let i = 0; i < a.length; i++) {
      const v = Math.round(a[i] * 255)
      img.data.set([v, v, v, 255], i * 4)
    }
    canvas.getContext('2d')?.putImageData(img, 0, 0)
  }, [mask, aspect])
  return <canvas ref={ref} className="mask-thumb" role="img" aria-label="Vista de la máscara" />
}

interface ShapeFieldsProps {
  m: MaskSpec | MaskExtra
  locked: boolean
  onChange: (next: Record<string, unknown>) => void
}

function ShapeFields({ m, locked, onChange }: ShapeFieldsProps) {
  const shape = m.shape ?? 'ellipse'
  const set = (patch: Record<string, unknown>) => onChange({ ...m, ...patch })
  const points = (m.points as [number, number][] | undefined) ?? TRIANGLE
  return (
    <>
      <label className="select-field">
        Forma
        <select
          value={shape}
          disabled={locked}
          onChange={(e) => set({ shape: e.target.value, ...(e.target.value === 'free' && !m.points ? { points: TRIANGLE } : {}) })}
        >
          {SHAPES.map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      {shape !== 'free' && (
        <>
          <NumberField label="Centro X" unit="%" min={0} max={100} step={1} value={pct(m.x, BASE.x)} disabled={locked} onCommit={(v) => set({ x: v / 100 })} />
          <NumberField label="Centro Y" unit="%" min={0} max={100} step={1} value={pct(m.y, BASE.y)} disabled={locked} onCommit={(v) => set({ y: v / 100 })} />
          <NumberField label="Ancho" unit="%" min={1} max={200} step={1} value={pct(m.w, BASE.w)} disabled={locked} onCommit={(v) => set({ w: v / 100 })} />
          <NumberField label="Alto" unit="%" min={1} max={200} step={1} value={pct(m.h, BASE.h)} disabled={locked} onCommit={(v) => set({ h: v / 100 })} />
        </>
      )}
      {shape === 'rounded' && (
        <NumberField label="Esquinas" unit="%" min={0} max={100} step={5} value={pct(m.radius, 0.3)} disabled={locked} onCommit={(v) => set({ radius: v / 100 })} />
      )}
      {(shape === 'polygon' || shape === 'star') && (
        <>
          <NumberField label={shape === 'star' ? 'Puntas' : 'Lados'} unit="" min={3} max={12} step={1} value={m.sides ?? 5} disabled={locked} onCommit={(v) => set({ sides: Math.round(v) })} />
          <NumberField label="Giro" unit="°" min={-360} max={360} step={5} value={m.rotation ?? 0} disabled={locked} onCommit={(v) => set({ rotation: v })} />
        </>
      )}
      {shape === 'star' && (
        <NumberField label="Profundidad" unit="%" min={10} max={95} step={5} value={pct(m.inner, 0.5)} disabled={locked} onCommit={(v) => set({ inner: v / 100 })} />
      )}
      {shape === 'free' && (
        <div className="mask-points">
          <table className="small">
            <thead>
              <tr>
                <th>X (%)</th>
                <th>Y (%)</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {points.map(([x, y], i) => (
                <tr key={i}>
                  {[x, y].map((val, axis) => (
                    <td key={axis}>
                      <input
                        type="number"
                        step={1}
                        value={Math.round(val * 100)}
                        disabled={locked}
                        aria-label={`Punto ${i + 1} ${axis ? 'Y' : 'X'}`}
                        onChange={(e) => set({ points: points.map((p, j) => (j === i ? (axis ? [p[0], Number(e.target.value) / 100] : [Number(e.target.value) / 100, p[1]]) : p)) })}
                        onKeyDown={(e) => e.stopPropagation()}
                      />
                    </td>
                  ))}
                  <td>
                    <button className="icon" disabled={locked || points.length <= 3} aria-label="Quitar punto" onClick={() => set({ points: points.filter((_, j) => j !== i) })}>
                      <X size={14} aria-hidden />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <button disabled={locked || points.length >= 64} onClick={() => set({ points: [...points, [0.5, 0.5]] })}>
            + Punto
          </button>
        </div>
      )}
      <NumberField label="Borde suave" unit="%" min={0} max={50} step={1} value={pct(m.feather, BASE.feather)} disabled={locked} onCommit={(v) => set({ feather: v / 100 })} />
    </>
  )
}

/** Máscara del clip: forma (6 tipos), borde suave, otras formas que se suman, restan o intersecan, e inversión. */
export function MaskSection({ clip, locked }: { clip: Clip; locked: boolean }) {
  const { edit, project } = useProject()
  const ed = useEditor()
  const mask = ((clip.params as Record<string, unknown> | undefined)?.mask as MaskSpec | undefined) ?? null
  const save = (next: MaskSpec | null) => void edit({ op: 'clip.update', clip_ids: [clip.id], params: { mask: next } })
  const settings = project?.document.settings as { width: number; height: number } | undefined
  const aspect = settings ? settings.width / settings.height : ed.rate ? 16 / 9 : 16 / 9
  const also = mask?.also ?? []
  const m: MaskSpec = { ...BASE, ...(mask ?? {}) }
  return (
    <>
      <h3>Máscara</h3>
      {!mask ? (
        <button disabled={locked} onClick={() => save({ ...BASE })}>
          Añadir máscara
        </button>
      ) : (
        <>
          <ShapeFields m={m} locked={locked} onChange={(next) => save({ ...(next as MaskSpec), also: mask.also, invert: mask.invert })} />
          <label className="check">
            <input type="checkbox" checked={m.invert ?? false} disabled={locked} onChange={(e) => save({ ...m, invert: e.target.checked })} />
            Invertir (ver lo de fuera)
          </label>
          {also.map((extra, i) => (
            <div key={i} className="mask-extra">
              <div className="row">
                <strong className="small">Forma extra {i + 1}</strong>
                <select
                  aria-label="Operación"
                  value={extra.op ?? 'add'}
                  disabled={locked}
                  onChange={(e) => save({ ...m, also: also.map((x, j) => (j === i ? { ...x, op: e.target.value as MaskExtra['op'] } : x)) })}
                >
                  {OPS.map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <span className="spacer" />
                <button className="icon" disabled={locked} aria-label="Quitar forma" onClick={() => save({ ...m, also: also.filter((_, j) => j !== i) })}>
                  <X size={14} aria-hidden />
                </button>
              </div>
              <ShapeFields m={extra} locked={locked} onChange={(next) => save({ ...m, also: also.map((x, j) => (j === i ? (next as MaskExtra) : x)) })} />
            </div>
          ))}
          <div className="row wrap">
            <button disabled={locked || also.length >= 4} onClick={() => save({ ...m, also: [...also, { shape: 'ellipse', x: 0.5, y: 0.5, w: 0.3, h: 0.3, feather: 0.05, op: 'subtract' }] })}>
              + Otra forma
            </button>
            <button disabled={locked} onClick={() => save(null)}>
              Quitar máscara
            </button>
          </div>
          <Thumb mask={m} aspect={aspect} />
          <p className="muted small">Lo de fuera de la forma se vuelve transparente y deja ver las capas de abajo. Lo blanco de la miniatura es lo que queda.</p>
        </>
      )}
    </>
  )
}
