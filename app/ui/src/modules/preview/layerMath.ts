// Gráficos superpuestos en el visor (etapa 7 original del plan A–H, C3): recorrer con Alt+clic los que hay bajo el
// puntero y subir o bajar su pista una posición visible. Sin React ni DOM, para probarlo suelto.

/** Pistas que se ven en la imagen, igual que en la exportación (`VIDEO_TRACKS` en `render/plan.py`). */
export const VISUAL_TRACKS: ReadonlySet<string> = new Set(['video', 'graphics'])

/** Dónde y cuándo se hizo el último Alt+clic: si cambia algo, el recorrido vuelve a empezar. */
export interface AltSpot {
  x: number
  y: number
  time: number
  version: number
}

/** Tolerancia (px) para considerar que el puntero no se ha movido entre dos Alt+clic. */
export const SAME_SPOT_PX = 3

export function sameSpot(a: AltSpot | null, b: AltSpot, tolerance = SAME_SPOT_PX): boolean {
  return !!a && Math.abs(a.x - b.x) <= tolerance && Math.abs(a.y - b.y) <= tolerance && a.time === b.time && a.version === b.version
}

/** El gráfico que elige un Alt+clic en `stack` (de arriba abajo). Si sigue el recorrido (mismo punto, instante y proyecto)
 *  y uno de la pila está elegido, el siguiente por debajo (tras el último vuelve al de arriba). Si empieza, el de arriba,
 *  salvo que ya esté elegido: entonces el de debajo, que es para lo que sirve Alt+clic. */
export function nextInStack(stack: readonly string[], isSelected: (id: string) => boolean, continuing: boolean): string | null {
  if (!stack.length) return null
  const current = stack.findIndex(isSelected)
  if (continuing && current >= 0) return stack[(current + 1) % stack.length]
  return current === 0 && stack.length > 1 ? stack[1] : stack[0]
}

/** El gráfico sobre el que actúan el arrastre con Alt y «Traer adelante / Enviar atrás»: el elegido si está bajo el
 *  puntero; si no, el de arriba. */
export function stackTarget(stack: readonly string[], isSelected: (id: string) => boolean): string | null {
  return stack.find(isSelected) ?? stack[0] ?? null
}

type LayerTrack = { id: string; kind: string; locked?: boolean; hidden?: boolean; name?: string; clips?: readonly { params?: unknown }[] }

export type LayerMove =
  | { ok: true; index: number }
  | { ok: false; reason: 'edge' | 'locked' | 'matte'; trackName?: string }

const usesMatte = (t: LayerTrack) =>
  !t.hidden && VISUAL_TRACKS.has(t.kind) && !!t.clips?.some((c) => !!(c.params as { track_matte?: unknown } | undefined)?.track_matte)

/** Para cada pista con un clip que usa «la pista de encima como máscara», cuál es esa pista (la misma regla que la
 *  exportación, `render/plan.py`: la inmediatamente superior si se ve). */
function matteSources(tracks: readonly LayerTrack[]): Map<string, string | null> {
  const out = new Map<string, string | null>()
  tracks.forEach((t, i) => {
    if (!usesMatte(t)) return
    const above = i > 0 && VISUAL_TRACKS.has(tracks[i - 1].kind) ? tracks[i - 1].id : null
    out.set(t.id, above)
  })
  return out
}

/** Índice al que mover la pista `trackId` (para `track.move`) para que quede una posición visible por encima («front») o
 *  por debajo («back»): salta las pistas que no se ven (audio). La fila 0 es la de arriba. No se mueve si la pista o la
 *  que cambiaría de lugar con ella está bloqueada, ni si el cambio separaría una máscara de pista de su clip. */
export function layerMove(tracks: readonly LayerTrack[], trackId: string, dir: 'front' | 'back'): LayerMove {
  const from = tracks.findIndex((t) => t.id === trackId)
  if (from < 0) return { ok: false, reason: 'edge' }
  const step = dir === 'front' ? -1 : 1
  let to = from + step
  while (to >= 0 && to < tracks.length && !VISUAL_TRACKS.has(tracks[to].kind)) to += step
  if (to < 0 || to >= tracks.length) return { ok: false, reason: 'edge' }
  for (const t of [tracks[from], tracks[to]]) if (t.locked) return { ok: false, reason: 'locked', trackName: t.name }
  // `track.move` quita la pista y la vuelve a insertar en ese índice: queda justo encima (o debajo) de la otra.
  const moved = tracks.filter((_, i) => i !== from)
  moved.splice(to, 0, tracks[from])
  const before = matteSources(tracks)
  const after = matteSources(moved)
  for (const [id, above] of before) {
    if (after.get(id) !== above) return { ok: false, reason: 'matte', trackName: tracks.find((t) => t.id === id)?.name }
  }
  return { ok: true, index: to }
}
