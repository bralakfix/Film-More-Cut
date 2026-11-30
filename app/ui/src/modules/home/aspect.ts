// Relaciones de aspecto y tamaños de partida de un proyecto nuevo. La relación no se guarda aparte: es el ancho × alto
// de los ajustes del proyecto, igual que cuando se cambia en el inspector.

export interface Aspect {
  id: string
  hint: string
  ratio: [number, number]
  /** Tamaños propuestos, el primero por defecto. Siempre pares (lo exigen los códecs). */
  sizes: [number, number][]
}

export const ASPECTS: Aspect[] = [
  { id: '16:9', hint: 'Horizontal', ratio: [16, 9], sizes: [[1920, 1080], [1280, 720], [3840, 2160]] },
  { id: '9:16', hint: 'Vertical', ratio: [9, 16], sizes: [[1080, 1920], [720, 1280], [2160, 3840]] },
  { id: '1:1', hint: 'Cuadrado', ratio: [1, 1], sizes: [[1080, 1080], [720, 720], [2160, 2160]] },
  { id: '4:3', hint: 'Estándar', ratio: [4, 3], sizes: [[1440, 1080], [960, 720], [2880, 2160]] },
  { id: '4:5', hint: 'Vertical para publicaciones', ratio: [4, 5], sizes: [[1080, 1350], [864, 1080], [2160, 2700]] },
  { id: '21:9', hint: 'Panorámico', ratio: [21, 9], sizes: [[2560, 1080], [3440, 1440], [5120, 2160]] },
  { id: '3:4', hint: 'Vertical', ratio: [3, 4], sizes: [[1080, 1440], [720, 960], [2160, 2880]] },
]

export const QUICK_ASPECTS = ['16:9', '9:16']

export const FPS_CHOICES = [
  { label: '23,976', num: 24000, den: 1001 },
  { label: '24', num: 24, den: 1 },
  { label: '25', num: 25, den: 1 },
  { label: '29,97', num: 30000, den: 1001 },
  { label: '30', num: 30, den: 1 },
  { label: '50', num: 50, den: 1 },
  { label: '59,94', num: 60000, den: 1001 },
  { label: '60', num: 60, den: 1 },
]
export const DEFAULT_FPS = FPS_CHOICES[4]

export const aspectById = (id: string) => ASPECTS.find((a) => a.id === id)

/** Nombre de la relación de un tamaño: la conocida más cercana (±3 %: los panorámicos «21:9» van de 2,37 a 2,4:1, como
 * 2560×1080 o 3440×1440) o la reducida. */
export function aspectName(width: number, height: number): string {
  if (!(width > 0 && height > 0)) return '—'
  const r = width / height
  const known = ASPECTS.find((a) => Math.abs(a.ratio[0] / a.ratio[1] / r - 1) <= 0.03)
  if (known) return known.id
  const gcd = (a: number, b: number): number => (b ? gcd(b, a % b) : a)
  const g = gcd(width, height)
  return `${width / g}:${height / g}`
}

/** Mensaje de error de un tamaño personalizado, o null si vale (mismas reglas que el servicio). */
export function sizeProblem(width: number, height: number): string | null {
  if (!Number.isInteger(width) || !Number.isInteger(height)) return 'El ancho y el alto deben ser números enteros.'
  if (width < 16 || height < 16 || width > 7680 || height > 7680) return 'El ancho y el alto van de 16 a 7680 píxeles.'
  if (width % 2 || height % 2) return 'El ancho y el alto deben ser pares.'
  return null
}

export function fpsLabel(fps: { num: number; den: number } | null | undefined): string {
  if (!fps) return ''
  const v = fps.num / fps.den
  return `${Number.isInteger(v) ? v : v.toFixed(2).replace('.', ',')} fps`
}
