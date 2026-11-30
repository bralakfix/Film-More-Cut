/** Miniaturas de un clip de vídeo en la línea de tiempo (A9-P6).
 *
 * El motor genera, por medio, una tira de THUMB_COUNT miniaturas (la miniatura i cubre [i·D/N, (i+1)·D/N) del medio;
 * `derived.THUMB_PARAMS` y el filtro `fps=N/D,tile=Nx1`). Antes se estiraba la tira entera a la duración del medio según
 * el zoom: con un medio de 2 h a 40 px/s, cada miniatura medía 28 800 px y el clip enseñaba una franja deformada. Ahora el
 * clip se reparte en un tramo por miniatura que le toca y cada tramo la muestra una vez, con su proporción real. */
export const THUMB_COUNT = 10

export interface ThumbSegment {
  /** Miniatura de la tira (0..THUMB_COUNT-1). */
  index: number
  /** Posición y ancho dentro del clip, en px. */
  left: number
  width: number
}

/** Tramos del clip que muestra el tramo de origen [sourceIn, sourceIn + span) de un medio de `mediaDuration`. */
export function thumbSegments(sourceIn: number, span: number, mediaDuration: number, widthPx: number, count = THUMB_COUNT): ThumbSegment[] {
  if (!(span > 0) || !(mediaDuration > 0) || !(widthPx > 0)) return []
  const step = mediaDuration / count
  const end = sourceIn + span
  const first = Math.max(0, Math.min(count - 1, Math.floor(sourceIn / step)))
  const out: ThumbSegment[] = []
  for (let i = first; i < count && i * step < end; i++) {
    const a = Math.max(sourceIn, i * step)
    const b = Math.min(end, (i + 1) * step)
    if (b <= a) continue
    out.push({ index: i, left: ((a - sourceIn) / span) * widthPx, width: ((b - a) / span) * widthPx })
  }
  return out
}

/** Proporción (ancho / alto) de las miniaturas: la del video, girada si hace falta. */
export function thumbAspect(video: { width: number; height: number; rotation?: number } | null | undefined): number {
  if (!video?.width || !video.height) return 16 / 9
  return video.rotation === 90 || video.rotation === 270 ? video.height / video.width : video.width / video.height
}
