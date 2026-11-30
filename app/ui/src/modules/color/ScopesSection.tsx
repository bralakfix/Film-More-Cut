import { useEffect, useRef, useState } from 'react'
import { post } from '../../api/client'
import { type ScopesData, clippingNote, gridPixels, histogramPath } from './scopesDraw'

function Grid({ data, flip, label, children }: { data: number[][]; flip: boolean; label: string; children?: React.ReactNode }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const c = ref.current
    if (!c || !data.length) return
    c.width = data[0].length
    c.height = data.length
    c.getContext('2d')?.putImageData(new ImageData(gridPixels(data, flip), c.width, c.height), 0, 0)
  }, [data, flip])
  return (
    <figure className="scope">
      <div className="scope-box">
        <canvas ref={ref} aria-label={label} />
        {children}
      </div>
      <figcaption className="muted small">{label}</figcaption>
    </figure>
  )
}

/** Monitores del fotograma del cabezal tal como se exporta: histograma RGB, forma de onda de luminancia y vectorscopio.
 * Se miden al pulsar y otra vez cada vez que se confirma un cambio de color (`version`), si ya se abrieron. */
export function ScopesSection({ time, version }: { time: number; version: string }) {
  const [data, setData] = useState<ScopesData | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const timeRef = useRef(time)
  timeRef.current = time

  const measure = async () => {
    setBusy(true)
    setError(null)
    try {
      setData(await post<ScopesData>('/api/color/scopes', { time: timeRef.current }))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (data) void measure()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version])

  const note = data && clippingNote(data)
  return (
    <div className="scopes">
      <div className="row small">
        <button onClick={() => void measure()} disabled={busy}>
          {busy ? 'Midiendo…' : data ? 'Volver a medir' : 'Medir el fotograma del cabezal'}
        </button>
        <span className="muted">Miden la imagen tal como se exporta (color, efectos y gráficos).</span>
      </div>
      {error && <p className="warn-text small">{error}</p>}
      {data && (
        <>
          <figure className="scope">
            <div className="scope-box">
              <svg viewBox="0 0 256 100" preserveAspectRatio="none" role="img" aria-label="Histograma RGB">
                <path d={histogramPath(data.histogram.r, 256, 100)} className="hist-r" />
                <path d={histogramPath(data.histogram.g, 256, 100)} className="hist-g" />
                <path d={histogramPath(data.histogram.b, 256, 100)} className="hist-b" />
                <path d={histogramPath(data.histogram.y, 256, 100)} className="hist-y" />
              </svg>
            </div>
            <figcaption className="muted small">Histograma (rojo, verde, azul y luminancia)</figcaption>
          </figure>
          <Grid data={data.waveform.data} flip label="Forma de onda: luminancia por columna (abajo negro, arriba blanco)">
            <span className="scope-line" style={{ bottom: '0%' }} />
            <span className="scope-line" style={{ bottom: '100%' }} />
          </Grid>
          <Grid data={data.vectorscope.data} flip={false} label="Vectorscopio: tono y saturación (marcas de las barras al 75 %)">
            {Object.entries(data.targets).map(([name, [x, y]]) => (
              <span key={name} className="scope-target" style={{ left: `${x * 100}%`, top: `${y * 100}%` }}>
                {name}
              </span>
            ))}
          </Grid>
          {note && <p className="warn-text small">{note}</p>}
        </>
      )}
    </div>
  )
}
