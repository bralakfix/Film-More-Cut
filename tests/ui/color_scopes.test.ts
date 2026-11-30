import { describe, expect, it } from 'vitest'
import { clippingNote, gridPixels, histogramPath } from '../../app/ui/src/modules/color/scopesDraw'

describe('monitores de color', () => {
  it('la forma de onda pone el negro abajo y el blanco arriba', () => {
    const data = [[1, 0], [0, 0.5]] // fila 0 = negro, fila 1 = blanco (como los manda el servicio)
    const flipped = gridPixels(data, true)
    expect(flipped[3]).toBe(0) // arriba a la izquierda (blanco, columna 0): vacío
    expect(flipped[(1 * 2 + 0) * 4 + 3]).toBe(255) // abajo a la izquierda: negro, el más repetido
    expect(flipped[(0 * 2 + 1) * 4 + 3]).toBeGreaterThan(60) // arriba a la derecha: blanco, la mitad de veces
    const plain = gridPixels(data, false)
    expect(plain[3]).toBe(255)
  })

  it('el histograma va de izquierda a derecha y de abajo arriba', () => {
    const values = Array.from({ length: 256 }, (_, i) => (i === 255 ? 1 : 0))
    const path = histogramPath(values, 256, 100)
    expect(path.startsWith('M0.0,100.0')).toBe(true)
    expect(path.endsWith('L256.0,0.0')).toBe(true)
  })

  it('avisa del recorte solo cuando se nota', () => {
    expect(clippingNote({ clipped_black: 0.2, clipped_white: 0 })).toBeNull()
    expect(clippingNote({ clipped_black: 3.25, clipped_white: 0.8 })).toBe('Recortado: 3,3 % en negro puro y 0,8 % en blanco puro (se pierde el detalle de esas zonas).')
  })
})
