// Base temporal en flicks (ADR-05). Espejo de vedit_core/timebase.py; ambas
// implementaciones se prueban contra tests/fixtures/timebase_cases.json.
// Los cálculos intermedios usan BigInt para no perder precisión con valores grandes.

export const FLICKS_PER_SECOND = 705_600_000

export interface Rate {
  num: number
  den: number
}

const F = BigInt(FLICKS_PER_SECOND)

export function parseRate(text: string | number): Rate {
  if (typeof text === 'number') text = String(text)
  const [n, d = '1'] = text.trim().split('/')
  const rate = { num: Number(n), den: Number(d) }
  if (!Number.isInteger(rate.num) || !Number.isInteger(rate.den) || rate.num <= 0 || rate.den <= 0) {
    throw new Error(`Frecuencia no válida: ${text}`)
  }
  return rate
}

function divRound(a: bigint, b: bigint): bigint {
  // Redondeo al entero más cercano (a, b >= 0), mitades hacia arriba.
  return (2n * a + b) / (2n * b)
}

export function isExactRate(rate: Rate): boolean {
  return (F * BigInt(rate.den)) % BigInt(rate.num) === 0n
}

// BigInt solo admite enteros: los tiempos que llegan de relojes (performance.now, currentTime) pueden traer
// decimales, así que se redondean aquí en lugar de lanzar una excepción en medio de un render.
export function framesToFlicks(frames: number, rate: Rate): number {
  return Number(divRound(BigInt(Math.round(frames)) * F * BigInt(rate.den), BigInt(rate.num)))
}

export function flicksToFrames(flicks: number, rate: Rate): number {
  return Number((BigInt(Math.floor(flicks)) * BigInt(rate.num)) / (F * BigInt(rate.den)))
}

export function samplesToFlicks(samples: number, sampleRate: number): number {
  return Number(divRound(BigInt(Math.round(samples)) * F, BigInt(sampleRate)))
}

export function flicksToSeconds(flicks: number): number {
  return flicks / FLICKS_PER_SECOND
}

export function secondsToFlicks(seconds: number): number {
  return Math.round(seconds * FLICKS_PER_SECOND)
}

export function formatTimecode(flicks: number, rate: Rate): string {
  if (flicks < 0) throw new Error('El código de tiempo no admite valores negativos')
  const nominal = Math.round(rate.num / rate.den)
  const frame = flicksToFrames(flicks, rate)
  const ff = frame % nominal
  const total = Math.floor(frame / nominal)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(Math.floor(total / 3600))}:${pad(Math.floor(total / 60) % 60)}:${pad(total % 60)}:${pad(ff)}`
}
