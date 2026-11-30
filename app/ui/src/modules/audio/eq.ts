// Ecualizador paramétrico y panorámica (Fase 12). Las fórmulas son las de Web Audio (BiquadFilterNode y
// StereoPannerNode), las mismas que usa la reproducción del editor y que el servicio reproduce con FFmpeg al exportar.
// Lógica pura: se prueba sin React ni AudioContext.

export type EqType = 'peak' | 'lowshelf' | 'highshelf'

export interface EqBand {
  type: EqType
  freq: number
  gain: number
  q: number
}

export const EQ_TYPES: { value: EqType; label: string }[] = [
  { value: 'peak', label: 'Campana' },
  { value: 'lowshelf', label: 'Estante de graves' },
  { value: 'highshelf', label: 'Estante de agudos' },
]
export const EQ_MAX_BANDS = 6
export const EQ_FREQ: [number, number] = [20, 20000]
export const EQ_GAIN: [number, number] = [-18, 18]
export const EQ_Q: [number, number] = [0.1, 18]
const SR = 48000

/** Respuesta en dB de una banda a la frecuencia `f` (RBJ; los estantes, con pendiente 1 como en Web Audio). */
export function bandDb(band: EqBand, f: number, sr = SR): number {
  const a = 10 ** (band.gain / 40)
  const w0 = (2 * Math.PI * band.freq) / sr
  const cos = Math.cos(w0)
  const sin = Math.sin(w0)
  let b: number[]
  let d: number[]
  if (band.type === 'peak') {
    const alpha = sin / (2 * band.q)
    b = [1 + alpha * a, -2 * cos, 1 - alpha * a]
    d = [1 + alpha / a, -2 * cos, 1 - alpha / a]
  } else {
    const k = 2 * Math.sqrt(a) * ((sin / 2) * Math.SQRT2)
    const lo = band.type === 'lowshelf' ? 1 : -1
    b = [a * (a + 1 - lo * (a - 1) * cos + k), 2 * lo * a * (a - 1 - lo * (a + 1) * cos), a * (a + 1 - lo * (a - 1) * cos - k)]
    d = [a + 1 + lo * (a - 1) * cos + k, -2 * lo * (a - 1 + lo * (a + 1) * cos), a + 1 + lo * (a - 1) * cos - k]
  }
  // |H(e^{-jw})| con w = 2πf/sr
  const w = (2 * Math.PI * f) / sr
  const mag = (c: number[]) => {
    const re = c[0] + c[1] * Math.cos(w) + c[2] * Math.cos(2 * w)
    const im = -(c[1] * Math.sin(w) + c[2] * Math.sin(2 * w))
    return Math.hypot(re, im)
  }
  return 20 * Math.log10(mag(b) / mag(d))
}

export const responseDb = (bands: EqBand[], f: number): number => bands.reduce((sum, b) => sum + (b.gain ? bandDb(b, f) : 0), 0)

/** Posición horizontal (0–1) de una frecuencia en la escala logarítmica 20 Hz – 20 kHz, y al revés. */
export const freqToX = (f: number): number => Math.log10(f / EQ_FREQ[0]) / 3
export const xToFreq = (x: number): number => EQ_FREQ[0] * 10 ** (3 * x)

/** Trazo SVG de la curva total en un rectángulo `w` × `h` (± `range` dB, 0 dB en el centro). */
export function curvePath(bands: EqBand[], w: number, h: number, range = 18, points = 160): string {
  const out: string[] = []
  for (let i = 0; i <= points; i++) {
    const x = i / points
    const db = Math.max(-range, Math.min(range, responseDb(bands, xToFreq(x))))
    out.push(`${i === 0 ? 'M' : 'L'}${(x * w).toFixed(1)},${((0.5 - db / (2 * range)) * h).toFixed(1)}`)
  }
  return out.join(' ')
}

/** Banda nueva: una campana a +3 dB en la frecuencia más alejada (en octavas) de las que ya hay. */
export function newBand(bands: EqBand[]): EqBand {
  const candidates = [100, 250, 500, 1000, 2000, 4000, 8000, 12000]
  const distance = (f: number) => Math.min(Infinity, ...bands.map((b) => Math.abs(Math.log2(f / b.freq))))
  const freq = candidates.reduce((best, f) => (distance(f) > distance(best) ? f : best), candidates[3])
  return { type: 'peak', freq, gain: 3, q: 1 }
}

/** «Centro», «35 % izquierda»… */
export function panLabel(pan: number): string {
  if (!pan) return 'Centro'
  return `${Math.round(Math.abs(pan) * 100)} % ${pan < 0 ? 'izquierda' : 'derecha'}`
}
