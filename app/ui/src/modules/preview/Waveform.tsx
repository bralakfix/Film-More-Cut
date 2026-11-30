import { useEffect, useRef, useState } from 'react'
import { mediaUrl } from '../../api/client'
import { maxPeak } from '../../shared/peaks'
import type { WaveMark } from './highlights'

interface Props {
  mediaId: string
  duration: number // segundos
  current: number // segundos
  onSeek: (seconds: number) => void
  /** Tramos que se pintan detrás de los picos (tramos de análisis y momentos destacados). Opcional. */
  marks?: WaveMark[]
}

const MARK_VARS: Record<WaveMark['kind'], [string, string]> = {
  range: ['--wave-range', 'rgba(255, 196, 0, 0.12)'],
  moment: ['--wave-moment', 'rgba(79, 140, 255, 0.22)'],
  selected: ['--wave-selected', 'rgba(79, 140, 255, 0.5)'],
  note: ['--wave-note', 'rgba(255, 110, 199, 0.95)'],
}

/** Forma de onda del medio (picos precalculados en el backend) con cabezal y clic para buscar. */
export function Waveform({ mediaId, duration, current, onSeek, marks }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [peaks, setPeaks] = useState<number[] | null>(null)
  const cache = useRef<{ peaks: number[]; w: number; columns: Float32Array } | null>(null)

  useEffect(() => {
    let cancelled = false
    setPeaks(null)
    fetch(mediaUrl(mediaId, 'waveform'))
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => !cancelled && setPeaks(d?.peaks ?? null))
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [mediaId])

  useEffect(() => {
    const c = canvas.current
    if (!c || !peaks) return
    const dpr = window.devicePixelRatio || 1
    const w = c.clientWidth
    const h = c.clientHeight
    c.width = w * dpr
    c.height = h * dpr
    const ctx = c.getContext('2d')!
    ctx.scale(dpr, dpr)
    ctx.clearRect(0, 0, w, h)
    const styles = getComputedStyle(c)
    if (duration > 0 && marks?.length) {
      // Primero los tramos de análisis (fondo, a toda la altura) y encima los momentos (la mitad central).
      for (const kind of ['range', 'moment', 'selected'] as const) {
        const [name, fallback] = MARK_VARS[kind]
        ctx.fillStyle = styles.getPropertyValue(name).trim() || fallback
        for (const m of marks) {
          if (m.kind !== kind) continue
          const x0 = (m.start / duration) * w
          const x1 = Math.max(x0 + 1, (m.end / duration) * w)
          if (kind === 'range') ctx.fillRect(x0, 0, x1 - x0, h)
          else ctx.fillRect(x0, h * 0.15, x1 - x0, h * 0.7)
        }
      }
    }
    const notes = duration > 0 ? (marks ?? []).filter((m) => m.kind === 'note') : []
    ctx.fillStyle = styles.getPropertyValue('--wave').trim() || '#4f8cff'
    // Un medio largo (horas) tiene cientos de miles de picos: no se puede usar Math.max(...picos) (desbordaba la pila y
    // tumbaba el editor) y los máximos por columna se calculan una sola vez por ancho, no en cada fotograma.
    if (!cache.current || cache.current.peaks !== peaks || cache.current.w !== w) {
      const max = maxPeak(peaks, 0.01)
      const columns = new Float32Array(Math.max(0, Math.floor(w)))
      for (let x = 0; x < columns.length; x++) {
        const from = Math.floor((x / w) * peaks.length)
        const to = Math.max(from + 1, Math.floor(((x + 1) / w) * peaks.length))
        let p = 0
        for (let i = from; i < to && i < peaks.length; i++) if (peaks[i] > p) p = peaks[i]
        columns[x] = p / max
      }
      cache.current = { peaks, w, columns }
    }
    const columns = cache.current.columns
    for (let x = 0; x < columns.length; x++) {
      const bar = columns[x] * (h / 2 - 2)
      ctx.fillRect(x, h / 2 - bar, 1, bar * 2 || 1)
    }
    // Notas (etapa 4): líneas finas con un triángulo arriba, ENCIMA de los picos, de otro color que los destacados.
    if (notes.length) {
      const [name, fallback] = MARK_VARS.note
      ctx.fillStyle = styles.getPropertyValue(name).trim() || fallback
      for (const m of notes) {
        const x = Math.round((m.start / duration) * w)
        ctx.fillRect(x - 1, 0, 2, h)
        ctx.beginPath()
        ctx.moveTo(x - 4, 0)
        ctx.lineTo(x + 4, 0)
        ctx.lineTo(x, 6)
        ctx.closePath()
        ctx.fill()
      }
    }
    if (duration > 0) {
      ctx.fillStyle = styles.getPropertyValue('--playhead').trim() || '#fff'
      ctx.fillRect(Math.round((current / duration) * w), 0, 2, h)
    }
  }, [peaks, current, duration, marks])

  if (!peaks) return <div className="waveform placeholder muted small">Forma de onda en preparación…</div>
  return (
    <canvas
      ref={canvas}
      className="waveform"
      aria-label="Forma de onda; haz clic para ir a ese punto"
      onClick={(e) => {
        const rect = e.currentTarget.getBoundingClientRect()
        onSeek(((e.clientX - rect.left) / rect.width) * duration)
      }}
    />
  )
}
