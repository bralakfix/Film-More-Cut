// Dibujo de los monitores de color (Fase 12): de los datos del servicio (conteos normalizados 0–1) a píxeles RGBA y a
// trazos. Lógica pura: se prueba sin canvas.

export interface ScopesData {
  histogram: Record<'r' | 'g' | 'b' | 'y', number[]>
  waveform: { columns: number; levels: number; data: number[][] }
  vectorscope: { size: number; data: number[][] }
  clipped_black: number
  clipped_white: number
  targets: Record<string, [number, number]>
  size: [number, number]
}

/** Píxeles RGBA de una rejilla de intensidades (fila 0 arriba). `flip` pone la fila 0 abajo (la forma de onda: negro
 * abajo, blanco arriba). El color es el del acento, más opaco cuanto más se repite ese valor. */
export function gridPixels(data: number[][], flip: boolean, rgb: [number, number, number] = [45, 212, 191]): Uint8ClampedArray<ArrayBuffer> {
  const rows = data.length
  const cols = rows ? data[0].length : 0
  const out = new Uint8ClampedArray(new ArrayBuffer(rows * cols * 4))
  for (let r = 0; r < rows; r++) {
    const src = data[flip ? rows - 1 - r : r]
    for (let c = 0; c < cols; c++) {
      const v = src[c]
      const i = (r * cols + c) * 4
      out[i] = rgb[0]
      out[i + 1] = rgb[1]
      out[i + 2] = rgb[2]
      out[i + 3] = v > 0 ? Math.round(60 + 195 * Math.min(1, v)) : 0
    }
  }
  return out
}

/** Puntos (x, y) de la curva del histograma en un rectángulo `w` × `h` (y = 0 arriba): 256 valores de izquierda a derecha. */
export function histogramPath(values: number[], w: number, h: number): string {
  return values.map((v, i) => `${i === 0 ? 'M' : 'L'}${((i / 255) * w).toFixed(1)},${(h - v * h).toFixed(1)}`).join(' ')
}

/** Aviso de recorte (o null): a partir del 0,5 % de la imagen se nota la pérdida de detalle. */
export function clippingNote(d: Pick<ScopesData, 'clipped_black' | 'clipped_white'>): string | null {
  const parts: string[] = []
  if (d.clipped_black >= 0.5) parts.push(`${d.clipped_black.toFixed(1).replace('.', ',')} % en negro puro`)
  if (d.clipped_white >= 0.5) parts.push(`${d.clipped_white.toFixed(1).replace('.', ',')} % en blanco puro`)
  return parts.length ? `Recortado: ${parts.join(' y ')} (se pierde el detalle de esas zonas).` : null
}
