// Ruedas de color y HSL (Fase 12): conversión entre el punto de la rueda (ángulo y distancia) más el brillo y los valores
// [rojo, verde, azul] que guarda el proyecto. Lógica pura: se prueba sin el panel. La matemática del color está en el motor
// (vedit_engine/color/model.py); aquí solo se traduce lo que mueve el usuario.

export type Triple = [number, number, number]
export type WheelKey = 'lift' | 'gamma' | 'gain'

export const WHEELS: { key: WheelKey; label: string; hint: string }[] = [
  { key: 'lift', label: 'Sombras', hint: 'desplaza los tonos oscuros' },
  { key: 'gamma', label: 'Medios', hint: 'curva los tonos medios' },
  { key: 'gain', label: 'Luces', hint: 'multiplica los tonos claros' },
]

// Rojo a 0°, verde a 120° y azul a 240° (sentido antihorario, como el tono): mover el punto hacia un color lo añade.
const PHASE = [0, (2 * Math.PI) / 3, (4 * Math.PI) / 3]
const clamp = (v: number, lo = -1, hi = 1) => Math.min(hi, Math.max(lo, v))
const round = (v: number) => Math.round(v * 1000) / 1000

/** [r, g, b] de un punto de la rueda (ángulo en radianes, distancia 0–1) más el brillo (−1…1). */
export function wheelToRgb(angle: number, radius: number, master: number): Triple {
  const r = clamp(radius, 0, 1)
  return PHASE.map((p) => round(clamp(master + r * Math.cos(angle - p)))) as Triple
}

/** El punto de la rueda y el brillo que dan [r, g, b] (inverso de `wheelToRgb` mientras no se recorte a ±1). */
export function rgbToWheel(rgb: Triple): { angle: number; radius: number; master: number } {
  const master = (rgb[0] + rgb[1] + rgb[2]) / 3
  const c = rgb.map((v) => v - master)
  const x = c.reduce((s, v, i) => s + v * Math.cos(PHASE[i]), 0)
  const y = c.reduce((s, v, i) => s + v * Math.sin(PHASE[i]), 0)
  return { angle: Math.atan2(y, x), radius: Math.min(1, ((2 / 3) * Math.hypot(x, y))), master }
}

/** Fondo de la rueda: el tono de cada ángulo de la pantalla (0° arriba, sentido horario) es el del ángulo matemático. */
export function wheelGradient(): string {
  const stops = Array.from({ length: 13 }, (_, i) => `hsl(${90 - i * 30}deg 75% 50%) ${i * 30}deg`)
  return `conic-gradient(from 0deg, ${stops.join(', ')})`
}

export const HSL_BANDS: { key: string; label: string; hue: number }[] = [
  { key: 'red', label: 'Rojo', hue: 0 },
  { key: 'orange', label: 'Naranja', hue: 30 },
  { key: 'yellow', label: 'Amarillo', hue: 60 },
  { key: 'green', label: 'Verde', hue: 120 },
  { key: 'cyan', label: 'Cian', hue: 180 },
  { key: 'blue', label: 'Azul', hue: 240 },
  { key: 'purple', label: 'Morado', hue: 270 },
  { key: 'magenta', label: 'Magenta', hue: 300 },
]

export const HSL_SLIDERS: { index: 0 | 1 | 2; label: string; min: number; max: number }[] = [
  { index: 0, label: 'Matiz', min: -30, max: 30 },
  { index: 1, label: 'Saturación', min: -100, max: 100 },
  { index: 2, label: 'Luminosidad', min: -100, max: 100 },
]

const nonZero = (t: unknown): t is Triple => Array.isArray(t) && t.length === 3 && t.some((v) => typeof v === 'number' && v !== 0)

/** Las ruedas y franjas HSL que cambian algo (lo que se guarda en el proyecto); undefined si ninguna. */
export function cleanWheels(wheels: unknown): Partial<Record<WheelKey, Triple>> | undefined {
  if (!wheels || typeof wheels !== 'object') return undefined
  const out = Object.fromEntries(Object.entries(wheels as Record<string, unknown>).filter(([k, v]) => WHEELS.some((w) => w.key === k) && nonZero(v)))
  return Object.keys(out).length ? (out as Partial<Record<WheelKey, Triple>>) : undefined
}

export function cleanHsl(hsl: unknown): Record<string, Triple> | undefined {
  if (!hsl || typeof hsl !== 'object') return undefined
  const out = Object.fromEntries(Object.entries(hsl as Record<string, unknown>).filter(([k, v]) => HSL_BANDS.some((b) => b.key === k) && nonZero(v)))
  return Object.keys(out).length ? (out as Record<string, Triple>) : undefined
}
